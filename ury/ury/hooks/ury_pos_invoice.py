import frappe
from ury.ury.utils.branch_settings import (
    get_branch_order_type_menu,
    get_branch_room_menu,
    get_branch_series_prefix,
    get_branch_settings,
)
from datetime import datetime
from frappe.utils import now_datetime, get_time, now, flt, getdate, get_first_day, get_last_day, get_datetime
from ury.ury.doctype.ury_order.ury_order import (
    TABLE_OCCUPANCY_RELEASE_FIELDS,
    _get_table_group,
    _payable_total,
    guard_paid_cancel,
    release_tables_without_open_order,
)
from ury.ury.doctype.staff_discount_policy.staff_discount_policy import get_applicable_policy
from ury.ury.api.realtime import publish_to_branch


def before_insert(doc, method):
    pos_invoice_naming(doc, method)
    order_type_update(doc, method)
    restrict_existing_order(doc, method)


def validate(doc, method):
    validate_invoice(doc, method)
    validate_customer(doc, method)
    validate_price_list(doc, method)
    set_commission_attribution(doc, method)
    apply_staff_discount_policy(doc, method)
    validate_table_reservation_lock(doc, method)


def before_submit(doc, method):
    calculate_and_set_times(doc, method)
    validate_invoice_print(doc, method)
    ro_reload_submit(doc, method)
    set_commission_attribution(doc, method)
    apply_disposable_items(doc, method)


def before_cancel(doc, method):
    guard_paid_cancel(doc)


def on_trash(doc, method):
    table_status_delete(doc, method)


def _employee_for_user(user):
    if not user:
        return None
    # Prefer active employees, then oldest joiners, for deterministic selection.
    rows = frappe.db.sql(
        """
        SELECT name, status
        FROM `tabEmployee`
        WHERE user_id = %s
        ORDER BY CASE WHEN status = 'Active' THEN 0 ELSE 1 END,
                 date_of_joining ASC,
                 name ASC
        LIMIT 1
        """,
        (user,),
        as_dict=True,
    )
    return rows[0]["name"] if rows else None


def set_commission_attribution(doc, method=None):
    # Opener is sticky: never overwrite once set, so captain_transfer()
    # reassigning `waiter` does not move historical credit.
    if not doc.get("custom_waiter_employee"):
        doc.custom_waiter_employee = _employee_for_user(doc.waiter)
    doc.custom_closing_employee = _employee_for_user(doc.cashier) or doc.get("custom_closing_employee")
    for item in doc.get("items") or []:
        if not item.get("custom_entered_by_employee"):
            item.custom_entered_by_employee = _employee_for_user(item.owner or frappe.session.user)


def apply_disposable_items(doc, method=None):
    """Auto-append disposable/packaging items as zero-rated POS Invoice Item rows.

    Mirrors the original grillax `pos_disposables` before_submit hook, adapted to
    ury's field names and doctypes:
      - Item.disposable_items (Disposable Items, per source item, split by dine_in)
      - POS Profile.table_disposables / .parcel_disposables (base disposables)
      - POS Invoice Item.disposable_items (POS Disposable Item, per-line record)
      - POS Invoice Item.is_disposable (marks the generated zero-rate line)

    Runs once per submit; skips re-adding if disposable lines already exist
    (e.g. on a resubmit of a doc that already went through this).
    """
    if not doc.get("items"):
        return

    if any(item.get("is_disposable") for item in doc.items):
        return

    pos_profile = frappe.get_cached_doc("POS Profile", doc.pos_profile)
    is_dine_in = doc.order_type == "Dine In"

    disposables_dict = {}

    for item in doc.items:
        if item.get("is_disposable"):
            continue

        item_disposables = frappe.get_all(
            "Disposable Items",
            filters={"parent": item.item_code, "dine_in": 1 if is_dine_in else 0},
            fields=["item", "item_name", "qty"],
        )

        for disposable in item_disposables:
            qty = flt(disposable.qty) * flt(item.qty)
            key = disposable.item
            if key in disposables_dict:
                disposables_dict[key]["qty"] += qty
            else:
                disposables_dict[key] = {
                    "item": disposable.item,
                    "item_name": disposable.item_name,
                    "qty": qty,
                }

            # Record on the source cart item's own disposable_items child table.
            item.append(
                "disposable_items",
                {
                    "item": disposable.item,
                    "item_name": disposable.item_name,
                    "qty": qty,
                },
            )

    if is_dine_in:
        n_pax = flt(doc.no_of_pax) or 1
        for table_disposable in pos_profile.get("table_disposables") or []:
            key = table_disposable.item
            qty = flt(table_disposable.qty) * n_pax
            if key in disposables_dict:
                disposables_dict[key]["qty"] += qty
            else:
                disposables_dict[key] = {
                    "item": table_disposable.item,
                    "item_name": table_disposable.item_name,
                    "qty": qty,
                }
    else:
        for parcel_disposable in pos_profile.get("parcel_disposables") or []:
            key = parcel_disposable.item
            qty = flt(parcel_disposable.qty)
            if key in disposables_dict:
                disposables_dict[key]["qty"] += qty
            else:
                disposables_dict[key] = {
                    "item": parcel_disposable.item,
                    "item_name": parcel_disposable.item_name,
                    "qty": qty,
                }

    for disposable_item in disposables_dict.values():
        item_doc = frappe.get_cached_doc("Item", disposable_item["item"])
        doc.append(
            "items",
            {
                "item_code": item_doc.item_code,
                "item_name": item_doc.item_name,
                "description": item_doc.description,
                "is_disposable": 1,
                "qty": disposable_item["qty"],
                "rate": 0,
                "base_rate": 0,
                "amount": 0,
                "base_amount": 0,
                "conversion_factor": 1.0,
                "uom": item_doc.stock_uom,
                "income_account": pos_profile.get("income_account"),
                "expense_account": pos_profile.get("expense_account"),
                "cost_center": pos_profile.get("cost_center"),
                "warehouse": pos_profile.get("warehouse"),
            },
        )


def _period_window(period):
    """Return (start_date, end_date) for the given policy period, as of today."""
    on_date = getdate(frappe.utils.today())
    if period == "Daily":
        return on_date, on_date
    if period == "Weekly":
        # Week starts Monday.
        start = frappe.utils.add_days(on_date, -on_date.weekday())
        end = frappe.utils.add_days(start, 6)
        return start, end
    if period == "Monthly":
        return get_first_day(on_date), get_last_day(on_date)
    return None, None


def _period_to_date_discount(policy_name, doc_name, customer_group=None, employee=None, period=None):
    """Sum discount_amount already applied under `policy_name` on SUBMITTED
    (docstatus == 1) POS Invoices within the current period window, for the
    same customer group (Customer Group policies) or the same cashier
    employee (Role / Employee Group policies). Excludes the invoice
    currently being validated. Cancelled (docstatus == 2) and draft
    (docstatus == 0) invoices are naturally excluded by the docstatus filter.
    """
    if not period or period == "None":
        return 0

    start, end = _period_window(period)
    if not start:
        return 0

    conditions = ["pi.docstatus = 1", "pi.staff_discount_policy = %(policy)s", "pi.name != %(doc_name)s"]
    conditions.append("pi.posting_date BETWEEN %(start)s AND %(end)s")

    values = {
        "policy": policy_name,
        "doc_name": doc_name or "",
        "start": start,
        "end": end,
    }

    joins = ""
    if customer_group:
        joins = "INNER JOIN `tabCustomer` cust ON cust.name = pi.customer"
        conditions.append("cust.customer_group = %(customer_group)s")
        values["customer_group"] = customer_group
    elif employee:
        conditions.append("pi.custom_closing_employee = %(employee)s")
        values["employee"] = employee
    else:
        return 0

    query = f"""
        SELECT COALESCE(SUM(pi.discount_amount), 0) AS total
        FROM `tabPOS Invoice` pi
        {joins}
        WHERE {' AND '.join(conditions)}
    """
    result = frappe.db.sql(query, values, as_dict=True)
    return flt(result[0]["total"]) if result else 0


def apply_staff_discount_policy(doc, method=None):
    """Resolve and enforce the applicable Staff Discount Policy on validate.

    This is VALIDATION-ONLY: it never assigns doc.discount_amount. By the
    time this runs, ERPNext's own calculate_taxes_and_totals() has already
    computed grand_total/rounded_total/outstanding_amount off of whatever
    discount_amount the cashier/POS UI already put on the doc, so mutating
    discount_amount here (after the fact, in before_submit) would silently
    desync the displayed discount from what was actually charged/posted.
    Instead:

    - Resolves the best-matching enabled Staff Discount Policy for this
      invoice's customer/employee/branch/item context via
      get_applicable_policy().
    - Reads the EXISTING doc.discount_amount (set earlier, before totals
      were calculated) and enforces per_transaction_cap against it (throws
      if this single invoice's discount exceeds it).
    - Computes the period-to-date discount already applied under this SAME
      policy (see _period_to_date_discount) and enforces period_cap (throws
      if adding this invoice's existing discount would exceed it).
    - If within caps, records the resolved policy on
      doc.staff_discount_policy so future period-sum queries can filter
      cleanly by policy. Does NOT compute or assign a new discount_amount.
    """
    employee = doc.get("custom_closing_employee")
    branch = doc.get("branch")

    item_groups = set()
    for item in doc.get("items") or []:
        if item.item_code:
            item_group = frappe.get_cached_value("Item", item.item_code, "item_group")
            if item_group:
                item_groups.add(item_group)

    policy = None
    for item_group in item_groups or [None]:
        policy = get_applicable_policy(
            customer=doc.get("customer"),
            employee=employee,
            branch=branch,
            item_group=item_group,
        )
        if policy:
            break

    if not policy:
        return

    # Validate against whatever discount_amount is ALREADY on the doc
    # (set by the cashier/POS UI before totals were calculated) — never
    # compute or assign a new value here.
    discount_amount = flt(doc.get("discount_amount"))

    per_transaction_cap = flt(policy.get("per_transaction_cap"))
    if per_transaction_cap and discount_amount > per_transaction_cap:
        frappe.throw(
            (
                "Staff Discount Policy {0} caps the per-transaction discount at {1}. "
                "This invoice's discount ({2}) exceeds that limit."
            ).format(policy.get("policy_name") or policy.get("name"), per_transaction_cap, discount_amount)
        )

    period = policy.get("period")
    period_cap = flt(policy.get("period_cap"))
    if period and period != "None" and period_cap:
        customer_group = None
        matching_employee = None
        if policy.get("applies_to") == "Customer Group":
            customer_group = frappe.db.get_value("Customer", doc.get("customer"), "customer_group")
        else:
            matching_employee = employee

        period_to_date = _period_to_date_discount(
            policy.get("name"),
            doc.name,
            customer_group=customer_group,
            employee=matching_employee,
            period=period,
        )

        if period_to_date + discount_amount > period_cap:
            frappe.throw(
                (
                    "Staff Discount Policy {0} caps total {1} discounts at {2}. "
                    "{3} has already been applied this period; this invoice's discount "
                    "({4}) would exceed the cap."
                ).format(
                    policy.get("policy_name") or policy.get("name"),
                    period,
                    period_cap,
                    period_to_date,
                    discount_amount,
                )
            )

    doc.staff_discount_policy = policy.get("name")


def validate_invoice(doc, method):
    if doc.waiter == None or doc.waiter == "":
        doc.waiter = doc.modified_by
    if getattr(frappe.flags, "ury_bill_split", False):
        return
    if getattr(frappe.flags, "ury_qty_reduction", False):
        return
    remove_items = frappe.db.get_value("POS Profile", doc.pos_profile, "remove_items")
    
    if doc.invoice_printed == 1 and remove_items == 0:
        # Get the original items from db
        original_doc = frappe.get_doc("POS Invoice", doc.name)
        
        # Create dictionaries to store both quantities and names
        original_items = {
            item.item_code: {"qty": item.qty, "name": item.item_name} 
            for item in original_doc.items
        }
        current_items = {
            item.item_code: {"qty": item.qty, "name": item.item_name} 
            for item in doc.items
        }
          
        # Check for removed items
        removed_items = set(original_items.keys()) - set(current_items.keys())
        
        # Check for quantity reductions
        reduced_qty_items = []
        for item_code, item_data in original_items.items():
            if (item_code in current_items and 
                current_items[item_code]["qty"] < item_data["qty"]):
                reduced_qty_items.append(
                    f"{item_data['name']} (qty reduced from {item_data['qty']} "
                    f"to {current_items[item_code]['qty']})"
                )
        
        if removed_items or reduced_qty_items:
            error_msg = []
            if removed_items:
                removed_item_names = [
                    original_items[item_code]["name"] 
                    for item_code in removed_items
                ]
                error_msg.append(f"Removed items: {', '.join(removed_item_names)}")
            if reduced_qty_items:
                error_msg.append(f"Modified quantities: {', '.join(reduced_qty_items)}")
                
            frappe.throw(
                ("Cannot modify items after invoice is printed.\n{0}")
                .format("\n".join(error_msg))
            )


def validate_customer(doc, method):
    if not doc.customer and not doc.customer_name:
        frappe.throw(_("Customer is required."))


def calculate_and_set_times(doc, method=None):
    if not getattr(doc, "creation", None):
        doc.creation = now_datetime()

    doc.arrived_time = doc.creation

    current_time = get_datetime(now()) or now_datetime()
    creation_time = get_datetime(doc.creation) or current_time

    time_difference = current_time - creation_time

    total_seconds = max(0, int(time_difference.total_seconds()))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)

    formatted_spend_time = f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    doc.total_spend_time = formatted_spend_time


def validate_invoice_print(doc, method):
    if not doc.restaurant_table:
        return

    # cancel_order() submits a draft only to cancel it; printing is not required.
    # Flags are server-side only and cannot be set from a request payload.
    if doc.flags.get("ury_cancel_order"):
        return

    pos_profile = getattr(doc, "pos_profile", None)
    if pos_profile:
        enable_pwp = frappe.db.get_value(
            "POS Profile", pos_profile, "custom_enable_payment_without_printing"
        )
        if enable_pwp:
            return

    # Check if the invoice has been printed
    invoice_printed = frappe.db.get_value("POS Invoice", doc.name, "invoice_printed") or 0

    if invoice_printed == 0:
        frappe.throw(
            "Printing the invoice is mandatory before submitting. Please print the invoice."
        )


def table_status_delete(doc, method):
    if doc.restaurant_table:
        release_tables_without_open_order(_get_table_group(doc.restaurant_table), exclude_invoices=[doc.name])


def pos_invoice_naming(doc, method):
    if not getattr(doc, "pos_profile", None):
        return
    if not frappe.db.exists("POS Profile", doc.pos_profile):
        return

    # Former gate was "POS Profile has a restaurant"; now "POS Profile has a branch".
    branch = frappe.db.get_value("POS Profile", doc.pos_profile, "branch")
    if not branch:
        return

    if not doc.restaurant_table:
        # Aggregator orders use the aggregator prefix when set, else the invoice prefix.
        prefix = get_branch_series_prefix(branch, aggregator=doc.order_type == "Aggregators")
        if prefix:
            doc.naming_series = prefix


def order_type_update(doc, method):
    if doc.restaurant_table:
        if not doc.order_type:
            is_take_away = frappe.db.get_value(
                "URY Table", doc.restaurant_table, "is_take_away"
            )
            if is_take_away == 1:
                doc.order_type = "Take Away"
            else:
                doc.order_type = "Dine In"
    


# reload restaurant order page if submitted invoice is open there
def ro_reload_submit(doc, method):
    publish_to_branch(doc.branch, "reload_ro", {"name": doc.name})


def validate_price_list(doc, method):
    branch = doc.branch or (
        frappe.db.get_value("POS Profile", doc.pos_profile, "branch") if doc.pos_profile else None
    )
    settings = get_branch_settings(branch)
    # Former gate was `doc.restaurant`: only branches that had a URY Restaurant.
    # invoice_series_prefix was mandatory there, so it marks a configured branch.
    if not settings.get("custom_invoice_series_prefix"):
        return

    if doc.order_type == "Aggregators":
        price_list = frappe.db.get_value("Aggregator Settings",
            {"customer": doc.customer, "parent": branch, "parenttype": "Branch"},
            "price_list",
            )

        if not price_list:
            frappe.throw(f"Price list for customer {doc.customer} in branch {branch} not found in Aggregator Settings.")

        doc.selling_price_list = price_list

    else:
        menu_name = None
        if doc.restaurant_table:
            if settings.custom_room_wise_menu:
                room = frappe.db.get_value("URY Table", doc.restaurant_table, "restaurant_room")
                menu_name = get_branch_room_menu(branch, room)
        elif settings.custom_order_type_wise_menu:
            menu_name = get_branch_order_type_menu(branch, doc.order_type)

        doc.selling_price_list = frappe.db.get_value(
            "Price List", dict(restaurant_menu=menu_name or settings.custom_active_menu, enabled=1)
        )


def restrict_existing_order(doc, event):
    if not doc.restaurant_table:
        return

    if getattr(frappe.flags, "ury_bill_split", False):
        return

    if doc.get("custom_split_from"):
        source = frappe.db.get_value(
            "POS Invoice",
            doc.custom_split_from,
            ["docstatus", "restaurant_table"],
            as_dict=True,
        )
        if (
            source
            and source.docstatus == 0
            and (source.restaurant_table or "") == (doc.restaurant_table or "")
        ):
            return

    # Enforce table reservation buffer lock check for Dine In orders
    if (doc.order_type or "Dine In") == "Dine In" and doc.restaurant_table:
        from ury.ury.api.table_reservation import check_table_reservation, parse_to_datetime
        active_res = check_table_reservation(doc.restaurant_table)
        if active_res and active_res.get("is_lock_window_active") and active_res.get("status") == "Confirmed":
            res_time_raw = active_res.get("reserved_at")
            formatted_res_time = ""
            if res_time_raw:
                try:
                    res_dt = parse_to_datetime(res_time_raw)
                    formatted_res_time = res_dt.strftime("%I:%M %p").lstrip("0")
                except Exception:
                    formatted_res_time = str(res_time_raw)
            frappe.throw(
                frappe._("Table {0} is reserved for {1}. Please choose another table.").format(
                    doc.restaurant_table, formatted_res_time
                )
            )

    invoice_exist = frappe.db.exists(
        "POS Invoice",
        {
            "restaurant_table": doc.restaurant_table,
            "docstatus": 0,
            "invoice_printed": 0,
        },
    )
    if invoice_exist:
        frappe.throw(
            ("Table {0} has an existing invoice").format(doc.restaurant_table)
        )

def validate_table_reservation_lock(doc, method):
    if not doc.restaurant_table or (doc.order_type or "Dine In") != "Dine In":
        return

    # Check on new document or if table was changed
    if doc.is_new() or doc.has_value_changed("restaurant_table"):
        from ury.ury.api.table_reservation import check_table_reservation, parse_to_datetime
        active_res = check_table_reservation(doc.restaurant_table)
        if active_res and active_res.get("is_lock_window_active") and active_res.get("status") == "Confirmed":
            res_time_raw = active_res.get("reserved_at")
            formatted_res_time = ""
            if res_time_raw:
                try:
                    res_dt = parse_to_datetime(res_time_raw)
                    formatted_res_time = res_dt.strftime("%I:%M %p").lstrip("0")
                except Exception:
                    formatted_res_time = str(res_time_raw)
            frappe.throw(
                frappe._("Table {0} is reserved for {1}. Please choose another table.").format(
                    doc.restaurant_table, formatted_res_time
                )
            )

def _payment_split(invoice):
    return [(p.mode_of_payment, flt(p.amount)) for p in invoice.payments]


def _keeps_saved_payments(doc, target):
    """True when the other bill is already paid and this save did not change the payments.

    The POS splits the payment over both bills when it saves the draft. Submitting
    that draft from Desk must not replace the split.
    """
    previous = doc.get_doc_before_save()
    if not previous or _payment_split(previous) != _payment_split(doc):
        return False
    paid = sum(amount for _mode, amount in _payment_split(target))
    return flt(paid - _payable_total(target), target.precision("grand_total")) == 0


def _mirror_payments(doc, target):
    """Pay the other bill exactly, in the same proportions as this bill's payments."""
    rows = [p for p in doc.payments if flt(p.amount) > 0]
    paid = sum(flt(p.amount) for p in rows)
    due = _payable_total(target)
    remaining = due

    target.set("payments", [])
    for p in rows:
        # The last row takes what is left, so rounding cannot change the total.
        share = remaining if p is rows[-1] else flt(due * flt(p.amount) / paid, target.precision("grand_total"))
        remaining = flt(remaining - share, target.precision("grand_total"))
        target.append("payments", {
            "mode_of_payment": p.mode_of_payment,
            "amount": share,
            "base_amount": share,
            "account": getattr(p, "account", None)
        })

    target.paid_amount = due


def sync_merged_invoice(doc):
    if getattr(frappe.flags, "in_bill_merge_sync", False):
        return

    linked_invoice = doc.custom_merged_pos_invoice
    if not linked_invoice:
        return

    frappe.flags.in_bill_merge_sync = True

    try:
        if not frappe.db.exists("POS Invoice", linked_invoice):
            return

        target = frappe.get_doc("POS Invoice", linked_invoice)

        # sync invoice printed
        target.invoice_printed = doc.invoice_printed

        # sync payment
        if (
            target.docstatus == 0
            and doc.paid_amount > 0
            and not getattr(doc.flags, "ignore_payment_sync", False)
            and not _keeps_saved_payments(doc, target)
        ):
            _mirror_payments(doc, target)

        # sync submit/payment status
        if doc.docstatus == 1 and target.docstatus == 0:

            target.flags.ignore_validate_update_after_submit = True

            if target.docstatus == 0:
                target.save(ignore_permissions=True)
                target.submit()

        else:
            target.save(ignore_permissions=True)

        publish_to_branch(
            target.branch,
            "pos_invoice_updated",
            {
                "name": target.name,
                "docstatus": target.docstatus,
                "paid_amount": target.paid_amount,
                "invoice_printed": target.invoice_printed
            }
        )

    except Exception:
        frappe.log_error(
            frappe.get_traceback(),
            "Merged Invoice Sync Failed"
        )
        # Don't re-raise: this is an on_update/on_submit hook, and other
        # linked-record sync hooks in this module (e.g.
        # release_merged_tables) deliberately swallow failures so a
        # secondary sync problem can't block the primary POS Invoice's own
        # save/submit. Still make sure operators are notified, since the
        # success publish_realtime above never fires on this path.
        #
        # linked_invoice is assigned before this try block starts, so it is
        # always bound here. The publish_realtime call is still wrapped in
        # its own try/except so a failure in this visibility notification
        # itself (e.g. the realtime transport being unavailable) can never
        # raise out of this except handler and mask the original error.
        try:
            publish_to_branch(
                doc.branch,
                "pos_invoice_sync_failed",
                {
                    "name": doc.name,
                    "linked_invoice": linked_invoice,
                }
            )
        except Exception:
            frappe.log_error(
                frappe.get_traceback(),
                "Merged Invoice Sync Failure Notification Failed"
            )

    finally:
        frappe.flags.in_bill_merge_sync = False


def on_update(doc, method):
    sync_merged_invoice(doc)


def on_submit(doc, method):
    sync_merged_invoice(doc)
    release_merged_tables(doc)

def release_merged_tables(doc):

    released_tables = []
    invoices = [doc]

    if doc.custom_merged_pos_invoice:
        try:
            invoices.append(
                frappe.get_doc(
                    "POS Invoice",
                    doc.custom_merged_pos_invoice
                )
            )
        except Exception:
            pass

    for invoice in invoices:

        # only release dine in tables
        if invoice.order_type != "Dine In":
            continue

        if not invoice.restaurant_table:
            continue

        released_tables.append(invoice.restaurant_table)

    release_tables_without_open_order(
        released_tables,
        exclude_invoices=[inv.name for inv in invoices],
        fields=TABLE_OCCUPANCY_RELEASE_FIELDS,
    )
