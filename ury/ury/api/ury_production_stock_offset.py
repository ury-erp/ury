"""Usable prepared stock, measured once when a department Production Plan is created.

User decision 2026-11-11 (track sa-batch-production-release-1): Pre-Produced
production = approved demand minus usable prepared stock, measured when the
Production Plan is created, rounded up to Minimum Production Qty.

The target compiler runs again for Material Requests, the store transfer and
Prepare Production. Re-reading live stock there would make Work Orders differ
from the Production Plan rows, so the measured quantities are frozen as JSON in
`Production Plan.custom_ury_stock_offset` and every later compile reads them.

Usable stock = actual stock in the department warehouse, unexpired batches only
for batch items, minus active URY reservations. Projected quantity is never
used (open Work Orders would count as stock).
"""

import json

import frappe
from frappe.utils import flt

FIELD = "custom_ury_stock_offset"


def measure_usable_stock(item_code, warehouse, company):
	from ury.ury.api.ury_batch_service import is_batch_tracked
	from ury.ury.api.ury_inventory_projection import _batch_allocatable_qty, active_ury_reservation_qty

	if is_batch_tracked(item_code):
		usable = _batch_allocatable_qty(item_code, warehouse, company)
	else:
		actual = frappe.db.get_value("Bin", {"item_code": item_code, "warehouse": warehouse}, "actual_qty")
		usable = flt(actual) - flt(active_ury_reservation_qty(item_code, warehouse, company))
	return max(0.0, flt(usable))


def measure_offsets(departments, company):
	"""Usable stock for every in-house Pre-Produced target in compiled `departments`."""
	offsets = {}
	for bucket in (departments or {}).values():
		for target in bucket.get("targets") or []:
			if target.get("skip_work_order") or (target.get("sourcing_mode") or "IN_HOUSE") != "IN_HOUSE":
				continue
			key = (target["item_code"], target["warehouse"])
			if key not in offsets:
				offsets[key] = measure_usable_stock(target["item_code"], target["warehouse"], company)
	return offsets


def encode(offsets, warehouse=None):
	return json.dumps(
		[
			{"item_code": item, "warehouse": wh, "qty": qty}
			for (item, wh), qty in sorted(offsets.items())
			if warehouse is None or wh == warehouse
		],
		sort_keys=True,
	)


def decode(value):
	try:
		rows = json.loads(value or "[]")
	except (TypeError, ValueError):
		return {}
	return {(row["item_code"], row["warehouse"]): flt(row["qty"]) for row in rows if row.get("item_code")}


def frozen_offsets(sales_plan, snapshot_hash=None):
	"""Merged offsets of the live Production Plans of `sales_plan` (current snapshot only)."""
	filters = {"custom_ury_sales_plan": sales_plan, "docstatus": ["<", 2]}
	if snapshot_hash:
		filters["custom_ury_snapshot_hash"] = snapshot_hash
	offsets = {}
	if not frappe.db.has_column("Production Plan", FIELD):
		return offsets
	for value in frappe.get_all("Production Plan", filters=filters, pluck=FIELD):
		offsets.update(decode(value))
	return offsets
