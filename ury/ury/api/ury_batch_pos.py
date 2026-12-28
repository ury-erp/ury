"""Stamp the reserved batch onto POS Invoice rows (track sa-batch-production-release-1).

Called from `CustomPOSInvoice.validate` before ERPNext's own validation. For a
batch-tracked item the sale must consume the batch URY reserved for the order,
or, for a Made-to-Order item, the batch its production created:

1. Sources, in order: active `URY Stock Reservation` rows of this order for the
   item (batch set), then batches produced by this order's posted MTO
   fulfilment intents.
2. Unexpired sources only. A reserved batch that expired meanwhile is replaced
   by a first-expiry-first pick from usable stock.
3. If one batch covers the row, it is written to `batch_no` with
   `use_serial_batch_fields = 1`, so ERPNext builds the bundle from it at submit
   and carries it into the consolidated Sales Invoice.
4. If the row needs more than one batch, `batch_no` is cleared and ERPNext picks
   at consolidation (`auto_create_serial_and_batch_bundle_for_outward`), which
   excludes expired batches and follows Stock Settings `Pick Serial / Batch
   Based On` (set it to Expiry). Known limitation, recorded in the track.

Rows that already carry a Serial and Batch Bundle, returns and non-batch items
are left untouched.
"""

import json

import frappe
from frappe.utils import flt

from ury.ury.api.ury_batch_service import QTY_TOLERANCE, get_produced_batches, get_usable_batches, is_batch_tracked, is_expired

RESERVATION_DOCTYPE = "URY Stock Reservation"
INTENT_DOCTYPE = "URY Fulfilment Posting Intent"


def assign_reserved_batches(doc):
	if doc.get("is_return") or doc.docstatus == 2:
		return
	for row in doc.get("items") or []:
		if not row.item_code or row.get("serial_and_batch_bundle"):
			continue
		if not is_batch_tracked(row.item_code):
			continue
		_assign_row(doc, row)


def _assign_row(doc, row):
	need = flt(row.get("stock_qty") or row.qty)
	if need <= 0:
		return
	sources = [s for s in _reserved_batches(doc.name, row) + _produced_batches(doc.name, row.item_code) if not is_expired(s["expiry_date"])]
	batch = _single_covering(sources, need)
	if not batch and not sources:
		usable = get_usable_batches(row.item_code, row.warehouse)
		batch = usable[0].batch_no if usable and flt(usable[0].qty) + QTY_TOLERANCE >= need else None
	if batch:
		row.batch_no = batch
		row.use_serial_batch_fields = 1
	elif row.get("batch_no"):
		# Needs several batches (or none usable): let ERPNext pick at consolidation.
		row.batch_no = None


def _single_covering(sources, need):
	merged = {}
	for source in sources:
		merged[source["batch_no"]] = merged.get(source["batch_no"], 0.0) + flt(source["qty"])
	if len(merged) == 1:
		batch_no, qty = next(iter(merged.items()))
		if qty + QTY_TOLERANCE >= need:
			return batch_no
	return None


def _reserved_batches(order_ref, row):
	if not order_ref:
		return []
	rows = frappe.get_all(
		RESERVATION_DOCTYPE,
		filters={
			"order_ref": order_ref,
			"component_item": row.item_code,
			"status": "Reserved",
			"batch_no": ["is", "set"],
		},
		fields=["batch_no", "qty", "audit_log", "warehouse"],
		order_by="creation asc",
	)
	line_key = row.get("reservation_line_key")
	result = []
	for r in rows:
		if row.get("warehouse") and r.warehouse != row.warehouse:
			continue
		if line_key and _line_key(r.audit_log) not in (None, line_key):
			continue
		result.append({"batch_no": r.batch_no, "qty": flt(r.qty), "expiry_date": frappe.db.get_value("Batch", r.batch_no, "expiry_date")})
	return result


def _line_key(audit_log):
	try:
		entries = json.loads(audit_log or "[]")
	except ValueError:
		return None
	for entry in entries if isinstance(entries, list) else []:
		key = (entry.get("frozen_context") or {}).get("reservation_line_key")
		if key:
			return key
	return None


def _produced_batches(order_ref, item_code):
	if not order_ref or not frappe.db.exists("DocType", INTENT_DOCTYPE):
		return []
	result = []
	for stock_entry in frappe.get_all(
		INTENT_DOCTYPE,
		filters={"order_ref": order_ref, "status": "POSTED", "erpnext_stock_entry": ["is", "set"]},
		pluck="erpnext_stock_entry",
	):
		for batch in get_produced_batches(stock_entry, item_code):
			result.append({"batch_no": batch.batch_no, "qty": batch.qty, "expiry_date": batch.expiry_date})
	return result
