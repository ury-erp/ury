# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Read-only preview of how a URY Sales Plan splits across production blocks.

Backs the Sales Plan page. Each block department lists its blocks, and each of
its PRE_PRODUCED items is split across them with the shares the block Production
Plans are created from. Writes nothing.
"""

import frappe

from ury.ury.api.ury_production_blocks import get_block_shares_for_items, get_department_blocks

SALES_PLAN_DOCTYPE = "URY Sales Plan"
PRE_PRODUCED = "PRE_PRODUCED"


@frappe.whitelist(methods=["GET"])
def get_sales_plan_block_preview(sales_plan: str):
	"""Per-block split of a Sales Plan.

	Returns::

		{
		    "departments": {"Kitchen": [{"production_block", "block_name", "due_time"}]},
		    "items": {"ITEM-A": [{"production_block", "qty"}]},
		}

	Only departments with blocks appear, and only their PRE_PRODUCED items are
	split. Items of other departments are omitted.
	"""
	frappe.has_permission(SALES_PLAN_DOCTYPE, "read", sales_plan, throw=True)
	doc = frappe.get_doc(SALES_PLAN_DOCTYPE, sales_plan)

	departments = {}
	items = {}
	for department, qty_by_item in _pre_produced_qty_by_department(doc).items():
		blocks = get_department_blocks(department)
		if not blocks:
			continue
		departments[department] = [_block_entry(block) for block in blocks]
		shares = get_block_shares_for_items(
			doc.get("branch"), department, list(qty_by_item), doc.get("plan_date"), doc.get("company")
		)
		for item_code, qty in qty_by_item.items():
			items.setdefault(item_code, []).extend(
				{"production_block": share["block"], "qty": qty * share["share"]}
				for share in shares.get(item_code, [])
			)
	return {"departments": departments, "items": items}


def _pre_produced_qty_by_department(doc):
	"""``{department: {item_code: qty}}`` for PRE_PRODUCED rows, summed per item."""
	grouped = {}
	for row in doc.get("items") or []:
		if row.production_policy != PRE_PRODUCED or not row.department:
			continue
		qty_by_item = grouped.setdefault(row.department, {})
		qty_by_item[row.item_code] = qty_by_item.get(row.item_code, 0.0) + float(row.qty or 0)
	return grouped


def _block_entry(block):
	return {
		"production_block": block["name"],
		"block_name": block["block_name"],
		"due_time": block["due_time"].strftime("%H:%M"),
	}
