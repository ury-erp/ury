import frappe
from frappe import _

import base64
import os

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from ury.ury.doctype.ury_order.ury_order import _get_table_group, release_tables_without_open_order
from ury.ury.printing.bill_copies import get_bill_print_copies as _get_bill_print_copies
from ury.ury.api.realtime import publish_to_branch
from ury.ury_pos.api import check_counter_access

no_cache = 1

base_template_path = "www/printview.html"
standard_format = "templates/print_formats/standard.html"

from frappe.www.printview import validate_print_permission


class PrintResult(dict):
    """Print job result that compares equal to its status string.

    Lets callers keep checking ``result == "Success"`` (legacy behaviour)
    while the engine returns a rich dict.
    """

    def __eq__(self, other):
        if isinstance(other, str):
            return self.get("status") == other
        return super().__eq__(other)

    def __str__(self):
        return self.get("status") or super().__str__()


def _mark_invoice_printed(invoice_name, was_printed=None, update_modified=True):
	"""Mark a POS Invoice as printed.

	The printing time is recorded only on the first print (the 0 -> 1 transition
	of invoice_printed), so reprints do not reset the time-limit warning.
	Pass ``was_printed`` when the caller has already read invoice_printed.
	"""
	if was_printed is None:
		was_printed = frappe.db.get_value("POS Invoice", invoice_name, "invoice_printed")
	values = {"invoice_printed": 1}
	if not was_printed:
		values["custom_printing_time"] = frappe.utils.now_datetime()
	frappe.db.set_value(
		"POS Invoice", invoice_name, values, update_modified=update_modified
	)


@frappe.whitelist()
def network_printing(
    doctype,
    name,
    printer_setting,
    print_format=None,
    doc=None,
    no_letterhead=0,
):
    doc_to_check = frappe.get_doc(doctype, name)
    validate_print_permission(doc_to_check)
    if doctype == "POS Invoice":
        check_counter_access(doc_to_check)

    restaurant_table = None
    if doctype == "POS Invoice":
        restaurant_table = frappe.db.get_value("POS Invoice", name, "restaurant_table")

    if not print_format and doctype == "POS Invoice":
        pos_profile = getattr(doc, "pos_profile", None) or frappe.db.get_value("POS Invoice", name, "pos_profile")
        if pos_profile:
            print_format = frappe.db.get_value("POS Profile", pos_profile, "print_format")
        if not print_format:
            print_format = "POS Invoice"

    copies = _get_bill_print_copies(doctype, name)
    printer_doc = frappe.get_doc("Network Printer Settings", printer_setting)
    result = printer_doc.print_doc(
        doctype=doctype,
        name=name,
        print_format=print_format,
        doc=doc,
        no_letterhead=no_letterhead,
        job_type="BILL",
        extra_metadata={
            "invoice": name,
            "table": restaurant_table,
            "restaurant_table": restaurant_table,
            "job_owner": getattr(frappe.session, "user", "Administrator"),
            "copies": copies,
        },
        copies=copies,
    )

    if isinstance(result, dict) and result.get("status") == "Success":
        result["invoice"] = name

        from ury.ury.api.ury_fulfilment_posting_service import trigger_manufacture_on_bill_print
        trigger_manufacture_on_bill_print(name)

    return PrintResult(result) if isinstance(result, dict) else result


@frappe.whitelist()
def select_network_printer(pos_profile, invoice_id, print_format=None):
    invoice_doc = frappe.get_doc("POS Invoice", invoice_id)
    if not frappe.has_permission("POS Invoice", "write", doc=invoice_doc):
        frappe.throw(_("Not permitted to print this invoice"), frappe.PermissionError)
    check_counter_access(invoice_doc)

    table = frappe.db.get_value("POS Invoice", invoice_id, "restaurant_table")
    if not print_format and pos_profile:
        print_format = frappe.db.get_value("POS Profile", pos_profile, "print_format")
    if not print_format:
        print_format = "POS Invoice"

    print_jobs = []
    bill_printers = []

    if table:
        room = frappe.db.get_value("URY Table", table, "restaurant_room")
        if room:
            bill_printers = frappe.get_all(
                "URY Printer Settings",
                filters={"parent": room, "parenttype": "URY Room", "bill": 1},
                pluck="printer",
                order_by="idx"
            )
    else:
        bill_printers = frappe.get_all(
            "URY Printer Settings",
            filters={"parent": pos_profile, "parenttype": "POS Profile", "bill": 1},
            pluck="printer",
            order_by="idx"
        )

    if not bill_printers and pos_profile:
        bill_printers = frappe.get_all(
            "URY Printer Settings",
            filters={"parent": pos_profile, "parenttype": "POS Profile", "bill": 1},
            pluck="printer",
            order_by="idx"
        )

    if bill_printers:
        for printer in bill_printers:
            print_result = network_printing(
                "POS Invoice", invoice_id, printer, print_format
            )
            print_jobs.append(print_result)

    any_succeeded = any(
        (isinstance(job, dict) and job.get("status") == "Success") or job == "Success"
        for job in print_jobs
    )

    if not bill_printers:
        return None

    return PrintResult({
        "status": "Success" if any_succeeded else "Failure",
        "print_jobs": print_jobs,
        "invoice": invoice_id,
    })


@frappe.whitelist()
def get_bill_print_copies(invoice):
    """Bill copies for a QZ print of this POS Invoice; Dine In always 1."""
    invoice_doc = frappe.get_doc("POS Invoice", invoice)
    invoice_doc.check_permission("read")
    check_counter_access(invoice_doc)
    return _get_bill_print_copies("POS Invoice", invoice)


@frappe.whitelist()
def qz_print_update(invoice):
    try:
        invoice_doc = frappe.get_doc("POS Invoice", invoice)
        if not frappe.has_permission("POS Invoice", "write", doc=invoice_doc):
            frappe.throw(_("Not permitted to print this invoice"), frappe.PermissionError)
        check_counter_access(invoice_doc)

        table = frappe.db.get_value("POS Invoice", invoice, "restaurant_table")
        
        if table == None or table == "":
            # Update invoice_printed
            _mark_invoice_printed(invoice, update_modified=False)
            
            # Validate the update
            new_invoice_printed = frappe.db.get_value("POS Invoice", invoice, "invoice_printed")
            if new_invoice_printed != 1:
                return {"status": "Failure"}                
        else:
            invoice_printed = frappe.db.get_value("POS Invoice", invoice, "invoice_printed")

            if invoice_printed == 0:
                # Update invoice_printed
                _mark_invoice_printed(invoice, was_printed=0, update_modified=False)

                release_tables_without_open_order(_get_table_group(table), exclude_invoices=[invoice])
                frappe.db.commit()
                # Validate the invoice update; a table kept occupied by another open order is not a failure
                new_invoice_printed = frappe.db.get_value("POS Invoice", invoice, "invoice_printed")

                if new_invoice_printed != 1:
                    return {"status": "Failure"}
        
        from ury.ury.api.ury_fulfilment_posting_service import trigger_manufacture_on_bill_print
        trigger_manufacture_on_bill_print(invoice)

        return {"status": "Success"}
        
    except frappe.PermissionError:
        raise
    except Exception as e:
        frappe.log_error(message=e, title="Print Fail")
        frappe.throw(_("Error while printing order",e))                   
        return {"status": "Failure"}


@frappe.whitelist()
def print_pos_page(doctype, name, print_format):
    doc_to_check = frappe.get_doc(doctype, name)
    if not frappe.has_permission(doctype, "write", doc=doc_to_check):
        frappe.throw(_("Not permitted to print this document"), frappe.PermissionError)
    if doctype == "POS Invoice":
        check_counter_access(doc_to_check)

    data = {"name": name, "doctype": doctype, "print_format": print_format}

    restaurant_table, branch, name = frappe.db.get_value(
        "POS Invoice", name, ["restaurant_table", "branch", "name"]
    )
    print_channel = "{}_{}".format("print", branch)
    publish_to_branch(branch, print_channel, {"data": data})

    invoice_printed = frappe.db.get_value("POS Invoice", name, "invoice_printed")

    if invoice_printed == 0:
        _mark_invoice_printed(name, was_printed=0)

        if restaurant_table:
            release_tables_without_open_order(_get_table_group(restaurant_table), exclude_invoices=[name])
            frappe.db.commit()

    from ury.ury.api.ury_fulfilment_posting_service import trigger_manufacture_on_bill_print
    trigger_manufacture_on_bill_print(name)


@frappe.whitelist()
def qz_certificate():
    if frappe.session.user == "Guest":
        frappe.throw(_("Not permitted"), frappe.PermissionError)
    site_config = frappe.get_site_config()
    qz_key_value = site_config.get("qz_cert")

    return qz_key_value


# Roles allowed to request QZ Tray signatures. The private key never leaves
# the server; these users may only ask the server to sign a payload.
QZ_SIGNING_ROLES = {
    "Administrator",
    "System Manager",
    "URY Admin",
    "URY Manager",
    "URY Cashier",
}


def _get_qz_private_key():
    """Read the QZ private key server-side.

    `qz_private_key` in site_config may hold the PEM contents directly or a
    path relative to the site's `private` folder.
    """
    key_value = (frappe.get_site_config().get("qz_private_key") or "").strip()

    if not key_value:
        frappe.throw(_("QZ private key is not configured in site config"))

    if key_value.startswith("-----BEGIN"):
        return key_value.encode()

    private_root = os.path.abspath(frappe.get_site_path("private"))
    key_path = os.path.abspath(frappe.get_site_path("private", key_value))

    if os.path.commonpath([key_path, private_root]) != private_root:
        frappe.throw(_("Invalid QZ private key path in site config"))

    with open(key_path, "rb") as key_file:
        return key_file.read()


@frappe.whitelist()
def signature_promise(toSign=None):
    """Server-side QZ Tray signing endpoint (sign-only)."""
    if frappe.session.user == "Guest":
        frappe.throw(_("Not permitted"), frappe.PermissionError)

    if not QZ_SIGNING_ROLES.intersection(frappe.get_roles()):
        frappe.throw(_("Not permitted"), frappe.PermissionError)

    if not toSign:
        frappe.throw(_("Missing payload to sign"))

    private_key = serialization.load_pem_private_key(
        _get_qz_private_key(), password=None
    )

    signature = private_key.sign(
        toSign.encode("utf-8"),
        padding.PKCS1v15(),
        hashes.SHA512(),
    )

    return base64.b64encode(signature).decode("ascii")


@frappe.whitelist()
def get_print_job_status(print_job_id):
    """Return the current metadata for a URY Print Job.

    The job is a Virtual DocType backed by JSON files. If the job is not
    found, a structured failure response is returned instead of raising.
    """
    if not print_job_id:
        return {"status": "Failure", "message": "print_job_id is required"}

    frappe.has_permission("URY Print Job", "read", throw=True)

    try:
        doc = frappe.get_doc("URY Print Job", print_job_id)
        return {
            "status": "Success",
            "print_job": doc.as_dict(),
        }
    except frappe.DoesNotExistError:
        return {
            "status": "Failure",
            "message": f"Print job {print_job_id} not found",
        }
    except Exception as e:
        frappe.logger("printing").warning(
            {"event": "get_print_job_status_failed", "print_job_id": print_job_id},
            exc_info=True,
        )
        return {"status": "Failure", "message": str(e)}

