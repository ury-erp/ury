import frappe
from frappe.model.naming import getseries
from frappe.query_builder import DocType


def _set_invoice_order_number(doc, order_number):
    """Write the order number to the database and to `doc` in memory.

    Callers in the same request reuse this in-memory document: `sync_order`
    hands the just-saved invoice to `kot_execute` through `remember_doc`, and
    `create_kot_doc` copies `custom_ury_order_number` into URY KOT `order_no`.
    A database-only write left the first KOT of every new order without an
    order number. Plain `frappe.db.set_value` (not `doc.db_set`) so the
    invoice's `before_change`/`on_change` hooks do not run a second time.
    """
    frappe.db.set_value(
        "POS Invoice",
        doc.name,
        "custom_ury_order_number",
        order_number,
        update_modified=False,
    )
    doc.custom_ury_order_number = order_number


def _order_series(opening_entry, aggregator=False):
    """Return the Series key that counts one shift's orders."""
    key = f"URY-ORDER-NO-{opening_entry}"
    return f"{key}-AGR" if aggregator else key


def ensure_series(key, current=0):
    """Create the Series row `key` at `current` unless it already exists."""
    series = DocType("Series")
    if not frappe.qb.from_(series).where(series.name == key).select(series.name).run():
        frappe.qb.into(series).columns("name", "current").insert(key, current).run()


def set_order_number(doc, event):
    """Number a new invoice from its shift's locked counter. Returns keep their bill's number."""
    if doc.get("is_return"):
        return

    aggregator = doc.order_type == "Aggregators"
    opening_entry = frappe.db.get_value(
        "POS Opening Entry",
        {"pos_profile": doc.pos_profile, "status": "Open", "docstatus": 1},
        "name",
    )
    if not opening_entry:
        _set_invoice_order_number(doc, "AGR - 1" if aggregator else "1")
        return

    number = getseries(_order_series(opening_entry, aggregator), 1)
    _set_invoice_order_number(doc, "AGR - " + number if aggregator else number)


def create_order_series(doc, event=None):
    """Create both order counters when a POS Opening Entry is submitted.

    Done on submit rather than on the first order: two first orders that
    arrive together would otherwise both try to insert the rows.
    """
    for aggregator in (False, True):
        ensure_series(_order_series(doc.name, aggregator))
