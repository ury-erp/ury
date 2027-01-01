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


def _order_series(shift, aggregator=False):
    """Return the Series key that counts the orders numbered under `shift`."""
    key = f"URY-ORDER-NO-{shift}"
    return f"{key}-AGR" if aggregator else key


def _series_shift(shift):
    """Return the shift whose counter this one uses: a shared one, else its own."""
    return shift.custom_order_series_shift or shift.name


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
    shift = frappe.db.get_value(
        "POS Opening Entry",
        {"pos_profile": doc.pos_profile, "status": "Open", "docstatus": 1},
        ["name", "custom_order_series_shift"],
        as_dict=True,
    )
    if not shift:
        _set_invoice_order_number(doc, "AGR - 1" if aggregator else "1")
        return

    number = getseries(_order_series(_series_shift(shift), aggregator), 1)
    _set_invoice_order_number(doc, "AGR - " + number if aggregator else number)


def create_order_series(doc, event=None):
    """Give a submitted POS Opening Entry the order counter of its branch.

    While another POS Profile of the branch is open, the new shift joins its
    counter, so their orders are numbered together; otherwise it starts its own.

    Done on submit rather than on the first order: two first orders that
    arrive together would otherwise both try to insert the rows.
    """
    other = frappe.db.get_value(
        "POS Opening Entry",
        {"branch": doc.branch, "status": "Open", "docstatus": 1, "name": ["!=", doc.name]},
        ["name", "custom_order_series_shift"],
        as_dict=True,
        order_by="creation asc",
    )
    shift = _series_shift(other) if other else doc.name
    doc.db_set("custom_order_series_shift", shift, update_modified=False)
    for aggregator in (False, True):
        ensure_series(_order_series(shift, aggregator))
