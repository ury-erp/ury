# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Item Buffer Stock % helpers for Material Request generation.

``buffer_qty = base_demand * pct / 100`` per raw-material item (and per
department where demand is per department), in stock UOM. The buffer is
computed separately from base demand and is only applied by the Purchase and
Transfer Material Request generators; it never changes Production Plan
quantities, Work Orders or production readiness.
"""

import math

import frappe
from frappe.utils import flt

from ury.ury.api.ury_production_settings import buffer_all_purchases

BUFFER_FIELD = "custom_ury_buffer_stock_percent"


def compute_buffer_qty(base_demand, pct):
	"""``base_demand * pct / 100``; 0 when either is not positive."""
	base_demand = flt(base_demand)
	pct = flt(pct)
	if pct <= 0 or base_demand <= 0:
		return 0.0
	return flt(base_demand * pct / 100.0)


def get_item_buffer_percents(item_codes):
	"""``{item_code: pct}`` for items with a non-zero Buffer Stock %.

	One batched query; items with an unset or zero value are left out.
	"""
	item_codes = list({code for code in (item_codes or []) if code})
	if not item_codes:
		return {}
	rows = frappe.get_all(
		"Item",
		filters={"name": ["in", item_codes]},
		fields=["name", BUFFER_FIELD],
	)
	return {row["name"]: flt(row[BUFFER_FIELD]) for row in rows if flt(row.get(BUFFER_FIELD)) > 0}


def add_buffer_on_submit(doc, method=None):
	"""Add Buffer Stock % to a hand-made Purchase Material Request or Purchase Order.

	Rows the buffer already covers are left alone: a production plan, a purchase
	schedule, the request behind an order, or a buffer carried over by amending.
	"""
	if doc.get("_action") != "submit" or not buffer_all_purchases():
		return
	if doc.doctype == "Material Request" and doc.material_request_type != "Purchase":
		return
	if doc.get("custom_ury_purchase_schedule"):
		return
	covered = ("production_plan", "material_request", "material_request_item", "custom_ury_buffer_qty")
	rows = [row for row in doc.items if not any(row.get(field) for field in covered)]
	percents = get_item_buffer_percents([row.item_code for row in rows])
	for row in rows:
		factor = flt(row.conversion_factor) or 1.0
		buffer_qty = compute_buffer_qty(flt(row.qty) * factor, percents.get(row.item_code))
		if not buffer_qty:
			continue
		qty = flt(row.qty) + buffer_qty / factor
		if row.uom == frappe.get_cached_value("Item", row.item_code, "purchase_uom") or frappe.get_cached_value(
			"UOM", row.uom, "must_be_whole_number"
		):
			qty = math.ceil(flt(qty, 6))
		qty = flt(qty, row.precision("qty"))
		row.custom_ury_buffer_qty = flt((qty - flt(row.qty)) * factor, 9)
		row.qty = qty
		row.stock_qty = flt(qty * factor, 9)
		row.amount = flt(qty * flt(row.rate), row.precision("amount"))


def buffered_department_shortage(row, pct):
	"""``(shortage, buffer_qty)`` for one readiness row.

	With a buffer: ``max(0, required_qty + buffer - department_available)``.
	Without one: readiness' own ``department_shortage`` and 0. Shared by the
	Purchase and Transfer generators so they cannot drift.
	"""
	buffer_qty = compute_buffer_qty(row.get("required_qty"), pct)
	if buffer_qty <= 0:
		return flt(row["department_shortage"]), 0.0
	shortage = max(0.0, flt(row["required_qty"]) + buffer_qty - flt(row.get("department_available")))
	return shortage, buffer_qty


def buffered_store_shortage(rows_for_item, pct):
	"""Store shortfall for one item over its department rows, including buffer.

	``max(0, sum(buffered department shortage) - store_available)``; readiness'
	own ``store_shortage`` when no row carries a buffer.
	"""
	results = [buffered_department_shortage(row, pct) for row in rows_for_item]
	if not any(buffer_qty > 0 for _shortage, buffer_qty in results):
		return flt(rows_for_item[0]["store_shortage"])
	return max(
		0.0,
		sum(shortage for shortage, _buffer in results) - flt(rows_for_item[0].get("store_available")),
	)


def with_buffered_rows(rows, buffer_pcts):
	"""Copies of readiness ``rows`` whose ``department_shortage`` and
	``store_shortage`` include the buffer (rows are unchanged when no pct)."""
	by_item = {}
	for row in rows:
		by_item.setdefault(row["item_code"], []).append(row)
	out = []
	for item_code, item_rows in by_item.items():
		pct = (buffer_pcts or {}).get(item_code, 0.0)
		store_shortage = buffered_store_shortage(item_rows, pct)
		for row in item_rows:
			shortage, buffer_qty = buffered_department_shortage(row, pct)
			out.append(dict(row, department_shortage=shortage, store_shortage=store_shortage, buffer_qty=buffer_qty))
	return out
