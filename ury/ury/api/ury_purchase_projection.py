# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Projection engine for interval purchasing (calculation only, no documents).

Per item, in stock UOM::

    coverage_days = interval_days + lead_time_days
    forecast_qty  = avg_daily_consumption * coverage_days
    buffer_qty    = compute_buffer_qty(forecast_qty, Item buffer %)
    target_qty    = forecast_qty + buffer_qty
    net_qty       = max(0, target_qty - projected_available)
    qty           = max(net_qty, min_order_qty) if net_qty > 0
    qty           = ceil(qty / order_multiple) * order_multiple
    suggested_qty = qty in the purchase (packet) UOM

``Item.min_order_qty`` is in the item's STOCK UOM (ERPNext Item field
description: "Minimum quantity should be as per Stock UOM"), so it is applied
to ``net_qty`` before the packet conversion. The schedule row's order
multiple (``purchase_qty``) is likewise treated as a stock UOM quantity.

``projected_available`` is ``sum(Bin.projected_qty over scope)`` minus active
URY stock reservations, minus the open qty of in-scope Material Transfer requests
(ERPNext books it as indented qty on the target Bin, but it is not new supply), minus
expired batch stock in scope.
"""

from math import ceil

import frappe
from frappe.query_builder.functions import Sum
from frappe.utils import add_days, cint, flt, getdate, nowdate

from ury.ury.api.ury_buffer_stock import compute_buffer_qty, get_item_buffer_percents
from ury.ury.api.ury_inventory_projection import active_ury_reservation_qty_by_item
from ury.ury.api.ury_production_plan_material_request import _purchase_uom_config, _to_purchase_qty

PRECISION = 6
# Stock Reconciliation is a count correction; Purchase Receipt / Purchase Invoice
# post negative SLE only for returns, and stock returned to a supplier is not consumption.
EXCLUDED_VOUCHER_TYPES = ("Stock Reconciliation", "Purchase Receipt", "Purchase Invoice")

REASON_NO_CONSUMPTION = "No consumption in the lookback period"
REASON_STOCK_COVERS = "Projected stock covers the target"


# --- consumption --------------------------------------------------------------


def _scope_voucher_qty(item_codes, scope_warehouses, start_date, end_date, outgoing):
	"""``{(voucher_type, voucher_no, item_code): qty}`` summed over the scope.

	Outgoing rows (``actual_qty < 0``) are returned as positive numbers.
	Cancelled entries and Stock Reconciliation are excluded.
	"""
	sle = frappe.qb.DocType("Stock Ledger Entry")
	query = (
		frappe.qb.from_(sle)
		.select(sle.voucher_type, sle.voucher_no, sle.item_code, Sum(sle.actual_qty).as_("qty"))
		.where(sle.is_cancelled == 0)
		.where(sle.warehouse.isin(scope_warehouses))
		.where(sle.item_code.isin(item_codes))
		.where(sle.posting_date > start_date)
		.where(sle.posting_date <= end_date)
		.where(sle.voucher_type.notin(list(EXCLUDED_VOUCHER_TYPES)))
		.where(sle.actual_qty < 0 if outgoing else sle.actual_qty > 0)
		.groupby(sle.voucher_type, sle.voucher_no, sle.item_code)
	)
	return {
		(row["voucher_type"], row["voucher_no"], row["item_code"]): abs(flt(row["qty"]))
		for row in query.run(as_dict=True)
	}


def _net_consumption(outgoing, incoming):
	"""``{item_code: qty}``: per voucher+item ``max(0, out - in)``, summed per item.

	A transfer inside the scope has equal out and in so nets to 0; a transfer
	out of scope, a manufacture raw-material issue or a sale has no in-scope
	incoming qty and counts in full.
	"""
	totals = {}
	for key, out_qty in outgoing.items():
		net = max(0.0, flt(out_qty) - flt(incoming.get(key, 0)))
		if net > 0:
			totals[key[2]] = totals.get(key[2], 0.0) + net
	return totals


def get_avg_daily_consumption(item_codes, scope_warehouses, lookback_days, as_of_date):
	"""``{item_code: avg daily consumption}`` in stock UOM.

	Window is ``as_of_date - lookback_days < posting_date <= as_of_date``.
	Counts stock leaving the scope warehouses (see `_net_consumption`);
	Stock Reconciliation, Purchase Receipt / Purchase Invoice (supplier
	returns are not consumption) and cancelled entries are excluded. Two grouped
	queries regardless of item count. Items without consumption map to 0.
	"""
	item_codes = list({code for code in (item_codes or []) if code})
	scope_warehouses = list({wh for wh in (scope_warehouses or []) if wh})
	lookback_days = cint(lookback_days)
	result = {code: 0.0 for code in item_codes}
	if not item_codes or not scope_warehouses or lookback_days <= 0:
		return result

	end_date = getdate(as_of_date)
	start_date = add_days(end_date, -lookback_days)
	outgoing = _scope_voucher_qty(item_codes, scope_warehouses, start_date, end_date, outgoing=True)
	if not outgoing:
		return result
	incoming = _scope_voucher_qty(item_codes, scope_warehouses, start_date, end_date, outgoing=False)
	for item_code, total in _net_consumption(outgoing, incoming).items():
		result[item_code] = flt(total / lookback_days, PRECISION)
	return result


# --- projected stock ----------------------------------------------------------


def _in_scope_transfer_qty_by_item(item_codes, scope_warehouses):
	"""``{item_code: qty}``: open stock qty of submitted Material Transfer requests whose
	source and target are both in scope.

	ERPNext adds the pending qty (``stock_qty - ordered_qty``) to the target Bin as
	indented qty. Stock that only moves inside the scope is not new supply, so this
	qty is removed from the scope total. Stopped requests are skipped, as ERPNext does.
	"""
	MR = frappe.qb.DocType("Material Request")
	MRItem = frappe.qb.DocType("Material Request Item")
	rows = (
		frappe.qb.from_(MRItem)
		.inner_join(MR)
		.on(MR.name == MRItem.parent)
		.select(MRItem.item_code, MRItem.stock_qty, MRItem.ordered_qty)
		.where(MR.docstatus == 1)
		.where(MR.status != "Stopped")
		.where(MR.material_request_type == "Material Transfer")
		.where(MRItem.item_code.isin(item_codes))
		.where(MRItem.warehouse.isin(scope_warehouses))
		.where(MRItem.from_warehouse.isin(scope_warehouses))
	).run(as_dict=True)
	totals = {}
	for row in rows:
		pending = max(0.0, flt(row["stock_qty"]) - flt(row["ordered_qty"]))
		totals[row["item_code"]] = totals.get(row["item_code"], 0.0) + pending
	return totals


def _expired_batch_qty_by_item(item_codes, scope_warehouses, as_of_date):
	"""``{item_code: qty}`` of batch stock in scope whose batch expiry is before `as_of_date`.

	System computation: it reads the stock tables directly so it does not depend on
	the caller's Batch or Stock Ledger permissions (a Purchase Manager runs cycles).
	Batch quantities come from Serial and Batch Entry (bundled entries, signed by the
	bundle's type of transaction) and from Stock Ledger Entry rows with no bundle.
	Batches are netted per batch across the scope. Batches with no expiry date are
	never expired.
	"""
	Batch = frappe.qb.DocType("Batch")
	expired = (
		frappe.qb.from_(Batch)
		.select(Batch.name, Batch.item)
		.where(Batch.item.isin(item_codes))
		.where(Batch.expiry_date.isnotnull())
		.where(Batch.expiry_date < as_of_date)
	).run(as_dict=True)
	if not expired:
		return {}
	batch_item = {row["name"]: row["item"] for row in expired}
	batch_names = list(batch_item)

	Entry = frappe.qb.DocType("Serial and Batch Entry")
	Bundle = frappe.qb.DocType("Serial and Batch Bundle")
	bundled = (
		frappe.qb.from_(Entry)
		.inner_join(Bundle)
		.on(Bundle.name == Entry.parent)
		.select(Entry.batch_no, Entry.qty, Bundle.type_of_transaction)
		.where(Bundle.docstatus == 1)
		.where(Bundle.is_cancelled == 0)
		.where(Entry.is_cancelled == 0)
		.where(Bundle.warehouse.isin(scope_warehouses))
		.where(Entry.batch_no.isin(batch_names))
	).run(as_dict=True)

	SLE = frappe.qb.DocType("Stock Ledger Entry")
	unbundled = (
		frappe.qb.from_(SLE)
		.select(SLE.batch_no, SLE.actual_qty.as_("qty"))
		.where(SLE.is_cancelled == 0)
		.where(SLE.warehouse.isin(scope_warehouses))
		.where(SLE.batch_no.isin(batch_names))
		.where(SLE.serial_and_batch_bundle.isnull() | (SLE.serial_and_batch_bundle == ""))
	).run(as_dict=True)

	qty_by_batch = {}
	for row in bundled:
		qty = abs(flt(row["qty"]))
		signed = -qty if row["type_of_transaction"] == "Outward" else qty
		qty_by_batch[row["batch_no"]] = qty_by_batch.get(row["batch_no"], 0.0) + signed
	for row in unbundled:
		qty_by_batch[row["batch_no"]] = qty_by_batch.get(row["batch_no"], 0.0) + flt(row["qty"])

	totals = {}
	for batch_name, qty in qty_by_batch.items():
		if qty > 0:
			item_code = batch_item[batch_name]
			totals[item_code] = totals.get(item_code, 0.0) + qty
	return totals


def get_projected_available(item_codes, scope_warehouses, company=None, as_of_date=None):
	"""``{item_code: {actual_qty, projected_qty, ury_reserved_qty, transfer_qty,
	expired_qty, projected_available}}``.

	Bin quantities are summed over the scope in one query; active URY
	reservations come from one batched query (`active_ury_reservation_qty_by_item`),
	in-scope transfer requests from `_in_scope_transfer_qty_by_item` and expired
	batch stock from `_expired_batch_qty_by_item` (expiry checked against
	`as_of_date`, default today). ``projected_available = projected_qty -
	ury_reserved_qty - transfer_qty - expired_qty``. Items without a Bin report zeros.
	"""
	item_codes = list({code for code in (item_codes or []) if code})
	scope_warehouses = list({wh for wh in (scope_warehouses or []) if wh})
	result = {
		code: {
			"actual_qty": 0.0,
			"projected_qty": 0.0,
			"ury_reserved_qty": 0.0,
			"transfer_qty": 0.0,
			"expired_qty": 0.0,
			"projected_available": 0.0,
		}
		for code in item_codes
	}
	if not item_codes or not scope_warehouses:
		return result

	bin_ = frappe.qb.DocType("Bin")
	rows = (
		frappe.qb.from_(bin_)
		.select(bin_.item_code, Sum(bin_.actual_qty).as_("actual_qty"), Sum(bin_.projected_qty).as_("projected_qty"))
		.where(bin_.item_code.isin(item_codes))
		.where(bin_.warehouse.isin(scope_warehouses))
		.groupby(bin_.item_code)
	).run(as_dict=True)
	for row in rows:
		result[row["item_code"]]["actual_qty"] = flt(row["actual_qty"], PRECISION)
		result[row["item_code"]]["projected_qty"] = flt(row["projected_qty"], PRECISION)

	reserved = active_ury_reservation_qty_by_item(item_codes, scope_warehouses, company)
	transfers = _in_scope_transfer_qty_by_item(item_codes, scope_warehouses)
	expired = _expired_batch_qty_by_item(item_codes, scope_warehouses, getdate(as_of_date or nowdate()))
	for item_code, entry in result.items():
		entry["ury_reserved_qty"] = flt(reserved.get(item_code), PRECISION)
		entry["transfer_qty"] = flt(transfers.get(item_code), PRECISION)
		entry["expired_qty"] = flt(expired.get(item_code), PRECISION)
		entry["projected_available"] = flt(
			entry["projected_qty"] - entry["ury_reserved_qty"] - entry["transfer_qty"] - entry["expired_qty"],
			PRECISION,
		)
	return result


# --- formula ------------------------------------------------------------------


def compute_suggestion(
	*,
	avg_daily_consumption,
	interval_days,
	lead_time_days,
	buffer_percent,
	projected_available,
	min_order_qty,
	order_multiple,
	purchase_uom_config,
):
	"""Pure formula. Returns every intermediate value (stock UOM unless noted).

	Keys: coverage_days, forecast_qty, buffer_qty, target_qty, net_qty, qty
	(after min order / multiple), min_order_applied, multiple_applied,
	suggested_qty (purchase UOM), purchase_uom, conversion_factor,
	stock_qty_after_rounding (stock UOM equivalent of suggested_qty),
	blocker (None, or ``purchase_uom_conversion_missing``) and reason
	(text when suggested_qty is 0 or blocked, else None).

	`min_order_qty` and `order_multiple` are stock UOM. When the packet
	conversion is missing, or `purchase_uom_config` is None, `blocker` is set
	and the suggestion stays in stock UOM (conversion factor 1).
	"""
	coverage_days = cint(interval_days) + cint(lead_time_days)
	forecast_qty = flt(flt(avg_daily_consumption) * coverage_days, PRECISION)
	buffer_qty = flt(compute_buffer_qty(forecast_qty, buffer_percent), PRECISION)
	target_qty = flt(forecast_qty + buffer_qty, PRECISION)
	net_qty = flt(max(0.0, target_qty - flt(projected_available)), PRECISION)

	qty = 0.0
	min_order_applied = multiple_applied = False
	if net_qty > 0:
		qty = net_qty
		if flt(min_order_qty) > qty:
			qty = flt(min_order_qty)
			min_order_applied = True
		if flt(order_multiple) > 0:
			# round before ceil so float noise (0.3 / 0.1) never adds a multiple
			multiples = ceil(flt(qty / flt(order_multiple), PRECISION))
			rounded = flt(multiples * flt(order_multiple), PRECISION)
			multiple_applied = rounded != qty
			qty = rounded
	qty = flt(qty, PRECISION)

	blocker = None
	config = purchase_uom_config
	if config is None or config.get("missing"):
		blocker = "purchase_uom_conversion_missing"
		config = {"uom": (config or {}).get("purchase_uom"), "conversion_factor": 1.0, "whole": False}

	if qty > 0:
		suggested_qty = _to_purchase_qty(qty, config)
		stock_qty_after_rounding = flt(suggested_qty * flt(config["conversion_factor"]), PRECISION)
	else:
		suggested_qty = 0.0
		stock_qty_after_rounding = 0.0

	reason = None
	if blocker:
		reason = "Purchase UOM conversion is missing; quantity is in stock UOM"
	elif suggested_qty <= 0:
		reason = REASON_NO_CONSUMPTION if forecast_qty <= 0 else REASON_STOCK_COVERS

	return {
		"coverage_days": coverage_days,
		"forecast_qty": forecast_qty,
		"buffer_qty": buffer_qty,
		"target_qty": target_qty,
		"net_qty": net_qty,
		"qty": qty,
		"min_order_applied": min_order_applied,
		"multiple_applied": multiple_applied,
		"suggested_qty": flt(suggested_qty, PRECISION),
		"purchase_uom": config.get("uom"),
		"conversion_factor": flt(config["conversion_factor"]),
		"stock_qty_after_rounding": stock_qty_after_rounding,
		"blocker": blocker,
		"reason": reason,
	}


# --- schedule projection ------------------------------------------------------


def _scope_warehouses(schedule_doc):
	warehouses = [row.warehouse for row in (schedule_doc.get("stock_scope_warehouses") or []) if row.warehouse]
	if not warehouses and schedule_doc.get("warehouse"):
		warehouses = [schedule_doc.warehouse]
	return list(dict.fromkeys(warehouses))


def build_projection(schedule_doc, as_of_date, rows=None):
	"""Projection per schedule item row, sorted by ``(item_group, item_code)``.

	`rows` defaults to ``schedule_doc.items``. Query count is constant in the
	number of rows: one Item query, one buffer % query, two SLE queries, one
	Bin query, one reservation query. The packet config helper
	(`_purchase_uom_config`) is per item (cached Item reads; one UOM
	conversion lookup per packet item).

	Each dict has item_code, item_name, item_group, supplier, stock_uom,
	interval_days, lead_time_days, order_multiple, min_order_qty,
	buffer_percent, avg_daily_consumption, actual_qty, projected_qty,
	ury_reserved_qty, projected_available, plus every `compute_suggestion` key.
	"""
	rows = list(schedule_doc.get("items") or [] if rows is None else rows)
	if not rows:
		return []
	item_codes = list(dict.fromkeys(row.item_code for row in rows if row.item_code))
	scope = _scope_warehouses(schedule_doc)

	items = {
		row["name"]: row
		for row in frappe.get_all(
			"Item",
			filters={"name": ["in", item_codes]},
			fields=["name", "item_name", "item_group", "stock_uom", "min_order_qty"],
		)
	}
	buffers = get_item_buffer_percents(item_codes)
	consumption = get_avg_daily_consumption(
		item_codes, scope, cint(schedule_doc.get("consumption_lookback_days")) or 28, as_of_date
	)
	available = get_projected_available(
		item_codes, scope, schedule_doc.get("company"), as_of_date=as_of_date
	)

	out = []
	for row in rows:
		item = items.get(row.item_code) or {}
		stock = available.get(row.item_code) or {}
		interval_days = cint(schedule_doc.interval_days_for(row))
		suggestion = compute_suggestion(
			avg_daily_consumption=consumption.get(row.item_code, 0.0),
			interval_days=interval_days,
			lead_time_days=cint(row.get("lead_time_days")),
			buffer_percent=buffers.get(row.item_code, 0.0),
			projected_available=stock.get("projected_available", 0.0),
			min_order_qty=item.get("min_order_qty") or 0,
			order_multiple=row.get("purchase_qty") or 0,
			purchase_uom_config=_purchase_uom_config(row.item_code),
		)
		out.append(
			{
				"item_code": row.item_code,
				"item_name": item.get("item_name") or row.get("item_name"),
				"item_group": item.get("item_group") or row.get("item_group") or "",
				"supplier": row.get("supplier"),
				"stock_uom": item.get("stock_uom"),
				"interval_days": interval_days,
				"lead_time_days": cint(row.get("lead_time_days")),
				"order_multiple": flt(row.get("purchase_qty")),
				"min_order_qty": flt(item.get("min_order_qty")),
				"buffer_percent": buffers.get(row.item_code, 0.0),
				"avg_daily_consumption": consumption.get(row.item_code, 0.0),
				"actual_qty": stock.get("actual_qty", 0.0),
				"projected_qty": stock.get("projected_qty", 0.0),
				"ury_reserved_qty": stock.get("ury_reserved_qty", 0.0),
				"projected_available": stock.get("projected_available", 0.0),
				**suggestion,
			}
		)
	return sorted(out, key=lambda d: (d["item_group"] or "", d["item_code"] or ""))
