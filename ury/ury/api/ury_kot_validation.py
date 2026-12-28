import frappe
import json

from frappe import _
from frappe.utils import get_datetime, datetime
from ury.ury_pos.api import getBranch
from ury.ury.api.realtime import publish_to_branch
from ury.ury.api.ury_kot_routing import resolve_production_units


SUPERVISOR_ROLES = {"URY Manager", "System Manager"}


def kotValidationThread():
    current_datetime = get_datetime()
    one_minute_ago = current_datetime - datetime.timedelta(minutes=1)
    five_minutes_ago = current_datetime - datetime.timedelta(minutes=5)

    # Get a list of unprocessed invoices within the last 5 minutes
    invoice_list = get_unprocessed_invoices(five_minutes_ago, one_minute_ago)

    # Process each invoice
    for invoice in invoice_list:
        try:
            process_invoice(invoice)
        except Exception:
            # One bad bill must not leave the others without a KOT.
            frappe.log_error(
                title="KOT Validation Failed: {0}".format(invoice.name),
                message=frappe.get_traceback(),
            )


# Function to fetch unprocessed invoices within a time range
def get_unprocessed_invoices(start_time, end_time):
    return frappe.db.sql(
        """
        SELECT name, creation
        FROM `tabPOS Invoice`
        WHERE docstatus = 0
            AND creation BETWEEN %s AND %s
        """,
        (start_time, end_time),
        as_dict=True,
    )


# Function to process an invoice
def process_invoice(invoice):
    posInvoice = frappe.get_doc("POS Invoice", invoice.name)
    if not needs_fallback_kot(posInvoice):
        return

    pos_profile = frappe.get_doc("POS Profile", posInvoice.pos_profile)
    kot_naming_series = pos_profile.custom_kot_naming_series
    if not kot_naming_series:
        # A profile without a KOT series does not use kitchen tickets.
        return

    owner = posInvoice.waiter or posInvoice.owner
    for production, items in get_items_by_production(posInvoice, pos_profile).items():
        savepoint = "ury_kot_validation_production"
        frappe.db.savepoint(savepoint)
        try:
            create_kot(invoice.name, pos_profile, kot_naming_series, items, owner, production)
        except Exception:
            # One failing production unit must not stop the others. Undo it
            # fully: a half-made KOT would count as "has a KOT" on the next run.
            message = frappe.get_traceback()
            frappe.db.rollback(save_point=savepoint)
            frappe.log_error(title="KOT Validation Create KOT Failed", message=message)


def needs_fallback_kot(posInvoice):
    """True for a new bill that never reached the kitchen.

    Split and amended bills have no KOT of their own because their food was
    sent under the bill they came from; a return has no food to cook.
    """
    if not posInvoice.pos_profile or posInvoice.is_return:
        return False
    if posInvoice.custom_split_from or posInvoice.amended_from:
        return False
    return not frappe.db.exists("URY KOT", {"invoice": posInvoice.name})


def get_items_by_production(posInvoice, pos_profile):
    """Each production unit's own items, routed like a normal order's KOTs."""
    items_by_production = {}
    for item in posInvoice.items:
        for production in resolve_production_units(
            item_code=item.item_code, branch=pos_profile.branch, company=posInvoice.company
        ):
            items_by_production.setdefault(production, []).append(item)
    return items_by_production


# Function to create a KOT
def create_kot(
    invoice, pos_profile, kot_naming_series, production_items, owner, production_name
):
    posInvoice = frappe.get_doc("POS Invoice", invoice)
    kotdoc = frappe.new_doc("URY KOT")
    kotdoc.update(
        {
            "invoice": posInvoice.name,
            "restaurant_table": posInvoice.restaurant_table,
            "naming_series": kot_naming_series,
            "type": "Duplicate",
            "pos_profile": pos_profile.name,
            "customer_name": posInvoice.customer,
            "production": production_name,
            "order_no": posInvoice.order_no
            if hasattr(posInvoice, "order_no")
            else None,
        }
    )

    for pr in production_items:
        kotdoc.append(
            "kot_items",
            {"item": pr.item_code, "item_name": pr.item_name, "quantity": pr.qty},
        )

    # Guards against the check-then-insert race in process_invoice(): the same
    # not-yet-submitted invoice can be re-selected across overlapping cron
    # ticks (get_unprocessed_invoices looks back 5 minutes on a 1-minute
    # cadence), so the "no KOT exists yet" check above can be stale by the
    # time we insert. validation_dedup_key is unique on URY KOT and is only
    # ever set here, so a second fallback KOT for the same invoice+production
    # is rejected at the DB level instead of silently duplicating.
    kotdoc.validation_dedup_key = "{0}::{1}".format(posInvoice.name, production_name)

    savepoint = "ury_kot_validation_create_kot"
    frappe.db.savepoint(savepoint)
    try:
        kotdoc.insert()
    except (frappe.UniqueValidationError, frappe.DuplicateEntryError):
        # Someone else (another tick, or the live kot_execute path) already
        # created the fallback KOT for this invoice+production. That is the
        # desired outcome, not a failure — treat it as a safe no-op so the
        # scheduler tick keeps processing the rest of the invoice list.
        #
        # Frappe raises UniqueValidationError (not DuplicateEntryError) for a
        # violation of a unique=1 index on a non-name column such as
        # validation_dedup_key -- DuplicateEntryError is reserved for a
        # primary-key (name) collision. Both are caught here since either
        # indicates the same "already created" outcome.
        frappe.db.rollback(save_point=savepoint)
        return

    kotdoc.submit()
    kotdoc.db_set("owner", owner)

    # Create a KOT Log entry
    create_kot_log(kotdoc, invoice)


# Function to create a KOT Log entry
def create_kot_log(kotdoc, invoice):
    posInvoice = frappe.get_doc("POS Invoice", invoice)
    KOTLog = frappe.new_doc("URY KOT Error Log")
    KOTLog.update(
        {
            "kot": kotdoc.name,
            "invoice": posInvoice.name,
            "invoice_creation_time": posInvoice.creation,
            "branch": posInvoice.branch,
            "production": kotdoc.production,
            "pos_profile": kotdoc.pos_profile,
        }
    )

    KOTLog.insert()

    # Notify KDS error listeners in real-time on a dedicated channel. This is
    # intentionally NOT "kot_update_{branch}_{production}" (see URY KOT.kotDisplayRealtime)
    # since that channel is already consumed by the existing KDS mosaic app with an
    # incompatible payload shape; reusing it would break that feature.
    kot_error_channel = "kot_error_{}_{}".format(posInvoice.branch, kotdoc.production)
    publish_to_branch(
        posInvoice.branch,
        kot_error_channel,
        {
            "kot": kotdoc.name,
            "invoice": posInvoice.name,
            "invoice_creation_time": posInvoice.creation,
            "branch": posInvoice.branch,
            "production": kotdoc.production,
        },
        after_commit=True,
    )


@frappe.whitelist()
def get_kot_errors(pos_profile):
    # Branch is resolved only from the session (getBranch()) — never accept a
    # branch parameter from the caller. Supervisors may pass a pos_profile for
    # a branch other than their own; everyone else is confined to their own
    # branch's POS Profile.
    session_user = frappe.session.user
    is_supervisor = session_user == "Administrator" or bool(
        set(frappe.get_roles(session_user)) & SUPERVISOR_ROLES
    )

    try:
        session_branch = getBranch()
    except Exception:
        if is_supervisor:
            session_branch = None
        else:
            raise

    profile_branch = frappe.db.get_value("POS Profile", pos_profile, "branch")

    if not profile_branch:
        frappe.throw(
            _("POS Profile {0} not found.").format(pos_profile),
            frappe.DoesNotExistError,
        )

    if not is_supervisor:
        if not session_branch or profile_branch != session_branch:
            frappe.throw(
                _("You do not have permission to access KOT errors for POS Profile {0}.").format(
                    pos_profile
                ),
                frappe.PermissionError,
            )
        branch = session_branch
    else:
        # Supervisors are scoped to whichever branch the requested POS Profile
        # belongs to (still not caller-supplied as a raw branch value).
        branch = profile_branch

    # Plain equality filter only — branch IS NULL rows are pre-migration
    # legacy noise and must never be included, even for supervisors. Also
    # scoped to the requested pos_profile so results don't leak other POS
    # Profiles' errors at the same branch.
    logs = frappe.get_all(
        "URY KOT Error Log",
        filters={"branch": branch, "pos_profile": pos_profile},
        fields=[
            "kot",
            "invoice",
            "invoice_creation_time",
            "production",
            "date",
            "time",
        ],
        order_by="creation desc",
        limit_page_length=50,
    )

    return logs
