import frappe
from erpnext.accounts.doctype.pos_invoice.pos_invoice import get_bin_qty, get_bundle_availability
from frappe.query_builder.functions import IfNull, Sum
from frappe.utils import flt
from ury.ury_pos.api import get_branch_pos_profile

def get_pos_bundle_reserved_qty(item_code, warehouse):
    """Stock of the item sold inside bundles on bills that are not consolidated yet.

    Read from the bundle, as the consolidated invoice does: POS bills have Update Stock
    off, so they carry no packed items and ERPNext's get_pos_reserved_qty misses them.
    """
    invoice = frappe.qb.DocType("POS Invoice")
    invoice_item = frappe.qb.DocType("POS Invoice Item")
    bundle = frappe.qb.DocType("Product Bundle")
    bundle_item = frappe.qb.DocType("Product Bundle Item")

    rows = (
        frappe.qb.from_(invoice)
        .inner_join(invoice_item)
        .on(invoice_item.parent == invoice.name)
        .inner_join(bundle)
        .on((bundle.new_item_code == invoice_item.item_code) & (bundle.disabled == 0))
        .inner_join(bundle_item)
        .on(bundle_item.parent == bundle.name)
        .select(Sum(bundle_item.qty * invoice_item.stock_qty))
        .where(
            (IfNull(invoice.consolidated_invoice, "") == "")
            & (invoice_item.docstatus == 1)
            & (bundle_item.item_code == item_code)
            & (invoice_item.warehouse == warehouse)
        )
    ).run()
    return flt(rows[0][0])

def get_pos_reserved_qty(item_code, warehouse):
    """Stock of the item sold directly on bills that are not consolidated yet."""
    invoice = frappe.qb.DocType("POS Invoice")
    invoice_item = frappe.qb.DocType("POS Invoice Item")

    rows = (
        frappe.qb.from_(invoice)
        .inner_join(invoice_item)
        .on(invoice_item.parent == invoice.name)
        .select(Sum(invoice_item.stock_qty))
        .where(
            (IfNull(invoice.consolidated_invoice, "") == "")
            & (invoice_item.docstatus == 1)
            & (invoice_item.item_code == item_code)
            & (invoice_item.warehouse == warehouse)
        )
    ).run()
    return flt(rows[0][0])

@frappe.whitelist()
def get_available_stock(item_code, warehouse, branch=None, parent_item=None):
    if not warehouse and branch:
        warehouse = frappe.get_value("POS Profile", {"name": get_branch_pos_profile(branch)}, "warehouse")
        
    if not warehouse:
        return {"available_qty": 0}

    pos_bundle_reserved_qty = get_pos_bundle_reserved_qty(item_code, warehouse)
    pos_reserved_qty = get_pos_reserved_qty(item_code, warehouse)

    current_stock_qty = get_bin_qty(item_code, warehouse) or 0

    total_reserved_qty = pos_bundle_reserved_qty + pos_reserved_qty
    available_qty = current_stock_qty - total_reserved_qty

    parent_item_qty = 0
    if parent_item:
        parent_item_qty = get_bundle_availability(parent_item, warehouse)

    return {
        "available_qty": available_qty,
        "pos_bundle_reserved_qty": pos_bundle_reserved_qty,
        "pos_reserved_qty": pos_reserved_qty,
        "current_stock_qty": current_stock_qty,
        "parent_item_qty": parent_item_qty,
        "total_reserved_qty": total_reserved_qty
    }
