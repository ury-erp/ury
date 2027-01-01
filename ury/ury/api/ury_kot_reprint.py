"""KOT reprint routed per printer row.

``POS Profile.custom_enable_kot_reprint`` turns the feature on or off. Where a reprint
goes is decided only by ``URY Printer Settings`` rows. A row takes part when
``custom_kot_reprint`` is set and it has its own ``custom_kot_reprint_format``:

* Production Unit rows get a copy of the invoice holding only the items routed to that
  unit (same resolver as live KOT generation). ``custom_block_takeaway_kot`` skips the
  row for takeaway orders.
* Room rows (dine-in) or POS Profile rows (takeaway) get the full order.

The POS Profile fields ``custom_reprint_kot_format``, ``custom_table_order_printer`` and
``custom_parcel_order_printer`` are deprecated and not read here.
"""

import copy

import frappe
from frappe import _
from frappe.utils import cint

from ury.ury.api.ury_kot_routing import RoutingError, resolve_production_units
from ury.ury_pos.api import check_counter_access, getBranch
from ury.ury.doctype.ury_order.ury_order import _order_ownership_flags

PRINTER_SETTINGS = "URY Printer Settings"
PRODUCTION_UNIT = "URY Production Unit"
ROOM = "URY Room"
POS_PROFILE = "POS Profile"

NO_PRINTERS_MESSAGE = "Failure: No KOT reprint printers configured"
PRINT_FAILED_MESSAGE = "Failure: KOT reprint could not be sent to any printer"


@frappe.whitelist()
def reprint_kot(invoice_number):
    # Authorization checks run outside the try/except below so a
    # frappe.PermissionError isn't rewritten into the generic error message.
    pos_invoice = frappe.get_doc("POS Invoice", invoice_number)

    if not frappe.has_permission("POS Invoice", "read", doc=pos_invoice):
        frappe.throw(_("Not permitted to view this order"), frappe.PermissionError)

    try:
        user_branch = getBranch()
    except frappe.ValidationError:
        if frappe.session.user == "Administrator" or "System Manager" in frappe.get_roles():
            user_branch = None
        else:
            raise

    if user_branch and pos_invoice.branch and pos_invoice.branch != user_branch:
        frappe.throw(
            _("Not permitted to reprint KOT for orders outside your active branch"),
            frappe.PermissionError,
        )
    check_counter_access(pos_invoice)

    if not pos_invoice.pos_profile:
        frappe.throw(_("POS Profile not found for Invoice {0}.").format(invoice_number))

    # Ownership check, matching get_table_order_context()'s can_reprint_kot:
    # own order, transfer role (elevated), billing role (cashier) or
    # Administrator/System Manager. A plain Captain cannot reprint another
    # Captain's order.
    flags = _order_ownership_flags(pos_invoice, pos_invoice.pos_profile)
    is_super_user = frappe.session.user == "Administrator" or "System Manager" in frappe.get_roles()
    if not (flags["is_mine"] or flags["has_elevated_access"] or flags["is_billing_user"] or is_super_user):
        frappe.throw(
            _("Not permitted to reprint KOT for another Captain's order."),
            frappe.PermissionError,
        )

    if not is_kot_reprint_enabled(pos_invoice.pos_profile):
        frappe.throw(_("KOT Reprint is disabled in POS Profile."))

    try:
        return _reprint(_settled_invoice(invoice_number))
    except frappe.ValidationError:
        raise
    except Exception:
        frappe.log_error(
            title="KOT Reprint Error",
            message=f"KOT reprint failed for Invoice {invoice_number}\n{frappe.get_traceback()}",
        )
        frappe.throw(_("An unexpected error occurred while reprinting KOT. Please check logs."))


def _settled_invoice(invoice_number):
    """Read the bill once no change to it is still being saved.

    The row lock waits for any open write to the bill (send, reduce, cancel).
    """
    if not frappe.flags.in_test:
        # A new transaction, so the items read after the lock are current.
        frappe.db.commit()
    invoice = frappe.get_doc("POS Invoice", invoice_number, for_update=True)
    if not frappe.flags.in_test:
        frappe.db.commit()  # release the lock before the slow printing
    if cint(invoice.get("docstatus")) == 2:
        frappe.throw(_("This order was cancelled. There is nothing to reprint."))
    return invoice


def _reprint(pos_invoice):
    branch = _profile_branch(pos_invoice)
    takeaway = _is_takeaway(pos_invoice)
    items = [item for item in pos_invoice.items if (item.qty or 0) > 0]

    jobs = []  # (printer, print_format, doc, production_unit)

    for production_unit, unit_items, rows in _production_unit_jobs(pos_invoice, items, branch):
        doc = _build_reprint_doc(pos_invoice, unit_items, production_unit)
        for row in rows:
            if takeaway and row.custom_block_takeaway_kot:
                continue
            jobs.append((row.printer, row.custom_kot_reprint_format, doc, production_unit))

    full_rows = _full_ticket_rows(pos_invoice, takeaway)
    if full_rows and items:
        doc = _build_reprint_doc(pos_invoice, items)
        for row in full_rows:
            jobs.append((row.printer, row.custom_kot_reprint_format, doc, None))

    if not jobs:
        frappe.log_error(
            title="KOT Reprint Error",
            message=f"No KOT reprint printers configured for Invoice {pos_invoice.name}.",
        )
        return NO_PRINTERS_MESSAGE

    printed_any = False
    for printer, print_format, doc, production_unit in jobs:
        if print_kot(printer, pos_invoice.name, print_format, doc, production_unit):
            printed_any = True

    return "Success" if printed_any else PRINT_FAILED_MESSAGE


def _profile_branch(pos_invoice):
    # Live KOT generation routes by the POS Profile's branch.
    return frappe.db.get_value(POS_PROFILE, pos_invoice.pos_profile, "branch") or pos_invoice.branch


def _is_takeaway(pos_invoice):
    """No table, or a table flagged as takeaway (matches URYKOT.multi_print_kot)."""
    if not pos_invoice.restaurant_table:
        return True
    return bool(frappe.db.get_value("URY Table", pos_invoice.restaurant_table, "is_take_away"))


def _reprint_rows(parenttype, parents):
    """Opted-in printer rows for the given parents, grouped by parent, in row order."""
    parents = [p for p in parents if p]
    if not parents:
        return {}

    rows = frappe.get_all(
        PRINTER_SETTINGS,
        filters={
            "parenttype": parenttype,
            "parent": ["in", parents],
            "custom_kot_reprint": 1,
            "custom_kot_reprint_format": ["is", "set"],
            "printer": ["is", "set"],
        },
        fields=["parent", "printer", "custom_kot_reprint_format", "custom_block_takeaway_kot"],
        order_by="idx asc",
    )
    grouped = {}
    for row in rows:
        grouped.setdefault(row.parent, []).append(row)
    return grouped


def _production_unit_jobs(pos_invoice, items, branch):
    """Return (production_unit, items, rows) for each unit that has items and opted-in rows."""
    if not items or not branch:
        return []

    units_by_item = {
        item_code: _resolve_units(item_code, branch, pos_invoice.company)
        for item_code in {item.item_code for item in items}
    }

    items_by_unit = {}
    for item in items:
        for unit in units_by_item.get(item.item_code, []):
            items_by_unit.setdefault(unit, []).append(item)

    rows_by_unit = _reprint_rows(PRODUCTION_UNIT, list(items_by_unit))
    return [
        (unit, unit_items, rows_by_unit[unit])
        for unit, unit_items in items_by_unit.items()
        if rows_by_unit.get(unit)
    ]


def _resolve_units(item_code, branch, company=None):
    """Production units for an item, using the live KOT resolver.

    An item whose routing cannot be resolved is left out of unit tickets (it still
    appears on the full ticket) instead of failing the whole reprint.
    """
    try:
        return resolve_production_units(item_code=item_code, branch=branch, company=company)
    except RoutingError as e:
        frappe.logger("printing").info(
            {"event": "kot_reprint_item_not_routed", "item_code": item_code, "reason": e.reason_code}
        )
        return []


def _full_ticket_rows(pos_invoice, takeaway):
    """Room rows for dine-in, POS Profile rows for takeaway."""
    if not takeaway:
        room = frappe.db.get_value("URY Table", pos_invoice.restaurant_table, "restaurant_room")
        return _reprint_rows(ROOM, [room]).get(room, [])
    return _reprint_rows(POS_PROFILE, [pos_invoice.pos_profile]).get(pos_invoice.pos_profile, [])


def _build_reprint_doc(pos_invoice, items, production_unit=None):
    doc = copy.deepcopy(pos_invoice)
    doc.items = list(items)
    doc.custom_production_unit = production_unit
    doc.order_no = pos_invoice.get("custom_ury_order_number") or ""
    return doc


def is_kot_reprint_enabled(pos_profile):
    """POS Profile.custom_enable_kot_reprint: the on/off switch for KOT reprint."""
    if not pos_profile:
        return False
    return bool(cint(frappe.db.get_value(POS_PROFILE, pos_profile, "custom_enable_kot_reprint")))


def print_kot(printer, invoice_number, print_format, doc=None, production_unit=None):
    """Submit one reprint job. Returns True only when the print service accepted it."""
    if not printer:
        return False
    try:
        printer_doc = frappe.get_doc("Network Printer Settings", printer)
        result = printer_doc.print_doc(
            doctype="POS Invoice",
            name=invoice_number,
            print_format=print_format,
            doc=doc,
            job_type="KOT_REPRINT",
            extra_metadata={
                "invoice": invoice_number,
                "restaurant_table": doc.get("restaurant_table") if doc else None,
                "order_type": doc.get("order_type") if doc else None,
                "pos_profile": doc.get("pos_profile") if doc else None,
                "production": production_unit,
                "job_owner": frappe.session.user,
            },
        )
    except Exception:
        frappe.log_error(
            title="KOT Reprint Error",
            message=f"KOT reprint to printer {printer} failed for Invoice {invoice_number}\n{frappe.get_traceback()}",
        )
        return False

    if isinstance(result, dict) and result.get("status") == "Success":
        return True

    frappe.log_error(
        title="KOT Reprint Error",
        message=f"KOT reprint to printer {printer} failed for Invoice {invoice_number}: {result}",
    )
    return False
