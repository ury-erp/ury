import frappe
from ury.ury.utils.branch_settings import get_branch_series_prefix
from frappe.utils import flt


def _employee_for_user(user):
    if not user:
        return None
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


def set_sales_invoice_commission_attribution(doc, method=None):
    # Opener is sticky: never overwrite once set
    if not doc.get("custom_waiter_employee"):
        doc.custom_waiter_employee = _employee_for_user(doc.waiter)
    doc.custom_closing_employee = _employee_for_user(doc.cashier) or doc.get("custom_closing_employee")


from ury.ury.class_overrides.pos_invoice import set_packed_item_warehouses


def validate(doc, method):
    if doc.is_pos:
        doc.update_stock = 1
    # Runs after ERPNext's own validate has built the packing list.
    set_packed_item_warehouses(doc)


def before_insert(doc, method):
    sales_invoice_naming(doc, method)
    set_sales_invoice_commission_attribution(doc, method)

def on_update(doc,method):
    aggregator_unpaid(doc,method)

def sales_invoice_naming(doc, method):
    if not doc.is_pos:
        return
    
    if not doc.pos_profile:
        return
    
    pos_profile = frappe.db.get_value(
        "POS Profile", 
        doc.pos_profile, 
        ["restaurant_prefix", "branch"], 
        as_dict=True
    )

    if not pos_profile:
        frappe.throw(f"POS Profile '{doc.pos_profile}' does not exist. Please select a valid POS Profile.")

    branch = doc.get("branch") or pos_profile.get("branch")

    if pos_profile.get("restaurant_prefix") == 1 and branch:
        # Aggregator orders use the aggregator prefix when set, else the invoice prefix.
        prefix = get_branch_series_prefix(branch, aggregator=doc.order_type == "Aggregators")
        # The former code raised TypeError when no invoice prefix was set; leave
        # the naming series untouched instead.
        if prefix:
            doc.naming_series = "SINV-" + prefix


def aggregator_unpaid(doc,method):
    if doc.order_type == "Aggregators" and frappe.db.get_value("Branch", doc.branch , "custom_make_unpaid") == 1 :
        doc.is_pos = 0
        
        
def log_cash_discount_skipped(doc, diff, reason):
    """Record why no cash discount Journal Entry was posted for a real difference, so a
    missing set-up shows up in the Error Log instead of the amount silently staying open."""
    frappe.log_error(
        title="Cash Discount Journal Entry skipped",
        message=f"{doc.name}: difference {diff} was not booked because {reason}.",
        reference_doctype=doc.doctype,
        reference_name=doc.name,
    )


def round_off_journal_entry(doc, method=None):
    """Auto-create a Journal Entry for the rounding/cash-discount difference
    left outstanding on a POS Sales Invoice, posted against the POS Profile's
    configured cash discount account. Best-effort: never blocks submission."""
    try:
        if not doc.is_pos or not flt(doc.paid_amount):
            return

        # outstanding_amount already allows for change given back and write-off.
        # rounded_total - paid_amount does not: paid_amount includes the change,
        # so a cash sale with change due would look overpaid and be reopened.
        diff = flt(doc.outstanding_amount)
        if abs(diff) < 0.005:
            return

        # Safety ceiling, not a business rule: a genuine rounding/cash-discount
        # difference should be a small fraction of the invoice. If it's larger
        # than this, something is misconfigured (e.g. an unpaid consolidated
        # invoice) — skip rather than write off the invoice.
        invoice_total = flt(doc.rounded_total) or flt(doc.grand_total)
        if abs(diff) > invoice_total * 0.1:
            log_cash_discount_skipped(doc, diff, "the difference is more than 10% of the invoice total")
            return

        cash_discount_account = frappe.db.get_value(
            "POS Profile", doc.pos_profile, "cash_discount_account"
        )
        if not cash_discount_account:
            log_cash_discount_skipped(
                doc, diff, f"POS Profile {doc.pos_profile} has no Cash Discount Account"
            )
            return

        debtors_account = doc.debit_to
        if not debtors_account:
            return

        if diff > 0:
            accounts = [
                {
                    "account": debtors_account,
                    "party_type": "Customer",
                    "party": doc.customer,
                    "credit_in_account_currency": diff,
                    "cost_center": doc.cost_center,
                    "reference_type": "Sales Invoice",
                    "reference_name": doc.name,
                },
                {
                    "account": cash_discount_account,
                    "debit_in_account_currency": diff,
                    "cost_center": doc.cost_center,
                },
            ]
        else:
            diff = abs(diff)
            accounts = [
                {
                    "account": debtors_account,
                    "party_type": "Customer",
                    "party": doc.customer,
                    "debit_in_account_currency": diff,
                    "cost_center": doc.cost_center,
                    "reference_type": "Sales Invoice",
                    "reference_name": doc.name,
                },
                {
                    "account": cash_discount_account,
                    "credit_in_account_currency": diff,
                    "cost_center": doc.cost_center,
                },
            ]

        frappe.db.savepoint("round_off_je")
        try:
            journal_entry = frappe.get_doc(
                {
                    "doctype": "Journal Entry",
                    "voucher_type": "Journal Entry",
                    "company": doc.company,
                    "posting_date": doc.posting_date,
                    "user_remark": f"Cash discount/round-off adjustment for Sales Invoice {doc.name}",
                    "accounts": accounts,
                }
            )
            journal_entry.insert(ignore_permissions=True)
            journal_entry.submit()

            doc.db_set("cash_discount_journal_entry", journal_entry.name)
        except Exception:
            frappe.db.rollback(save_point="round_off_je")
            raise
    except Exception:
        frappe.log_error(
            frappe.get_traceback(),
            "Cash Discount Journal Entry Creation Failed",
        )


def journal_entry_cancel(doc, method=None):
    """Cancel the linked cash-discount Journal Entry (if any) when the
    Sales Invoice is cancelled. Best-effort: never blocks cancellation."""
    try:
        je_name = doc.get("cash_discount_journal_entry")
        if not je_name:
            return

        frappe.db.savepoint("round_off_je_cancel")
        try:
            journal_entry = frappe.get_doc("Journal Entry", je_name)
            if journal_entry.docstatus == 1:
                journal_entry.cancel()

            doc.db_set("cash_discount_journal_entry", None)
        except Exception:
            frappe.db.rollback(save_point="round_off_je_cancel")
            raise
    except Exception:
        frappe.log_error(
            frappe.get_traceback(),
            "Cash Discount Journal Entry Cancellation Failed",
        )


def fulfil_reservations_on_consolidation(doc, method=None):
    """Close out URY stock reservations at the consolidated Sales Invoice submit.

    This is the sale-side reservation close-out, and it is deliberately
    attached to the NATIVE closing-time deduction event rather than to the
    URY fulfilment posting service, because that is the moment `Bin`
    actually drops:

        POS Closing Entry.on_submit
          -> consolidate_pos_invoices()
            -> POS Invoice Merge Log.on_submit
              -> consolidated Sales Invoice (is_consolidated=1,
                 update_stock=1) .submit()
                -> update_stock_ledger() writes the SLEs      <== here

    A POS Invoice submit writes no stock ledger entry at all (`POS Invoice`
    has no `update_stock` field); the whole session's sale-side deduction
    happens once, at closing, on this document. Before this handler existed,
    nothing ever transitioned a sold order's `URY Stock Reservation` rows out
    of `Reserved`: `fulfil_reservation` was only reachable from the
    fulfilment posting service (which only runs when POS Stock Authority V2
    is enabled) and `release_order_reservations` only from cancellation. So
    every successful sale left its reservations Reserved forever while `Bin`
    was separately reduced here, and since
    `get_available_capacity() = Bin.projected_qty - active reservations`,
    availability was double-debited and drifted monotonically toward zero.

    Because it hangs off the consolidated Sales Invoice, this runs for every
    sale in every configuration, with or without the feature flag.

    Not a credit note: a consolidated credit note (`is_return=1`) returns
    finished goods to the warehouse -- `pos_invoice_merge_log.py` sets
    `update_stock=1` on it, exactly as it does on a normal consolidated sale,
    so native ERPNext genuinely credits the FG back into the warehouse via
    that Stock Entry. This handler deliberately does nothing else for
    returns:

      - **Production-side Stock Entries are never reversed.** Whatever raw
        materials a made-to-order or pre-produced item's Manufacture Stock
        Entry consumed to create that finished good are genuinely gone --
        a returned cooked dish does not un-cook itself. This is a
        deliberate policy decision (see G-05 /
        tracks/sa-pos-stock-phase2/ARCHITECTURE_POS_STOCK_AUTHORITY.md and
        PLAN.md's T7 section), not an oversight: only the native sale-side
        ledger (finished good back into the warehouse) is affected by a
        return, ever. If a future policy wants waste/scrap routing or a
        production reversal on return, it needs its own explicit doctype
        and flow -- it must not be bolted onto this handler implicitly.
      - **Reservation groups are not touched.** By the time a sale reaches
        this consolidated, `update_stock=1` invoice, its `URY Stock
        Reservation` group has already been moved out of `Reserved` (either
        by the fulfilment posting service at production time, or by this
        same handler's non-return branch at an earlier closing). A group in
        a terminal state (`Fulfilled`) is not in `ACTIVE_STATUSES` and is
        therefore already excluded from `get_available_capacity()` -- a
        later return of that same sale has nothing left to release or
        re-fulfil on the reservation side. There is intentionally no
        return-triggered reservation transition here.

    Never raises: a submitted, ledger-posting Sales Invoice must not be
    rolled back because a reservation row is in an unexpected state. Failures
    are logged; `expire_stale_reservations` (registered in `scheduler_events`)
    is the backstop that keeps a missed close-out from leaking capacity
    forever.
    """
    if not doc.get("is_consolidated"):
        return
    if doc.get("is_return"):
        return

    try:
        _fulfil_reservations_for_consolidated_invoice(doc)
    except Exception:
        frappe.log_error(
            frappe.get_traceback(),
            "URY reservation close-out failed for {0}".format(doc.name),
        )


def _fulfil_reservations_for_consolidated_invoice(doc):
    from ury.ury.api.ury_reservation_service import (
        RESERVED,
        fulfil_reservation_if_pending,
    )

    # `merge_pos_invoice_into` carries the source POS Invoice onto every
    # consolidated row as `pos_invoice` (with `pos_invoice_item` for the
    # child row). Reservations are keyed on `order_ref` == the POS Invoice
    # name (see `ury_order._ensure_invoice_reservation_ref`), so the POS
    # Invoice is exactly the join key. Deduplicate: one consolidated invoice
    # merges many POS Invoices, each with many rows, but reservations are
    # resolved per order, not per row.
    order_refs = list(
        dict.fromkeys(
            row.get("pos_invoice") for row in (doc.get("items") or []) if row.get("pos_invoice")
        )
    )
    if not order_refs:
        return

    rows = frappe.get_all(
        "URY Stock Reservation",
        filters={"order_ref": ["in", order_refs], "status": RESERVED},
        fields=["reservation_group"],
    )
    groups = list(
        dict.fromkeys(row.reservation_group for row in rows if row.reservation_group)
    )

    for group in groups:
        # Idempotent and non-raising per group: under POS Stock Authority V2
        # the fulfilment posting service already fulfilled MADE_TO_ORDER
        # groups at production time, so finding a group already Fulfilled
        # (or mid-transition) is expected, not an error.
        try:
            fulfil_reservation_if_pending(group)
        except Exception:
            frappe.log_error(
                frappe.get_traceback(),
                "URY reservation close-out failed for group {0}".format(group),
            )
