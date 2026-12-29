import json
import frappe
from ury.ury_pos.api import getBranch
from frappe.utils import get_datetime
from frappe import _

from ury.ury.api.ury_kot_remaining_quantity import (
    CANCEL_KOT_TYPES,
    get_fully_cancelled_kots,
    get_reduced_quantities,
    get_resolved_cancel_kots,
    is_cancellation_resolved,
)

# Function to set order status in a KOT document
@frappe.whitelist(methods=["POST"])
def serve_kot(name, time=None):
    if frappe.request and frappe.request.method != "POST":
        frappe.throw(_("POST requests only"), frappe.PermissionError)

    kot_doc = frappe.get_doc("URY KOT", name)
    if not frappe.has_permission("URY KOT", "write", doc=kot_doc):
        frappe.throw(_("Not permitted to serve this KOT"), frappe.PermissionError)

    if kot_doc.type in ("Cancelled", "Partially cancelled"):
        frappe.throw(_("KOT has been cancelled and cannot be served"), frappe.ValidationError)

    _ensure_ready_before_serve(name)

    current_time = get_datetime()
    creation_time = kot_doc.creation

    production_time = current_time - creation_time
    production_time_minutes = production_time.total_seconds() / 60

    server_time_str = current_time.strftime("%H:%M:%S")

    frappe.db.set_value("URY KOT", name, "start_time_serv", server_time_str)
    frappe.db.set_value("URY KOT", name, "production_time", production_time_minutes)
    frappe.db.set_value("URY KOT", name, "order_status", "Served")


def _ensure_ready_before_serve(kot_name):
    """Fire the READY transition -- which attaches the real-time production
    posting intent -- for any item execution row still QUEUED or
    IN_PREPARATION.

    Every serve surface funnels through :func:`serve_kot` for the final
    ``order_status`` flip, but only the Mosaic kitchen display calls
    ``mark_item_ready`` on the way. Served without READY, an order never
    creates its posting intent: MTO Work Orders stay "In Process" forever
    and the Manufacture Stock Entry is never posted. Rows already READY
    (the normal kitchen-display path) are untouched, and a failure here is
    logged without blocking the customer-facing serve -- the transition's
    own savepoint guarantees a failed READY never half-applies. Rows removed
    from the order are skipped: nothing was made, so nothing may be posted.
    """
    from ury.ury.api.ury_kot_item_execution_service import mark_item_ready

    pending_rows = frappe.get_all(
        "URY KOT Item Execution",
        filters={"kot": kot_name, "state": ["in", ("QUEUED", "IN_PREPARATION")]},
        pluck="kot_item",
    )
    invoice = frappe.db.get_value("URY KOT", kot_name, "invoice")
    reduced = get_reduced_quantities([invoice]) if pending_rows else {}
    for kot_item in pending_rows:
        if reduced.get(kot_item, 1) <= 0:
            continue
        try:
            mark_item_ready(kot_item, f"serve-auto-ready:{kot_name}:{kot_item}")
        except Exception:
            frappe.log_error(
                title="ury_kot_display._ensure_ready_before_serve",
                message=frappe.get_traceback(),
            )


# Function to mark it as verified in a cancel type KOT.
# The verifying user is derived from the session and must hold a manager-level
# role, so confirmation cannot be self-attributed or forged by the caller.
@frappe.whitelist()
def confirm_cancel_kot(name):
    require_cancel_kot_manager()

    # Fetch the KOT document
    try:
        kot_doc = frappe.get_doc("URY KOT", name)
    except frappe.DoesNotExistError:
        frappe.throw(f"URY KOT {name} not found.", frappe.DoesNotExistError)

    require_cancel_kot_access(kot_doc)

    frappe.db.set_value("URY KOT", name, "verified", 1)
    frappe.db.set_value("URY KOT", name, "verified_by", frappe.session.user)


CANCEL_KOT_MANAGER_ROLES = {"URY Manager", "URY Admin", "System Manager"}


def is_cancel_kot_manager():
    return frappe.session.user == "Administrator" or bool(
        CANCEL_KOT_MANAGER_ROLES.intersection(frappe.get_roles())
    )


def require_cancel_kot_manager():
    """Clearing a cancel KOT is a control: whoever cut the order must not also
    be able to make the kitchen's record of it disappear."""
    if not is_cancel_kot_manager():
        frappe.throw(
            _("Only a manager can confirm a cancelled KOT."),
            frappe.PermissionError,
        )


def require_cancel_kot_access(kot_doc):
    # Document-level permission check
    if not frappe.has_permission("URY KOT", "write", doc=kot_doc):
        frappe.throw(
            "You do not have permission to modify this KOT.",
            frappe.PermissionError
        )

    # Branch-level permission check
    try:
        session_branch = getBranch()
    except Exception:
        if frappe.session.user == "Administrator" or "System Manager" in frappe.get_roles():
            session_branch = None
        else:
            raise

    if session_branch and kot_doc.branch != session_branch:
        frappe.throw(
            "You do not have permission to modify KOTs from other branches.",
            frappe.PermissionError
        )


@frappe.whitelist(allow_guest=True)
def get_site_name():
    return {"site_name": frappe.local.site}

def _attach_item_states(kot_jsons):
    """Stamp each kot_item dict with its URY KOT Item Execution ``state``.

    One batched query for all KOTs (no N+1). Items with no execution row are
    implicitly QUEUED. Plain fields only, so it is safe on v15 and v16.
    """
    kot_names = [k.get("name") for k in kot_jsons if k.get("name")]
    state_by_item = {}
    if kot_names:
        rows = frappe.get_all(
            "URY KOT Item Execution",
            filters={"kot": ["in", kot_names]},
            fields=["kot_item", "state"],
        )
        state_by_item = {r.kot_item: r.state for r in rows}
    for kot in kot_jsons:
        for item in kot.get("kot_items") or []:
            item["state"] = state_by_item.get(item.get("name")) or "QUEUED"
    return kot_jsons


def build_dashboard_summary(kot_list):
    summary = {}

    for kot in kot_list:
        production = kot.get("production")

        if not production:
            continue

        if production not in summary:
            summary[production] = {
                "name": production,
                "active_orders": 0,
                "pending_orders": 0,
                "ready_orders": 0,
                "orders": []
            }

        summary[production]["active_orders"] += 1

        if kot.get("order_status") == "Ready For Prepare":
            summary[production]["ready_orders"] += 1
        else:
            summary[production]["pending_orders"] += 1

        summary[production]["orders"].append(kot)

    return list(summary.values())

def _apply_cancellations(kot_jsons):
    """Show what is left to cook: reduce rows, drop empty rows and empty KOTs.

    Cancel KOTs keep their own quantities; they tell the kitchen what changed.
    A resolved one is dropped even if it was never verified: tickets resolved
    before resolving also closed them have no button left to clear them.
    """
    reduced = get_reduced_quantities(kot.get("invoice") for kot in kot_jsons)

    visible = []
    for kot in kot_jsons:
        items = kot.get("kot_items") or []
        if kot.get("type") in CANCEL_KOT_TYPES:
            if is_cancellation_resolved(items):
                continue
        else:
            for item in items:
                item["quantity"] = reduced.get(item.get("name"), item.get("quantity"))
            kot["kot_items"] = [item for item in items if reduced.get(item.get("name"), 1) > 0]
            if items and not kot["kot_items"]:
                continue
        visible.append(kot)
    return visible


KOT_DISPLAY_WINDOW_HOURS = 3
KOT_DISPLAY_TYPES = [
    "New Order",
    "Order Modified",
    "Duplicate",
    "Cancelled",
    "Partially cancelled",
]


def _kot_display_since(order_status, branch=None):
    """Oldest ticket to show. An unserved ticket stays until its shift closes."""
    since = frappe.utils.add_to_date(frappe.utils.now_datetime(), hours=-KOT_DISPLAY_WINDOW_HOURS)
    if order_status != "Ready For Prepare" or not branch:
        return since
    shift = {"status": "Open", "docstatus": 1, "branch": branch}
    opened = frappe.db.get_value(
        "POS Opening Entry", shift, "period_start_date", order_by="period_start_date asc"
    )
    return min(since, frappe.utils.get_datetime(opened)) if opened else since


def _kot_display_filters(order_status, branch=None):
    """Single definition of which KOTs the Mosaic KDS shows.

    Shared by the per-unit view (kot_list / served_kot_list) and the overview
    counts (production_unit_counts) so both always use the same time window.
    """
    filters = {
        "order_status": order_status,
        "type": ["in", KOT_DISPLAY_TYPES],
        "docstatus": 1,
        "verified": 0,
        "creation": (">=", _kot_display_since(order_status, branch)),
    }
    if branch:
        filters["branch"] = branch
    return filters


@frappe.whitelist()
def production_unit_counts(units=None):
    """Active/served/total KOT counts per production unit, windowed like the unit view."""
    if isinstance(units, str):
        units = json.loads(units)
    branch = None
    user = frappe.session.user
    if not (user == "Administrator" or "URY Admin" in frappe.get_roles(user)):
        branch = getBranch()

    # An admin sees several branches, and each follows its own shift.
    branches = [branch] if branch else frappe.get_all(
        "URY Production Unit",
        filters={"name": ["in", units]} if units else {},
        pluck="branch",
        distinct=True,
    )

    def count(order_status):
        rows = []
        for b in branches:
            rows += frappe.get_list(
                "URY KOT",
                fields=["name", "production", "invoice", "type"],
                filters=_kot_display_filters(order_status, b),
                limit_page_length=0,
            )
        orders = [r for r in rows if r.type not in CANCEL_KOT_TYPES]
        hidden = get_fully_cancelled_kots(
            [r.name for r in orders], get_reduced_quantities(r.invoice for r in orders)
        ) | get_resolved_cancel_kots([r.name for r in rows if r.type in CANCEL_KOT_TYPES])
        out = {}
        for r in rows:
            if r.name in hidden or not r.production:
                continue
            out[r.production] = out.get(r.production, 0) + 1
        return out

    active, served = count("Ready For Prepare"), count("Served")
    names = units or sorted(set(active) | set(served))
    return {
        u: {
            "active_orders": active.get(u, 0),
            "served_orders": served.get(u, 0),
            "total_orders": active.get(u, 0) + served.get(u, 0),
        }
        for u in names
    }


@frappe.whitelist()
def kot_list(production: str | None = None):
    """Active KOTs for the kitchen screen. `production` is the unit on screen;
    it does not filter the KOTs."""
    today = frappe.utils.now()
    user = frappe.session.user
    roles = frappe.get_roles(user)
    is_admin = user == "Administrator" or "URY Admin" in roles

    if is_admin:
        branch = None
    else:
        branch = getBranch()

    # Admins see every branch, so `branch` is empty for them. The open unit's
    # branch names the realtime channel and picks the alert settings.
    display_branch = branch
    if is_admin and production:
        display_branch = frappe.db.get_value("URY Production Unit", production, "branch")

    pos_profile_filters = {}
    if display_branch:
        pos_profile_filters["branch"] = display_branch

    kot_alert_time = frappe.db.get_value(
        "POS Profile", pos_profile_filters, "custom_kot_warning_time"
    )
    daily_order_number = frappe.db.get_value(
        "POS Profile", pos_profile_filters, "custom_reset_order_number_daily"
    )
    three_hours_ago = frappe.utils.add_to_date(today, hours=-3)
    audio_alert = frappe.db.get_value(
        "POS Profile", pos_profile_filters, "custom_kot_alert"
    )

    filters = _kot_display_filters("Ready For Prepare", branch)
    # The screen shows one unit's tickets, so that unit's shift sets the window.
    filters["creation"] = (">=", _kot_display_since("Ready For Prepare", display_branch))

    kotList = frappe.get_list(
        "URY KOT",
        fields=["name"],
        filters=filters,
        order_by="creation desc",
    )
    production_filters = {}
    KOT = []
    for kot in kotList:
        kotdoc = frappe.get_doc("URY KOT", kot.name)

        if kotdoc.production:
            if kotdoc.production not in production_filters:
                prod_doc = frappe.get_doc("URY Production Unit", kotdoc.production)
                if prod_doc.enable_order_type_wise_display_on_mosaic:
                    production_filters[kotdoc.production] = [row.order_type for row in prod_doc.get("order_type", [])]
                else:
                    production_filters[kotdoc.production] = None

            allowed_order_types = production_filters[kotdoc.production]
            if allowed_order_types is not None:
                invoice_order_type = frappe.db.get_value("POS Invoice", kotdoc.invoice, "order_type")
                if invoice_order_type not in allowed_order_types:
                    continue

        kotjson = json.loads(frappe.as_json(kotdoc))
        KOT.append(kotjson)
    KOT = _apply_cancellations(KOT)
    _attach_item_states(KOT)
    dashboard = build_dashboard_summary(KOT)
    return {
        "KOT": KOT,
        "Dashboard": dashboard,
        "can_clear_cancelled": is_cancel_kot_manager(),
        "Branch": display_branch,
        "kot_alert_time": kot_alert_time,
        "audio_alert": audio_alert,
        "daily_order_number":daily_order_number
    }

@frappe.whitelist()
def served_kot_list():
    today = frappe.utils.now()
    user = frappe.session.user
    roles = frappe.get_roles(user)
    is_admin = user == "Administrator" or "URY Admin" in roles

    if is_admin:
        branch = None
    else:
        branch = getBranch()

    pos_profile_filters = {}
    if branch:
        pos_profile_filters["branch"] = branch

    kot_alert_time = frappe.db.get_value(
        "POS Profile", pos_profile_filters, "custom_kot_warning_time"
    )
    daily_order_number = frappe.db.get_value(
        "POS Profile", pos_profile_filters, "custom_reset_order_number_daily"
    )
    three_hours_ago = frappe.utils.add_to_date(today, hours=-3)
    audio_alert = frappe.db.get_value(
        "POS Profile", pos_profile_filters, "custom_kot_alert"
    )

    filters = _kot_display_filters("Served", branch)

    kotList = frappe.get_list(
        "URY KOT",
        fields=["name"],
        filters=filters,
        order_by="creation desc",
    )
    production_filters = {}

    print(kotList,"kotList..................")
    KOT = []
    for kot in kotList:
        kotdoc = frappe.get_doc("URY KOT", kot.name)
        print(kot.name,".................kotdoc")
        
        if kotdoc.production:
            if kotdoc.production not in production_filters:
                prod_doc = frappe.get_doc("URY Production Unit", kotdoc.production)
                if prod_doc.enable_order_type_wise_display_on_mosaic:
                    production_filters[kotdoc.production] = [row.order_type for row in prod_doc.get("order_type", [])]
                else:
                    production_filters[kotdoc.production] = None
            
            allowed_order_types = production_filters[kotdoc.production]
            if allowed_order_types is not None:
                invoice_order_type = frappe.db.get_value("POS Invoice", kotdoc.invoice, "order_type")
                if invoice_order_type not in allowed_order_types:
                    continue

        invoice=frappe.db.get_value("URY KOT",kot.name,"invoice")
        print(invoice,".....................invoice")
        kotjson = json.loads(frappe.as_json(kotdoc))
        KOT.append(kotjson)
    KOT = _apply_cancellations(KOT)
    _attach_item_states(KOT)
    return {
        "KOT": KOT,
        "Branch": branch,
        "kot_alert_time": kot_alert_time,
        "audio_alert": audio_alert,
        "daily_order_number":daily_order_number
    }

