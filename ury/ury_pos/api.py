import frappe
import json
from frappe import _
from datetime import date, datetime, timedelta
from frappe.query_builder import Order
from frappe.query_builder.functions import Coalesce
from frappe.utils import flt, validate_phone_number

from ury.ury_pos.default_customer import get_default_customer_config
from ury.ury.api.ury_business_day import get_business_day_hours
from ury.ury.utils.branch_settings import get_branch_menu


#GetTable  decripted temporarily
# @frappe.whitelist()
# def getTable(room):
#     branch_name = getBranch()
#     tables = frappe.get_all(
#         "URY Table",
#         fields=["name", "occupied", "latest_invoice_time", "is_take_away", "restaurant_room","table_shape","no_of_seats","layout_x","layout_y"],
#         filters={"branch": branch_name,"restaurant_room":room,}
#     )
#     return tables

def resolve_restaurant_menu(branch, room=None, order_type=None, cashier=False):
    """
    Resolve and return menu for a given branch, room, and order type.

    Args:
        branch: Branch name string (already resolved)
        room: Optional room name
        order_type: Optional order type
        cashier: Boolean indicating if user is a cashier

    Returns:
        Dict with keys: items, modified_time, name
    """
    menu_items = []
    menu_items_with_image = []

    menu = get_branch_menu(branch, room=room, order_type=order_type, cashier=cashier)

    if not menu:
        frappe.throw(_("Please set a Default Menu on Branch {0}").format(branch))


    # Get menu items (your existing code)
    menu_items = frappe.get_all(
        "URY Menu Item",
        filters={"parent": menu, "disabled": 0},
        fields=["item", "item_name", "rate", "special_dish", "disabled", "course"],
        order_by="item_name asc"
    )

    menu_items_with_image = [
        {
            "item": item.item,
            "item_name": _(item.item_name) if item.item_name else item.item_name,
            "rate": item.rate,
            "special_dish": item.special_dish,
            "disabled": item.disabled,
            "item_image": frappe.db.get_value("Item", item.item, "image"),
            "course": item.course,
            "course_label": _(item.course) if item.course else item.course,
        }
        for item in menu_items
    ]
    modified = frappe.db.get_value("URY Menu", menu, "modified")


    return {
        "items": menu_items_with_image,
        "modified_time": modified,
        "name": menu
    }

@frappe.whitelist()
def getRestaurantMenu(pos_profile, room=None, order_type=None):
    # Orders of every role are priced from the order type's menu
    # (`get_menu_name`), so every role is shown that menu.
    return resolve_restaurant_menu(getBranch(), room, order_type, True)

@frappe.whitelist()
def getMenuCourses():
    courses = frappe.get_all("URY Menu Course", fields=["name", "icon"])
    return [{"name": d.name, "label": _(d.name), "icon": d.icon} for d in courses]

@frappe.whitelist()
def getBranch():
    user = frappe.session.user
    sql_query = """
        SELECT b.branch
        FROM `tabURY User` AS a
        INNER JOIN `tabBranch` AS b ON a.parent = b.name
        WHERE a.user = %s
    """
    branch_array = frappe.db.sql(sql_query, user, as_dict=True)
    if not branch_array:
        frappe.throw("User is not Associated with any Branch.Please refresh Page")

    branch_name = branch_array[0].get("branch")

    return branch_name

def _session_branch():
    """The session user's branch, or None for a user on no branch."""
    try:
        return getBranch()
    except frappe.ValidationError:
        return None


def get_branch_pos_profile(branch):
    """The branch's oldest enabled POS Profile, for code that runs with no user."""
    return frappe.db.get_value(
        "POS Profile", {"branch": branch, "disabled": 0}, order_by="creation asc"
    )


def _branch_pos_profiles(branch):
    return frappe.get_all(
        "POS Profile",
        filters={"branch": branch, "disabled": 0},
        pluck="name",
        order_by="creation asc",
    )


def get_user_pos_profiles(branch):
    """The branch's counters the session user may use.

    Those listing the user in Applicable for Users or Captains; all of them for
    Administrator and for a user listed on none.
    """
    profiles = _branch_pos_profiles(branch)
    user = frappe.session.user
    if user == "Administrator":
        return profiles
    listed = set()
    for child in ("POS Profile User", "POS Profile Captain"):
        listed.update(
            frappe.get_all(
                child,
                filters={"parent": ["in", profiles], "parenttype": "POS Profile", "user": user},
                pluck="parent",
            )
        )
    return [name for name in profiles if name in listed] or profiles


def get_open_pos_profiles(profiles):
    """Those of `profiles` that have an open shift, in the same order."""
    opened = set(
        frappe.get_all(
            "POS Opening Entry",
            filters={"pos_profile": ["in", profiles], "status": "Open", "docstatus": 1},
            pluck="pos_profile",
        )
    )
    return [name for name in profiles if name in opened]


def _own_shift_pos_profile(profiles):
    """The one of `profiles` the session user has an open shift on."""
    return frappe.db.get_value(
        "POS Opening Entry",
        {
            "user": frappe.session.user,
            "pos_profile": ["in", profiles],
            "status": "Open",
            "docstatus": 1,
        },
        "pos_profile",
    )


def get_user_pos_profile(branch, pos_profile=None):
    """The counter the session user works on now. A requested one must be theirs."""
    profiles = get_user_pos_profiles(branch)
    if pos_profile:
        if pos_profile not in profiles:
            frappe.throw(
                _("You do not have access to POS Profile {0}.").format(pos_profile),
                frappe.PermissionError,
            )
        return pos_profile

    own_shift = _own_shift_pos_profile(profiles)
    if own_shift:
        return own_shift

    user = frappe.session.user
    defaults = frappe.get_all(
        "POS Profile User",
        filters={"parent": ["in", profiles], "parenttype": "POS Profile", "user": user, "default": 1},
        pluck="parent",
    )
    candidates = get_open_pos_profiles(profiles) or profiles
    return next(iter([name for name in candidates if name in defaults] or candidates), None)


def get_settling_pos_profile(invoice, pos_profile):
    """The counter whose closing gets a payment: the payer's own shift, else the bill's
    open counter, else the requested one."""
    own_shift = _own_shift_pos_profile(get_user_pos_profiles(invoice.branch))
    if own_shift:
        return own_shift
    if get_open_pos_profiles([invoice.pos_profile]):
        return invoice.pos_profile
    return get_user_pos_profile(invoice.branch, pos_profile)


def get_requested_pos_profile(branch, pos_profile=None):
    """The counter whose settings a screen reads.

    A named one may be any of the branch: an order of another counter is shown
    with that counter's settings. Ordering and payment use `get_user_pos_profile`.
    """
    if not pos_profile:
        return get_user_pos_profile(branch)
    if frappe.db.get_value("POS Profile", pos_profile, "branch") != branch:
        frappe.throw(_("Not permitted to view this POS Profile"), frappe.PermissionError)
    return pos_profile


def get_visible_pos_profiles(branch):
    """The counters whose bills the session user sees; None for the whole branch."""
    if "System Manager" in frappe.get_roles():
        return None
    own = get_user_pos_profiles(branch)
    linked = frappe.get_all(
        "POS Profile Link",
        filters={"parent": ["in", own], "parenttype": "POS Profile"},
        pluck="pos_profile",
    )
    counters = _branch_pos_profiles(branch)
    visible = [name for name in counters if name in own or name in linked]
    return None if visible == counters else visible


def is_other_counter(invoice):
    """Whether the bill is hidden from the session user. Its waiter always sees it."""
    if invoice.get("waiter") == frappe.session.user:
        return False
    visible = get_visible_pos_profiles(invoice.get("branch"))
    return visible is not None and invoice.get("pos_profile") not in visible


def check_counter_access(invoice):
    if is_other_counter(invoice):
        frappe.throw(_("This order belongs to another counter."), frappe.PermissionError)


def get_open_shift_user(pos_profile):
    """User of the counter's open shift, preferring the session user's own; else None."""
    open_users = frappe.get_all(
        "POS Opening Entry",
        filters={"pos_profile": pos_profile, "status": "Open", "docstatus": 1},
        order_by="period_start_date desc",
        pluck="user",
    )
    if frappe.session.user in open_users:
        return frappe.session.user
    return open_users[0] if open_users else None


def get_counter_cashier(pos_profile):
    """The open shift's user, else the first user listed on the POS Profile doc."""
    return get_open_shift_user(pos_profile.name) or next(
        (row.user for row in pos_profile.applicable_for_users), None
    )


def get_user_rooms(branch):
    """The rooms the session user is limited to; None for every room.

    Those of the user's counters together. A counter with no rooms set covers
    all of them, and managers (Role Permitted For Captain Transfer) have no limit.
    """
    roles = set(frappe.get_roles())
    if "System Manager" in roles:
        return None
    rooms = set()
    for name in get_user_pos_profiles(branch):
        profile = frappe.get_cached_doc("POS Profile", name)
        if not profile.custom_rooms or roles & {row.role for row in profile.transfer_role_permissions}:
            return None
        rooms.update(row.room for row in profile.custom_rooms)
    return rooms or None


def check_room_access(table):
    branch, room = frappe.db.get_value("URY Table", table, ["branch", "restaurant_room"])
    rooms = get_user_rooms(branch)
    if rooms and room not in rooms:
        frappe.throw(_("This table is outside your counter's rooms."), frappe.PermissionError)


@frappe.whitelist()
def getRoom(branch=None):
    """The enabled rooms the session user may use."""
    branch = branch or getBranch()
    filters = {"branch": branch, "disabled": 0}
    rooms = get_user_rooms(branch)
    if rooms:
        filters["name"] = ["in", list(rooms)]
    return frappe.get_list("URY Room", filters=filters, fields=["name", "branch", "disabled"], limit=0)

@frappe.whitelist()
def getModeOfPayment(pos_profile=None):
    posDetails = getPosProfile(pos_profile)
    posProfile = posDetails["pos_profile"]
    posProfiles = frappe.get_doc("POS Profile", posProfile)
    mode_of_payments = posProfiles.payments
    modeOfPayments = []
    for mop in mode_of_payments:
        modeOfPayments.append(
            {"mode_of_payment": mop.mode_of_payment, "opening_amount": float(0)}
        )
    return modeOfPayments


@frappe.whitelist()
def get_production_units_for_branch():
	"""Fetch all production unit names for the current user's branch.

	Returns a list of production unit names that should be subscribed to for
	KOT error channels on the POS terminal.
	"""
	try:
		branch = getBranch()
	except frappe.exceptions.ValidationError:
		# Fallback if getBranch() throws (e.g., Administrator with no branch)
		return {"production_units": []}

	if not branch:
		return {"production_units": []}

	productions = frappe.get_all(
		"URY Production Unit",
		filters={"branch": branch},
		fields=["name"]
	)

	production_names = [p.name for p in productions]

	return {"production_units": production_names}


def format_merged_table_label(primary, merged_tables=None):
    if not primary:
        return ""
    partners = [p.strip() for p in (merged_tables or "").split(",") if p.strip()]
    if not partners:
        return primary
    return " + ".join([primary] + sorted(partners))


def _backfill_split_groups(invoices):
    parent_names = [
        inv["custom_split_from"]
        for inv in invoices
        if inv.get("custom_split_from") and not inv.get("custom_split_group")
    ]
    if not parent_names:
        return

    parent_rows = frappe.get_all(
        "POS Invoice",
        filters={"name": ["in", parent_names]},
        fields=["name", "custom_split_group"],
    )
    parent_group_map = {
        row.name: row.custom_split_group
        for row in parent_rows
        if row.custom_split_group
    }
    for inv in invoices:
        if not inv.get("custom_split_group") and inv.get("custom_split_from"):
            inv["custom_split_group"] = parent_group_map.get(inv["custom_split_from"])


def _enrich_split_group_meta(invoices):
    if not invoices:
        return invoices

    _backfill_split_groups(invoices)

    groups = list(
        {inv.get("custom_split_group") for inv in invoices if inv.get("custom_split_group")}
    )
    if not groups:
        for inv in invoices:
            inv["split_index"] = 0
            inv["split_total"] = 0
            inv["split_siblings"] = []
        return invoices

    group_members = frappe.db.sql(
        """
        SELECT name, custom_split_group
        FROM `tabPOS Invoice`
        WHERE custom_split_group IN %(groups)s AND docstatus < 2
        ORDER BY creation asc
        """,
        {"groups": groups},
        as_dict=True,
    )

    group_order = {}
    for row in group_members:
        group_order.setdefault(row.custom_split_group, []).append(row.name)

    for group, names in list(group_order.items()):
        children = frappe.get_all(
            "POS Invoice",
            filters={"custom_split_from": ["in", names], "docstatus": ["<", 2]},
            fields=["name"],
            order_by="creation asc",
        )
        for child in children:
            if child.name not in names:
                names.append(child.name)

    for inv in invoices:
        group = inv.get("custom_split_group")
        if not group or group not in group_order:
            inv["split_index"] = 0
            inv["split_total"] = 0
            inv["split_siblings"] = []
            continue
        names = group_order[group]
        inv["split_total"] = len(names)
        inv["split_siblings"] = [name for name in names if name != inv["name"]]
        try:
            inv["split_index"] = names.index(inv["name"]) + 1
        except ValueError:
            inv["split_index"] = 0
            inv["split_total"] = 0
            inv["split_siblings"] = []

    return invoices


@frappe.whitelist()
def get_split_group(invoice):
    pos_invoice = frappe.get_doc("POS Invoice", invoice)
    
    if not frappe.has_permission("POS Invoice", "read", doc=pos_invoice):
        frappe.throw(frappe._("Not permitted to view this order"), frappe.PermissionError)
        
    user_branch = getBranch()
    if pos_invoice.branch and user_branch and pos_invoice.branch != user_branch:
        frappe.throw(frappe._("Not permitted to view orders outside your active branch"), frappe.PermissionError)
    check_counter_access(pos_invoice)

    group = pos_invoice.custom_split_group
    if not group:
        split_from = frappe.db.get_value("POS Invoice", invoice, "custom_split_from")
        if split_from:
            group = frappe.db.get_value("POS Invoice", split_from, "custom_split_group")
    if not group:
        return {"invoices": [], "current": invoice, "group": None}

    split_fields = [
        "name",
        "custom_split_from",
        "custom_split_group",
        "invoice_printed",
        "restaurant_table",
        "custom_merged_tables",
        "rounded_total",
        "grand_total",
        "customer",
        "customer_name",
        "status",
        "docstatus",
        "posting_date",
        "posting_time",
        "order_type",
        "cashier",
        "waiter",
        "mobile_number",
        "net_total",
        "total_taxes_and_charges",
        "creation",
        "branch",
        "pos_profile",
        "additional_discount_percentage",
        "discount_amount",
    ]

    invoices = frappe.get_all(
        "POS Invoice",
        filters={"custom_split_group": group, "docstatus": ["<", 2]},
        fields=split_fields,
        order_by="creation asc",
    )

    member_names = [inv["name"] for inv in invoices]
    if member_names:
        children = frappe.get_all(
            "POS Invoice",
            filters={"custom_split_from": ["in", member_names], "docstatus": ["<", 2]},
            fields=split_fields,
            order_by="creation asc",
        )
        existing = {inv["name"] for inv in invoices}
        for child in children:
            if child.name not in existing:
                invoices.append(child)
                existing.add(child.name)

    invoices.sort(key=lambda row: row.get("creation") or row.get("name"))

    valid_invoices = []
    for inv in invoices:
        if inv.get("branch") and user_branch and inv.get("branch") != user_branch:
            continue
        if not frappe.has_permission("POS Invoice", "read", doc=inv.get("name")):
            continue
        if is_other_counter(inv):
            continue
        valid_invoices.append(inv)
    invoices = valid_invoices

    total = len(invoices)
    for index, inv in enumerate(invoices, start=1):
        inv["split_index"] = index
        inv["split_total"] = total
        inv["is_original"] = not inv.get("custom_split_from")
        inv["split_siblings"] = [row["name"] for row in invoices if row["name"] != inv["name"]]

    return {"invoices": invoices, "current": invoice, "group": group}


INVOICE_LIST_FIELDS = (
    "name", "invoice_printed", "custom_printing_time", "grand_total", "restaurant_table",
    "custom_merged_tables", "cashier", "waiter", "net_total", "posting_time",
    "total_taxes_and_charges", "customer", "status", "mobile_number", "posting_date",
    "rounded_total", "order_type", "custom_split_group", "custom_split_from",
    "custom_merged_pos_invoice", "custom_merged_total", "additional_discount_percentage",
    "discount_amount",
)


def _trim_to_requested_limit(rows, fetched_limit, status):
    """Drop the look-ahead row fetched with `limit + 1` and return `has_next`.

    "Recently Paid" is a single capped list (POS Profile `paid_limit`), so it is
    trimmed to the requested size and never reports a next page. Previously the
    look-ahead row was left in, so it returned `paid_limit + 1` invoices.
    """
    requested = fetched_limit - 1
    if status == "Recently Paid":
        del rows[requested:]
        return False
    if len(rows) == fetched_limit:
        rows.pop()
        return True
    return False


@frappe.whitelist()
def getPosInvoice(status, limit, limit_start):
    branch = getBranch()
    limit = int(limit)+1
    limit_start = int(limit_start)

    PInv = frappe.qb.DocType("POS Invoice")
    if status == "Draft":
        condition = (PInv.status == status) & (
            (PInv.invoice_printed == 1)
            | ((PInv.invoice_printed == 0) & (Coalesce(PInv.restaurant_table, "") == ""))
        )
    elif status == "Unbilled":
        condition = (
            (PInv.status == "Draft")
            & (PInv.invoice_printed == 0)
            & PInv.restaurant_table.notnull()
        )
    else:
        condition = PInv.status == ("Paid" if status == "Recently Paid" else status)

    query = (
        frappe.qb.from_(PInv)
        .select(*(PInv[field] for field in INVOICE_LIST_FIELDS))
        .where((PInv.branch == branch) & condition)
        .orderby(PInv.modified, order=Order.desc)
        .limit(limit)
        .offset(limit_start)
    )
    visible = get_visible_pos_profiles(branch)
    if visible is not None:
        query = query.where(PInv.pos_profile.isin(visible))

    updatedlist = list(query.run(as_dict=True))
    next = _trim_to_requested_limit(updatedlist, limit, status)
    updatedlist = _enrich_split_group_meta(updatedlist)
    return  { "data":updatedlist,"next":next}


@frappe.whitelist()
def searchPosInvoice(query,status):
    if not query:
        return {"data": [], "next": False}
    query = query.lower()
    filters = {"status": "Paid" if status == "Recently Paid" else status}
    
    try:
        branch = getBranch()
    except frappe.ValidationError:
        if frappe.session.user == "Administrator" or "System Manager" in frappe.get_roles():
            branch = None
        else:
            raise
            
    if branch:
        filters["branch"] = branch
        visible = get_visible_pos_profiles(branch)
        if visible is not None:
            filters["pos_profile"] = ["in", visible]

    # Add additional conditions for Unbilled status
    if status == "Unbilled":
        filters.update({
            "status":"draft",
            "restaurant_table": ["not in", [None, ""]],  # Check if restaurant_table has value
            "invoice_printed": 0  # Check if invoice_printed is 0
        })
    pos_invoices = frappe.get_all(
        "POS Invoice",
        filters=filters,           
        or_filters=[
            ["name", "like", f"%{query}%"],
            ["customer", "like", f"%{query}%"],
            ["mobile_number", "like", f"%{query}%"],
        ],
        fields=[
            "name",
            "customer",
            "grand_total",
            "posting_date",
            "posting_time",
            "order_type",
            "restaurant_table",
            "custom_merged_tables",
            "status",
            "rounded_total",
            "net_total",
            "mobile_number",
            "invoice_printed",
            "custom_printing_time",
            "cashier",
            "waiter",
            "total_taxes_and_charges",
            "custom_split_group",
            "custom_split_from",
            "custom_merged_pos_invoice",
            "custom_merged_total",
            "additional_discount_percentage",
            "discount_amount"
        ],
        limit_page_length=10 
    )
    pos_invoices = _enrich_split_group_meta(pos_invoices)
    
    return {"data": pos_invoices, "next": len(pos_invoices) == 10}
    

@frappe.whitelist()
def get_select_field_options():
    options = frappe.get_meta("POS Invoice").get_field("order_type").options
    if options:
        return [{"name": option} for option in options.split("\n")]
    else:
        return []


@frappe.whitelist()
def fav_items(customer):
    if not frappe.has_permission("Customer", "read", customer):
        frappe.throw(_("Not permitted to access this Customer"), frappe.PermissionError)

    filters = {"customer": customer}
    try:
        branch = getBranch()
        if branch:
            filters["branch"] = branch
    except frappe.exceptions.ValidationError:
        # Fallback if getBranch() throws (e.g., Administrator with no branch)
        pass

    pos_invoices = frappe.get_all(
        "POS Invoice", filters=filters, fields=["name"]
    )
    item_qty = {}

    for invoice in pos_invoices:
        pos_invoice = frappe.get_doc("POS Invoice", invoice.name)
        for item in pos_invoice.items:
            item_name = item.item_name
            qty = item.qty
            if item_name not in item_qty:
                item_qty[item_name] = 0
            item_qty[item_name] += qty

    favorite_items = [
        {"item_name": item_name, "qty": qty} for item_name, qty in item_qty.items()
    ]
    return favorite_items

@frappe.whitelist()
def getPosProfile(pos_profile=None):
    branchName = getBranch()
    waiter = frappe.session.user
    bill_present = False
    qz_host = None
    printer = None
    cashier = None
    owner = None
    posProfile = get_requested_pos_profile(branchName, pos_profile)
    pos_profiles = frappe.get_doc("POS Profile", posProfile)
    global_defaults = frappe.get_single('Global Defaults')
    disable_rounded_total = global_defaults.disable_rounded_total
    

    if pos_profiles.branch == branchName:
        pos_profile_name = pos_profiles.name
        warehouse = pos_profiles.warehouse
        branch = pos_profiles.branch
        company = pos_profiles.company
        tableAttention = pos_profiles.table_attention_time
        print_format = pos_profiles.print_format
        paid_limit=pos_profiles.paid_limit
        enable_discount = pos_profiles.custom_enable_discount
        edit_order_type = pos_profiles.custom_edit_order_type
        enable_kot_reprint = pos_profiles.custom_enable_kot_reprint
        invoice_warning_time = pos_profiles.custom_invoice_warning_time or 0
        enable_payment_without_printing = pos_profiles.get("custom_enable_payment_without_printing") or 0
        disable_print_status_tracking = getattr(pos_profiles, "custom_disable_print_status_tracking", 0)
        disable_cart_kot_status = getattr(pos_profiles, "custom_disable_cart_kot_status", 0)
        cashier = get_counter_cashier(pos_profiles)
        owner = cashier

        qz_print = pos_profiles.qz_print
        print_type = None

        printers = []
        for pos_profile in pos_profiles.printer_settings:
            
            if pos_profile.bill == 1:
                printers.append(pos_profile.printer)
                bill_present = True
                
        if printers:
            printer = ",".join(printers)

        if qz_print == 1:
            print_type = "qz"
            qz_host = pos_profiles.qz_host

        elif bill_present == True:
            print_type = "network"

        else:
            print_type = "socket"

    invoice_details = {
        "pos_profile": pos_profile_name,
        "branch": branch,
        "company": company,
        "country": getattr(pos_profiles, "country", None) or frappe.db.get_value("Company", company, "country"),
        "waiter": waiter,
        "warehouse": warehouse,
        "cashier": cashier,
        "print_format": print_format,
        "qz_print": qz_print,
        "qz_host": qz_host,
        "printer": printer,
        "print_type": print_type,
        "tableAttention": tableAttention,
        "paid_limit":paid_limit,
        "disable_rounded_total":disable_rounded_total,
        "enable_discount":enable_discount,
        "max_discount_percentage": flt(pos_profiles.get("custom_max_discount_percentage")),
        "owner":owner,
        "edit_order_type":edit_order_type,
        "enable_kot_reprint":enable_kot_reprint,
        "custom_invoice_warning_time":invoice_warning_time,
        "enable_payment_without_printing":enable_payment_without_printing,
        "custom_disable_print_status_tracking":disable_print_status_tracking,
        "custom_disable_cart_kot_status":disable_cart_kot_status,
        "show_image": pos_profiles.get("show_image") or 0,
        **get_default_customer_config(pos_profiles),
    }

    return invoice_details


@frappe.whitelist()
def getPosProfileFull(pos_profile):
    """Return the subset of POS Profile fields the POS frontend needs beyond
    getPosProfile()'s limited set (role-permission child tables, company/branch
    identity fields, etc). Cashier/Captain roles don't have doctype-level read
    permission on POS Profile, so the frontend can't fetch these via the raw
    `/api/resource/POS Profile/<name>` REST read - this whitelisted method
    reads server-side instead, scoped to the caller's own branch.
    """
    branch_name = getBranch()
    profile = frappe.get_doc("POS Profile", pos_profile)
    if profile.branch != branch_name:
        frappe.throw(frappe._("Not permitted to view this POS Profile"), frappe.PermissionError)

    return {
        "name": profile.name,
        "owner": profile.owner,
        "creation": profile.creation,
        "modified": profile.modified,
        "modified_by": profile.modified_by,
        "docstatus": profile.docstatus,
        "idx": profile.idx,
        "company": profile.company,
        "customer": profile.customer,
        "country": profile.country or frappe.db.get_value("Company", profile.company, "country"),
        "disabled": profile.disabled,
        "warehouse": profile.warehouse,
        "campaign": profile.get("campaign"),
        "company_address": profile.company_address,
        # Deprecated alias of `branch`; the POS frontends gate menu loading on it until they read `branch`.
        "restaurant": profile.branch,
        "branch": profile.branch,
        "currency": profile.currency,
        "paid_limit": profile.paid_limit,
        "role_allowed_for_billing": [row.as_dict() for row in profile.role_allowed_for_billing],
        "role_restricted_for_table_order": [row.as_dict() for row in profile.role_restricted_for_table_order],
        "transfer_role_permissions": [row.as_dict() for row in profile.transfer_role_permissions],
        "role_allowed_for_table_transfer": [
            row.as_dict() for row in (profile.get("role_allowed_for_table_transfer") or [])
        ],
        "role_masked_for_amounts": [row.as_dict() for row in (profile.get("role_masked_for_amounts") or [])],
        "view_all_status": profile.get("view_all_status"),
        "custom_daily_pos_close": profile.get("custom_daily_pos_close"),
        "print_format": profile.print_format,
        "enable_payment_without_printing": profile.get("custom_enable_payment_without_printing") or 0,
        "custom_enable_payment_without_printing": profile.get("custom_enable_payment_without_printing") or 0,
        "show_image": profile.get("show_image") or 0,
        **get_default_customer_config(profile),
    }


@frappe.whitelist()
def getPosInvoiceItems(invoice):
    itemDetails = []
    taxDetails = []
    orderdItems = frappe.get_doc("POS Invoice", invoice)
    
    if not frappe.has_permission("POS Invoice", "read", doc=orderdItems):
        frappe.throw(frappe._("Not permitted to view this order"), frappe.PermissionError)
        
    user_branch = getBranch()
    if orderdItems.branch and user_branch and orderdItems.branch != user_branch:
        frappe.throw(frappe._("Not permitted to view orders outside your active branch"), frappe.PermissionError)
    check_counter_access(orderdItems)

    posItems = orderdItems.items
    for items in posItems:
        itemDetails.append(
            {
                "name": items.name,
                "item_name": items.item_name,
                "qty": items.qty,
                "rate": items.rate,
                "amount": items.amount,
                "is_disposable": items.is_disposable,
            }
        )
    taxDetail = orderdItems.taxes
    for tax in taxDetail:
        description = tax.description
        rate = tax.tax_amount
        taxDetails.append(
            {
                "description": description,
                "rate": rate,
            }
        )
    return itemDetails, taxDetails


@frappe.whitelist()
def posOpening():
    branchName = getBranch()
    pos_opening_list = frappe.get_all(
        "POS Opening Entry",
        fields=["name", "docstatus", "status", "posting_date"],
        filters={"branch": branchName},
    )
    flag = 1
    for pos_opening in pos_opening_list:
        if pos_opening.status == "Open" and pos_opening.docstatus == 1:
            flag = 0
    if flag == 1:
        frappe.msgprint(title="Message", indicator="red", msg=("Please Open POS Entry"))
    return flag


@frappe.whitelist()
def getAggregator():
    branchName = getBranch()
    aggregatorList = frappe.get_all(
        "Aggregator Settings",
        fields=["customer"],
        filters={"parent": branchName, "parenttype": "Branch"},
    )
    return aggregatorList


@frappe.whitelist()
def getAggregatorItem(aggregator):
    branchName = getBranch()
    aggregatorItem = []
    aggregatorItemList = []
    priceList = frappe.db.get_value(
        "Aggregator Settings",
        {"customer": aggregator, "parent": branchName, "parenttype": "Branch"},
        "price_list",
    )
    aggregatorItem = frappe.get_all(
        "Item Price",
        fields=["item_code", "item_name", "price_list_rate"],
        filters={"selling": 1, "price_list": priceList},
    )
    aggregatorItemList = [
        {
            "item": item.item_code,
            "item_name": item.item_name,
            "rate": item.price_list_rate,
            "item_image": frappe.db.get_value("Item", item.item, "image"),
        }
        for item in aggregatorItem
        if not frappe.db.get_value("Item", item.item_code, "disabled")
    ]
    return aggregatorItemList

@frappe.whitelist()
def getAggregatorMOP(aggregator):
    branchName = getBranch()
    
    modeOfPayment = frappe.db.get_value(
        "Aggregator Settings",
        {"customer": aggregator, "parent": branchName, "parenttype": "Branch"},
        "mode_of_payments",
    )
    modeOfPaymentsList = []
    modeOfPaymentsList.append(
            {"mode_of_payment": modeOfPayment, "opening_amount": float(0)}
    )
    return modeOfPaymentsList
def validate_customer_mobile(mobile_number, country=None):
    from frappe.geo.country_info import get_all
    import phonenumbers

    mobile_number = str(mobile_number or "").strip()
    if not mobile_number:
        frappe.throw(_("Mobile Number is required"))

    # Also run standard validate_phone_number to preserve existing mock expectations
    try:
        validate_phone_number(mobile_number, throw=True)
    except Exception:
        frappe.throw(_("Invalid mobile number format"))

    country_code = None
    calling_code = None
    if country:
        all_info = get_all()
        c_info = all_info.get(country) or {}
        country_code = (c_info.get("code") or "").upper() or None
        calling_code = c_info.get("isd")

    clean_mobile = mobile_number.replace(" ", "")
    if calling_code and clean_mobile in (calling_code, calling_code.lstrip("+")):
        frappe.throw(_("Mobile Number is required"))

    is_valid = False
    try:
        parsed = phonenumbers.parse(mobile_number, country_code)
        is_valid = phonenumbers.is_valid_number(parsed)
    except Exception:
        is_valid = False

    if not is_valid:
        error_msg = _("Invalid mobile number {0} for {1}").format(mobile_number, country) if country else _("Invalid mobile number format")
        frappe.throw(error_msg)


@frappe.whitelist()
def create_customer(customer_name, mobile_number=None, customer_group="Individual", territory=None, pos_profile=None):
    if not frappe.has_permission("Customer", "create"):
        frappe.throw(_("Not permitted to create customers"), frappe.PermissionError)

    if not customer_name:
        frappe.throw(_("Customer name is required"))
    if not mobile_number:
        frappe.throw(_("Mobile Number is required"))

    country = None
    if pos_profile:
        country = frappe.db.get_value("POS Profile", pos_profile, "country")
        if not country:
            company = frappe.db.get_value("POS Profile", pos_profile, "company")
            if company:
                country = frappe.db.get_value("Company", company, "country")

    if not country:
        try:
            branch = getBranch()
            if branch:
                pos_profile_name = get_branch_pos_profile(branch)
                if pos_profile_name:
                    country = frappe.db.get_value("POS Profile", pos_profile_name, "country")
                    if not country:
                        company = frappe.db.get_value("POS Profile", pos_profile_name, "company")
                        if company:
                            country = frappe.db.get_value("Company", company, "country")
        except Exception:
            pass

    if not country:
        country = frappe.db.get_single_value("System Settings", "country")

    validate_customer_mobile(mobile_number, country)

    """Create a new customer"""
    try:
        if not territory:
            territory = frappe.db.get_single_value("Selling Settings", "territory")

        if territory and not frappe.db.exists("Territory", territory):
            fallback_territory = frappe.db.get_single_value("Selling Settings", "territory")
            if fallback_territory and frappe.db.exists("Territory", fallback_territory):
                territory = fallback_territory
            else:
                territory = frappe.db.get_value("Territory", {"is_group": 1}, "name") or territory

        customer = frappe.get_doc({
            "doctype": "Customer",
            "customer_name": customer_name,
            "mobile_number": mobile_number,
            "customer_group": customer_group,
            "territory": territory
        })
        customer.insert(ignore_permissions=False)
        frappe.db.commit()

        return {
            "status": "success",
            "message": "Customer created successfully",
            # Additive link id — distinct from display `customer_name` when
            # naming series ≠ customer_name (e.g. CUST-00042 vs "Alice").
            "name": customer.name,
            "customer_name": customer_name,
            "mobile_number": mobile_number,
            "customer_group": customer_group,
            "territory": territory
        }

    except Exception as e:
        frappe.log_error(message=frappe.get_traceback(), title="Customer Creation Failed")
        return {
            "status": "error",
            "message": str(e)
        }

@frappe.whitelist()
def get_open_pos_opening_entries(pos_profile):
    """Currently open (status=Open, submitted) POS Opening Entries for the
    given POS Profile. Backs the React Closing flow (pos-closing-api.ts's
    getOpenPosOpeningEntries) so it can find the requesting user's own
    session -- referenced there since the POSClosingDialog work landed, but
    never actually implemented until now (found via a live E2E test: the
    Close Shift dialog failed outright with "no attribute
    'get_open_pos_opening_entries'").

    Scoped by branch (the POS Profile must belong to the session user's
    branch) and, for non-supervisors, by user (only their own open entries
    are returned) -- matches this file's existing getBranch()/System Manager
    supervisor-bypass convention used elsewhere (e.g. searchPosInvoice,
    fav_items).
    """
    if not frappe.has_permission("POS Opening Entry", "read"):
        frappe.throw(_("Not permitted to view POS Opening Entries."), frappe.PermissionError)

    session_user = frappe.session.user
    is_supervisor = session_user == "Administrator" or "System Manager" in frappe.get_roles()

    try:
        session_branch = getBranch()
    except frappe.ValidationError:
        if is_supervisor:
            # Supervisors may not be mapped to a branch
            session_branch = None
        else:
            raise

    profile_branch = frappe.db.get_value("POS Profile", pos_profile, "branch")

    if not profile_branch:
        frappe.throw(
            _("POS Profile {0} not found.").format(pos_profile),
            frappe.DoesNotExistError,
        )

    if session_branch and profile_branch != session_branch:
        frappe.throw(
            _("You do not have permission to access opening entries for POS Profile {0}.").format(
                pos_profile
            ),
            frappe.PermissionError,
        )

    filters = {
        "pos_profile": pos_profile,
        "status": "Open",
        "docstatus": 1,
    }

    # Non-supervisors only see their own open entries
    if not is_supervisor:
        filters["user"] = session_user

    return frappe.get_all(
        "POS Opening Entry",
        filters=filters,
        fields=["name", "period_start_date", "user", "pos_profile"],
    )


@frappe.whitelist()
def validate_pos_close(pos_profile):
    if not frappe.db.get_value("POS Profile", pos_profile, "custom_daily_pos_close"):
        return "Success"

    branch = frappe.db.get_value("POS Profile", pos_profile, "branch")
    business_date = (frappe.utils.now_datetime() - timedelta(hours=get_business_day_hours(branch))).date()

    # A shift from any earlier business day, not only yesterday's, must still be closed.
    unclosed_pos_opening = frappe.db.exists(
        "POS Opening Entry",
        {
            "posting_date": ["<", business_date],
            "status": "Open",
            "pos_profile": pos_profile,
            "docstatus": 1,
        },
    )

    return "Failed" if unclosed_pos_opening else "Success"


def _get_allowed_pos_profiles(company: str, user: str, branch: str | None = None) -> list:
    """Return POS Profiles the user may open for the given company.

    Replicates ``erpnext.accounts.doctype.pos_profile.pos_profile.pos_profile_query``:
    non-disabled profiles for the company where the user is listed in
    ``applicable_for_users`` or where ``applicable_for_users`` is empty. Also
    limited to ``branch`` when given, and leaves out a profile that lists the
    user only as a captain.

    Returns a list of ``{"name": ..., "label": ...}`` dicts suitable for the
    ORI POS Opening screen.
    """
    if not company or not user:
        return []

    filters = {"company": company, "disabled": 0}
    if branch:
        filters["branch"] = branch
    profiles = frappe.get_all("POS Profile", filters=filters, fields=["name"])
    if not profiles:
        return []

    profile_names = [p["name"] for p in profiles]

    # Bulk-fetch applicable users for all candidate profiles.
    user_rows = frappe.get_all(
        "POS Profile User",
        filters={"parent": ["in", profile_names], "parenttype": "POS Profile"},
        fields=["parent", "user"],
    )

    profile_users = {}
    for row in user_rows:
        profile_users.setdefault(row["parent"], set()).add(row["user"])

    captain_of = set(
        frappe.get_all(
            "POS Profile Captain",
            filters={"parent": ["in", profile_names], "parenttype": "POS Profile", "user": user},
            pluck="parent",
        )
    )

    allowed_names = [
        name
        for name in profile_names
        if user in profile_users.get(name, ())
        or (not profile_users.get(name) and name not in captain_of)
    ]

    if not allowed_names:
        return []

    return [{"name": name, "label": name} for name in sorted(allowed_names)]


@frappe.whitelist()
def create_pos_opening_entry(pos_profile: str, company: str = None, balance_details=None) -> dict:
    """Create and submit a POS Opening Entry for the ORI native screen.

    Wraps the standard ERPNext flow but fills URY-mandatory fields
    (branch and company) from the selected POS Profile so ORI
    users do not need to leave the React app, and so a caller cannot submit
    an Opening Entry against a company the POS Profile isn't actually
    configured for.

    ``balance_details`` may be a JSON string (legacy Desk shape) or a list of
    ``{"mode_of_payment": ..., "opening_amount": ...}`` dicts.
    """
    if not frappe.has_permission("POS Opening Entry", "create"):
        frappe.throw(_("Not permitted to create POS Opening Entry"), frappe.PermissionError)

    if not frappe.has_permission("POS Opening Entry", "submit"):
        frappe.throw(_("Not permitted to submit POS Opening Entry"), frappe.PermissionError)

    if isinstance(balance_details, str):
        balance_details = json.loads(balance_details)

    pos_profile_doc = frappe.get_doc("POS Profile", pos_profile)

    if not pos_profile_doc.branch:
        frappe.throw(_("POS Profile {0} has no Branch").format(pos_profile_doc.name))
    if not pos_profile_doc.company:
        frappe.throw(_("Selected POS Profile has no Company."))

    if not frappe.has_permission("POS Profile", "read", doc=pos_profile_doc):
        frappe.throw(_("Not permitted to use this POS Profile."), frappe.PermissionError)

    # U24: derive company from the resolved POS Profile the same way
    # branch already is, rather than trusting a caller-supplied
    # value that may not match the profile at all.
    company = pos_profile_doc.company

    allowed = _get_allowed_pos_profiles(company, frappe.session.user, _session_branch())
    if pos_profile not in [row["name"] for row in allowed]:
        frappe.throw(_("Not permitted to use this POS Profile."), frappe.PermissionError)

    for entry in balance_details or []:
        opening_amount = entry.get("opening_amount") if isinstance(entry, dict) else None
        if opening_amount is not None and frappe.utils.flt(opening_amount) < 0:
            frappe.throw(_("Opening amount cannot be negative."))

    opening = frappe.get_doc(
        {
            "doctype": "POS Opening Entry",
            "period_start_date": frappe.utils.get_datetime(),
            "posting_date": frappe.utils.getdate(),
            "user": frappe.session.user,
            "company": company,
            "pos_profile": pos_profile,
            "branch": pos_profile_doc.branch,
        }
    )
    opening.set("balance_details", balance_details)
    opening.submit()

    return opening.as_dict()


@frappe.whitelist()
def get_pos_opening_screen_data(pos_profile: str | None = None) -> dict:
    """Return the full context needed by the ORI native POS Opening screen.

    This is a read-only, permission-aware context call. It aggregates the
    current user/company, the POS Profiles the user may open, the active
    POS Profile data (including branch),
    payment modes seeded with an opening amount of zero, the daily-close
    pre-check status, create/submit permission flags, and any existing open
    POS Opening Entry for the current user.

    The method does not create or mutate any document; submit-time
    validations (payment accounts, duplicate entries) remain on the server.
    """
    user = frappe.session.user

    # Company resolution: user default first, then global default.
    company = frappe.defaults.get_user_default("Company")
    if not company:
        company = frappe.db.get_default("Company")

    allowed_profiles = _get_allowed_pos_profiles(company, user, _session_branch())
    allowed_names = [row["name"] for row in allowed_profiles]

    if pos_profile not in allowed_names:
        # Offer a counter that is still free when another one is already open.
        opened = get_open_pos_profiles(allowed_names)
        free = [name for name in allowed_names if name not in opened]
        pos_profile = free[0] if opened and free else None

    # Resolve the active POS Profile: the requested or free one,
    # else the existing URY helper's, else the first allowed profile.
    pos_profile_data = None
    pos_profile_name = None
    try:
        pos_profile_data = getPosProfile(pos_profile)
        pos_profile_name = pos_profile_data.get("pos_profile")
    except Exception:
        pos_profile_data = None
        pos_profile_name = None

    if allowed_names and pos_profile_name not in allowed_names:
        pos_profile_name = allowed_profiles[0]["name"]
        try:
            pos_profile_doc = frappe.get_doc("POS Profile", pos_profile_name)
            pos_profile_data = {
                "pos_profile": pos_profile_doc.name,
                "branch": pos_profile_doc.branch,
                "company": pos_profile_doc.company,
                # Deprecated alias of `branch`.
                "restaurant": pos_profile_doc.branch,
                "warehouse": pos_profile_doc.warehouse,
                "cashier": user,
                "custom_daily_pos_close": pos_profile_doc.custom_daily_pos_close,
            }
        except Exception:
            pos_profile_data = None

    # Payment modes with opening_amount default 0.
    payment_modes = []
    if pos_profile_name:
        try:
            pos_profile_doc = frappe.get_doc("POS Profile", pos_profile_name)
            payment_modes = [
                {"mode_of_payment": mop.mode_of_payment, "opening_amount": 0.0}
                for mop in pos_profile_doc.payments
            ]
        except Exception:
            payment_modes = []

    # Daily close pre-check for the selected POS Profile.
    daily_close_pending = False
    if pos_profile_name:
        try:
            daily_close_pending = validate_pos_close(pos_profile_name) == "Failed"
        except Exception:
            daily_close_pending = False

    # DocType permission flags for POS Opening Entry.
    can_create = bool(frappe.has_permission("POS Opening Entry", "create"))
    can_submit = bool(frappe.has_permission("POS Opening Entry", "submit"))

    # Existing open entries for the current user (user-wide check).
    open_entries = frappe.get_all(
        "POS Opening Entry",
        filters={
            "user": user,
            "docstatus": 1,
            "status": "Open",
        },
        fields=[
            "name",
            "company",
            "pos_profile",
            "period_start_date",
            "branch",
            "status",
        ],
        order_by="period_start_date desc",
    )

    # Currency information for display.
    company_currency = None
    currency_symbol = None
    if company:
        try:
            company_doc = frappe.get_doc("Company", company)
            company_currency = company_doc.default_currency
            currency_symbol = frappe.db.get_value(
                "Currency", company_currency, "symbol"
            )
        except Exception:
            company_currency = None
            currency_symbol = None

    user_full_name = None
    try:
        user_full_name = frappe.db.get_value("User", user, "full_name")
    except Exception:
        user_full_name = None

    return {
        "user": user,
        "user_full_name": user_full_name,
        "company": company,
        "company_currency": company_currency,
        "currency_symbol": currency_symbol,
        "allowed_profiles": allowed_profiles,
        "selected_profile": pos_profile_name,
        "branch": pos_profile_data.get("branch") if pos_profile_data else None,
        # Deprecated alias of `branch`; kept until the POS frontends stop reading it.
        "restaurant": pos_profile_data.get("branch") if pos_profile_data else None,
        "payment_modes": payment_modes,
        "daily_close_pending": daily_close_pending,
        "permissions": {"create": can_create, "submit": can_submit},
        "open_entries": open_entries,
    }


def _validate_checklist_branch(pos_profile):
    """Ensure the session user's branch matches the given POS Profile's branch."""
    session_branch = getBranch()
    profile_branch = frappe.db.get_value("POS Profile", pos_profile, "branch")

    if not profile_branch:
        frappe.throw(
            _("POS Profile {0} not found.").format(pos_profile),
            frappe.DoesNotExistError,
        )

    if profile_branch != session_branch:
        frappe.throw(
            _("You do not have permission to access the checklist for POS Profile {0}.").format(
                pos_profile
            ),
            frappe.PermissionError,
        )


# Dependent Checklist Option -> the checklist-type gates that collect it.
# Opening runs RM -> Cashier -> Order Taker; Closing runs the reverse. The
# phase-explicit options let each role have distinct opening and closing
# goals; the legacy names keep their original phase binding so existing
# configurations do not break.
OPTIONS_BY_CHECKLIST_TYPE = {
    "Opening": [
        "POS Opening Entry",
        "Order Taking",  # legacy: binds order-taker goals to the opening gate
        "RM Opening Checklist",
        "Order Taker Opening Checklist",
    ],
    "Closing": [
        "POS Closing Entry",
        "RM Checklist",  # legacy: binds RM goals to the closing gate
        "RM Closing Checklist",
        "Order Taker Closing Checklist",
    ],
}

# Canonical role order for the checklist sequence. Names are matched by
# substring (case-insensitive) so custom role names ("Restaurant Manager",
# "URY Manager", ...) classify without hardcoding exact names.
_ROLE_RANK_TOKENS = (
    ("manager", 0),
    ("cashier", 1),
    ("captain", 2),
    ("order", 2),
    ("waiter", 2),
)

ROLE_RANK_LABELS = {0: "Restaurant Manager", 1: "Cashier", 2: "Order Taker"}


def _role_rank(role):
    name = (role or "").lower()
    for token, rank in _ROLE_RANK_TOKENS:
        if token in name:
            return rank
    return None


def _role_label(role):
    rank = _role_rank(role)
    return ROLE_RANK_LABELS.get(rank, role)


def _phase_dependent_rows(pos_profile, checklist_type):
    """Dependent Checklist rows of this POS Profile that belong to the given
    checklist phase (opening or closing)."""
    mapped_options = OPTIONS_BY_CHECKLIST_TYPE.get(checklist_type) or []
    if not mapped_options:
        return []
    rows = frappe.get_all(
        "Dependent Checklist",
        fields=["quality_checklist", "select_2", "role"],
        filters={"parent": pos_profile, "parenttype": "POS Profile"},
    )
    return [row for row in rows if row.select_2 in mapped_options]


def _goal_submitted(goal, branch, period_date, owner=None):
    """True when the goal's checklist has been SUBMITTED for this
    branch/business day: a review exists whose objectives all carry an
    explicit result. PASS and FAIL are both valid responses -- a failed
    objective records the failure but never blocks submission or the role
    hierarchy."""
    filters = {"goal": goal, "branch": branch, "date": period_date}
    if owner:
        filters["owner"] = owner
    return bool(
        frappe.db.exists(
            "Quality Review",
            {**filters, "status": ["in", ["Passed", "Failed"]]},
        )
    )


def _goal_submitted_since(goal, branch, since):
    """True when a submitted checklist (any PASS/FAIL mix) exists created at
    or after `since` -- the closing flow anchors on the shift period start."""
    return bool(
        frappe.get_all(
            "Quality Review",
            filters={
                "goal": goal,
                "branch": branch,
                "creation": [">=", since],
                "status": ["in", ["Passed", "Failed"]],
            },
            pluck="name",
            limit=1,
        )
    )


def _checklist_blocker(rows, checklist_type, branch, period_date, user_roles):
    """Earliest role in the phase sequence whose checklists are not all
    SUBMITTED (a submitted checklist may contain FAIL objectives -- that is
    a valid response, not a blocker).

    Opening runs ascending rank (RM -> Cashier -> Order Taker); Closing runs
    descending (Order Taker -> Cashier -> RM). A user acts at their lowest
    configured rank and is blocked by the roles that must finish before that
    step. Returns {"role", "role_label", "goals"} or None.
    """
    if not rows:
        return None
    ranked = {}
    for row in rows:
        rank = _role_rank(row.role)
        if rank is None:
            continue
        ranked.setdefault(rank, {}).setdefault(row.role, [])
        if row.quality_checklist not in ranked[rank][row.role]:
            ranked[rank][row.role].append(row.quality_checklist)

    position = _user_position_rank(rows, user_roles)
    if position is None:
        return None
    if checklist_type == "Opening":
        # RM first: lower ranks must finish before the user's step.
        predecessors = sorted(rank for rank in ranked if rank < position)
    else:
        # Closing runs in reverse (Order Taker first): higher ranks must
        # finish before the user's step.
        predecessors = sorted(
            (rank for rank in ranked if rank > position), reverse=True
        )

    for rank in predecessors:
        for role, goals in ranked[rank].items():
            unsubmitted = [
                goal for goal in goals if not _goal_submitted(goal, branch, period_date)
            ]
            if unsubmitted:
                return {
                    "role": role,
                    "role_label": _role_label(role),
                    "rank": rank,
                    "goals": unsubmitted,
                }
    return None


def _checklist_period_date(branch):
    """Date the grillax validations compare Quality Reviews against: the open
    shift's posting date when one exists, else today."""
    open_shift = frappe.get_all(
        "POS Opening Entry",
        fields=["posting_date"],
        filters={"branch": branch, "docstatus": 1, "status": "Open"},
        limit=1,
    )
    if open_shift:
        return open_shift[0].posting_date
    return date.today()


def _existing_goal_review(goal, branch, period_date):
    """The session user's live Quality Review for this goal/period, if any.

    No document-status filter: ERPNext derives the review's doc-level status
    from its rows, so a review recording a failure has status "Failed" -- it
    is still the user's live review and must be found for updates/resume."""
    name = frappe.db.exists(
        "Quality Review",
        {
            "goal": goal,
            "branch": branch,
            "date": period_date,
            "owner": frappe.session.user,
        },
    )
    return frappe.get_doc("Quality Review", name) if name else None


def _goal_objectives(goal):
    return frappe.get_doc("Quality Goal", goal).objectives or []


def _user_position_rank(rows, user_roles):
    """The user's step in the phase sequence: their lowest rank among the
    roles actually configured on this POS Profile. None when the user has no
    ranked role here."""
    configured_ranks = {
        _role_rank(row.role) for row in rows if row.role in set(user_roles)
    }
    configured_ranks.discard(None)
    return min(configured_ranks) if configured_ranks else None


def _own_position_goals(rows, user_roles):
    """Goals the user must complete themselves: rows whose role is one of
    theirs at their sequence position."""
    if not rows:
        return []
    position = _user_position_rank(rows, user_roles)
    if position is None:
        return []
    return [
        row.quality_checklist
        for row in rows
        if row.role in set(user_roles) and _role_rank(row.role) == position
    ]


def _throw_blocked(blocked_by, checklist_type):
    phase = _("Opening") if checklist_type == "Opening" else _("Closing")
    frappe.throw(
        _(
            "{0} {1} Checklist is not completed yet. Please ask the {2} to complete it before continuing."
        ).format(blocked_by["role_label"], phase, blocked_by["role_label"]),
        frappe.PermissionError,
    )


def _item_status(state):
    """Resolve a submitted item's explicit status. New frontends send
    status="Passed"/"Failed"; the legacy is_checked contract maps
    True -> Passed and False/omitted -> Open."""
    status = state.get("status")
    if status in ("Passed", "Failed"):
        return status
    return "Passed" if state.get("is_checked") else "Open"


def _require_remarks_for_failures(item_states):
    for label, state in item_states.items():
        if _item_status(state) == "Failed" and not (state.get("remarks") or "").strip():
            frappe.throw(
                _("Remarks are required for failed checklist items: {0}").format(label),
                frappe.ValidationError,
            )


def _review_row(objective, state):
    return {
        "objective": objective.objective,
        "target": objective.target,
        "uom": objective.uom,
        "status": _item_status(state),
        "review": state.get("remarks") or "",
    }


def _create_goal_review(goal, branch, period_date, item_states):
    """Create the Quality Review that satisfies the grillax checklist
    validations (POS Opening/Closing hooks) for one Dependent Checklist goal.
    Each objective's status mirrors the checkbox the user actually ticked in
    the POS checklist UI."""
    review = frappe.new_doc("Quality Review")
    review.goal = goal
    review.date = period_date
    review.branch = branch
    review.employee = frappe.session.user
    remarks = next(
        (state.get("remarks") for state in item_states.values() if state.get("remarks")),
        None,
    )
    if remarks:
        review.additional_information = remarks

    for objective in _goal_objectives(goal):
        review.append("reviews", _review_row(objective, item_states.get(objective.objective, {})))

    review.insert()
    return review.name


def _update_goal_review(review, item_states):
    """Fold a resubmitted checklist into the existing review: update statuses
    for objectives already on it, append rows for objectives it doesn't have."""
    seen = {row.objective for row in review.reviews or []}
    for row in review.reviews or []:
        state = item_states.get(row.objective)
        if state is None:
            continue
        row.status = _item_status(state)
        if state.get("remarks"):
            row.review = state["remarks"]

    for objective in _goal_objectives(review.goal):
        if objective.objective in seen:
            continue
        review.append(
            "reviews",
            _review_row(objective, item_states.get(objective.objective, {})),
        )

    review.save()
    return review.name


@frappe.whitelist()
def get_checklist(pos_profile, checklist_type):
    _validate_checklist_branch(pos_profile)

    # Role-based sequence (grillax port): Opening runs RM -> Cashier ->
    # Order Taker, Closing the reverse. The gate stays closed -- with a
    # specific blocker message -- until every role before the user's step has
    # SUBMITTED its checklist for this branch/business day (any PASS/FAIL
    # mix; submission, not passing, is what unlocks the next role).
    branch = getBranch()
    rows = _phase_dependent_rows(pos_profile, checklist_type)
    user_roles = frappe.get_roles()
    period_date = _checklist_period_date(branch) if rows else None
    blocked_by = (
        _checklist_blocker(rows, checklist_type, branch, period_date, user_roles)
        if rows
        else None
    )
    if blocked_by:
        return {
            "items": [],
            "log_name": None,
            "log_status": None,
            "blocked_by": blocked_by,
        }
    goals = _own_position_goals(rows, user_roles)
    goal_items = []
    for goal in goals:
        review = _existing_goal_review(goal, branch, period_date)
        states = (
            {row.objective: row for row in review.reviews or []} if review else {}
        )
        objectives = [o.objective for o in _goal_objectives(goal)]
        if not objectives:
            # Goal without configured objectives: the goal name is the item.
            if not review:
                goal_items.append(
                    {
                        "item_label": goal,
                        "is_mandatory": 1,
                        "applies_to": checklist_type,
                        "goal": goal,
                        "status": None,
                        "remarks": "",
                    }
                )
            continue
        # Only objectives with NO explicit result resurface. FAIL is a valid
        # final response: it is recorded on the review and must not keep the
        # item (or the user) in the gate.
        remaining = [
            o for o in objectives if states.get(o) is None or states[o].status == "Open"
        ]
        if remaining:
            goal_items += [
                {
                    "item_label": o,
                    "is_mandatory": 1,
                    "applies_to": checklist_type,
                    "goal": goal,
                    "status": (
                        states[o].status
                        if states.get(o) and states[o].status in ("Passed", "Failed")
                        else None
                    ),
                    "remarks": (states[o].review or "") if states.get(o) else "",
                }
                for o in remaining
            ]

    return {
        "items": goal_items,
        "log_name": None,
        "log_status": "Complete" if not goal_items else None,
        "blocked_by": None,
    }


@frappe.whitelist()
def submit_checklist(pos_profile, checklist_type, items, pos_opening_entry=None):
    _validate_checklist_branch(pos_profile)

    # Same role-sequence gate as get_checklist, enforced server-side so the
    # order cannot be bypassed by calling the API directly.
    branch = getBranch()
    rows = _phase_dependent_rows(pos_profile, checklist_type)
    user_roles = frappe.get_roles()
    period_date = _checklist_period_date(branch) if rows else None
    blocked_by = (
        _checklist_blocker(rows, checklist_type, branch, period_date, user_roles)
        if rows
        else None
    )
    if blocked_by:
        _throw_blocked(blocked_by, checklist_type)

    goals = _own_position_goals(rows, user_roles)

    if not goals:
        return {
            "status": "Complete",
            "name": None,
        }

    items = json.loads(items)

    # A FAIL without a reason is not submittable -- enforced server-side in
    # addition to the frontend gate.
    _require_remarks_for_failures(
        {item.get("item_label"): item for item in items if item.get("item_label")}
    )

    # Persist role-based checklist completions as Quality Reviews (grillax
    # model) so the POS Opening/Closing validations and the desk flows all
    # see the same completion state. Items carry the goal they belong to
    # (falling back to matching the objective text against the role-matched
    # goals); each objective's review row mirrors the user's result, and a
    # resubmission updates the existing review instead of duplicating it.
    objective_goal = {}
    for goal in goals:
        for objective in _goal_objectives(goal):
            objective_goal[objective.objective] = goal

    items_by_goal = {}
    for item in items:
        label = item.get("item_label")
        if not label:
            continue
        goal = (
            item.get("goal")
            if item.get("goal") in goals
            else objective_goal.get(label)
        )
        if goal:
            items_by_goal.setdefault(goal, {})[label] = item

    for goal, item_states in items_by_goal.items():
        review = _existing_goal_review(goal, branch, period_date)
        if review:
            _update_goal_review(review, item_states)
        else:
            _create_goal_review(goal, branch, period_date, item_states)

    # Incomplete only while some objective still has no explicit result.
    # A submitted checklist -- any PASS/FAIL mix -- is Complete and closes
    # the gate; the role hierarchy likewise only requires submission.
    incomplete = any(
        not _goal_submitted(goal, branch, period_date, owner=frappe.session.user)
        for goal in goals
    )
    return {
        "status": "In Progress" if incomplete else "Complete",
        "name": None,
    }


@frappe.whitelist()

def merge_bills(primary_invoice, secondary_invoice):

    try:

        if primary_invoice == secondary_invoice:
            frappe.throw("Cannot merge an invoice with itself.")

        primary_doc = frappe.get_doc("POS Invoice", primary_invoice)
        secondary_doc = frappe.get_doc("POS Invoice", secondary_invoice)

        # Authorization: caller must have write permission on both invoices
        if not frappe.has_permission("POS Invoice", "write", doc=primary_doc):
            frappe.throw(
                "You do not have permission to merge this bill.",
                frappe.PermissionError,
            )

        if not frappe.has_permission("POS Invoice", "write", doc=secondary_doc):
            frappe.throw(
                "You do not have permission to merge the selected bill.",
                frappe.PermissionError,
            )

        check_counter_access(primary_doc)
        check_counter_access(secondary_doc)

          # Prevent cross-branch merging
        if primary_doc.branch != secondary_doc.branch:
            frappe.throw(
                "Cannot merge bills from different branches.",
                frappe.PermissionError,
            )

        # Validation
        if (primary_doc.docstatus != 0 or secondary_doc.docstatus != 0):
            frappe.throw("Both invoices must be in Draft state to merge.")

        if primary_doc.branch != secondary_doc.branch:
            frappe.throw("Cannot merge bills from different branches.")

        if primary_doc.custom_merged_pos_invoice:
            frappe.throw("This bill already includes a merged bill.")

        if secondary_doc.custom_merged_pos_invoice:
            frappe.throw("The selected bill already includes another bill.")

        if not secondary_doc.items:
            frappe.throw("The selected bill has no items to merge.")


        def update_merge_details(target_invoice,source_invoice,):

            doc = frappe.get_doc("POS Invoice",target_invoice,)

            # clear old rows
            doc.set("custom_merged_pos_invoice_details",[],)

            # only linked invoice items
            for item in source_invoice.items:

                doc.append(
                    "custom_merged_pos_invoice_details",
                    {
                        "item_code": item.item_code,
                        "item_name": item.item_name,
                        "qty": item.qty,
                        "rate": item.rate,
                        "amount": item.amount,
                    },
                )

            doc.custom_merged_total = source_invoice.rounded_total

            doc.flags.ignore_version = True

            doc.save(
                ignore_version=True,
            )


        # Update merge references directly
        frappe.db.set_value(
            "POS Invoice",
            primary_doc.name,
            "custom_merged_pos_invoice",
            secondary_doc.name,
            update_modified=False,
        )

        frappe.db.set_value(
            "POS Invoice",
            secondary_doc.name,
            "custom_merged_pos_invoice",
            primary_doc.name,
            update_modified=False,
        )


        # Build detail table
        update_merge_details(primary_doc.name,secondary_doc,)

        update_merge_details(secondary_doc.name,primary_doc,)


        frappe.db.commit()


        return {
            "status": "success",
            "message": "Bills merged successfully",
            "name": primary_doc.name,
        }


    except frappe.PermissionError:

        frappe.db.rollback()

        raise


    except Exception as e:

        frappe.db.rollback()

        frappe.log_error(
            title="Bill Merge Error",
            message=frappe.get_traceback(),
        )

        return {
            "status": "error",
            "message": str(e),
        }


@frappe.whitelist()
def ensure_payment_mode_accounts(modes, company):
    """Ensure every Mode of Payment in `modes` has a default account for `company`.

    Called from the frontend POS Profile form right before save, so a payment
    mode with no company-scoped default account (e.g. Cheque, Credit Card,
    Zomato, Swiggy, Direct -- anything the dev-seed's Cash/Card/UPI wiring
    never covers) doesn't crash ERPNext's standard POS Profile validation
    ("Please set default Cash or Bank account in Mode of Payments ...").
    """
    from ury.ury.dev_seed.profiles import _ensure_mode_of_payment

    # Mode of Payment / Account records are accounts-configuration data, so
    # require the same permission ERPNext's own Mode of Payment desk form
    # requires (Accounts Manager / URY Manager per this app's DocPerm
    # fixtures -- System Manager is NOT granted create on either doctype
    # here, live-verified) -- not just any authenticated session.
    if not frappe.has_permission("Mode of Payment", "create") or not frappe.has_permission("Account", "create"):
        frappe.throw(_("Not permitted"), frappe.PermissionError)

    if isinstance(modes, str):
        modes = frappe.parse_json(modes)
    if not modes or not company:
        return []

    ensured = []
    for mode in modes:
        if not mode:
            continue
        _ensure_mode_of_payment(mode, company)
        ensured.append(mode)
    return ensured


@frappe.whitelist(allow_guest=False)
def is_printer_watch_installed() -> dict:
    try:
        installed = "ury_printer_watch" in frappe.get_installed_apps()
    except Exception:
        installed = False
    return {"installed": bool(installed)}
