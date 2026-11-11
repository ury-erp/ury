"""ERPNext batch helpers for URY batch production (Release 1).

URY does not create Batch documents itself. For an item with
`has_batch_no = 1` and `create_new_batch = 1`, ERPNext creates a new Batch for
every inward finished-goods row at Stock Entry submit
(`erpnext.stock.serial_batch_bundle.SerialBatchBundle.process_batch_no`), with
`manufacturing_date` = the Stock Entry posting date and `expiry_date` =
manufacturing date + `Item.shelf_life_in_days` (`Batch.set_expiry_date`).
Verified on ury.local in Stage 0 (track RESEARCH.md section 4).

This module provides:

- configuration checks run before any production document is built,
- batch balances read from the stock ledger (never a URY-side counter),
- FEFO allocation over unexpired batches,
- lookup of the batches a submitted Stock Entry produced.
"""

import frappe
from frappe import _
from frappe.utils import flt, getdate, today

BATCH_FIELDS = ("has_batch_no", "create_new_batch", "has_expiry_date", "shelf_life_in_days")
QTY_TOLERANCE = 1e-6

# Batch quantity per (batch, warehouse) from the stock ledger. Mirrors how ERPNext
# derives batch stock: Serial and Batch Entry rows of bundles referenced by
# non-cancelled Stock Ledger Entries. POS Invoice bundles have no SLE and do not
# count here (they are stock-neutral until consolidation).
_BATCH_BALANCE_SQL = """
	SELECT
		sbe.batch_no AS batch_no,
		SUM(sbe.qty) AS qty,
		batch.expiry_date AS expiry_date,
		batch.manufacturing_date AS manufacturing_date,
		batch.creation AS batch_creation
	FROM `tabStock Ledger Entry` sle
	INNER JOIN `tabSerial and Batch Entry` sbe ON sbe.parent = sle.serial_and_batch_bundle
	INNER JOIN `tabBatch` batch ON batch.name = sbe.batch_no
	WHERE sle.item_code = %(item_code)s
	  AND sle.warehouse = %(warehouse)s
	  AND sle.is_cancelled = 0
	  AND sle.docstatus < 2
	  AND batch.disabled = 0
	GROUP BY sbe.batch_no, batch.expiry_date, batch.manufacturing_date, batch.creation
	HAVING SUM(sbe.qty) > 0
"""


def get_item_batch_flags(item_code) -> frappe._dict:
	values = frappe.get_cached_value("Item", item_code, list(BATCH_FIELDS), as_dict=True) or {}
	return frappe._dict({field: values.get(field) for field in BATCH_FIELDS})


def is_batch_tracked(item_code) -> bool:
	return bool(item_code) and bool(get_item_batch_flags(item_code).has_batch_no)


def validate_batch_config(item_code):
	"""Refuse production of an item whose batch setup cannot produce a valid batch.

	Called before any Work Order or Stock Entry is built, so a misconfigured item
	fails with a clear message instead of an ERPNext error half way through a
	posting. Non-batch items pass unchanged.
	"""
	flags = get_item_batch_flags(item_code)
	if flags.has_expiry_date and not flags.has_batch_no:
		frappe.throw(
			_("Item {0} tracks expiry but is not batch-tracked. Enable Has Batch No.").format(item_code),
			title=_("Batch Configuration"),
		)
	if not flags.has_batch_no:
		return
	if not flags.create_new_batch:
		frappe.throw(
			_(
				"Item {0} is batch-tracked but Automatically Create New Batch is off, so production cannot "
				"create its batch. Enable Automatically Create New Batch on the Item."
			).format(item_code),
			title=_("Batch Configuration"),
		)
	if flags.has_expiry_date and flt(flags.shelf_life_in_days) <= 0:
		frappe.throw(
			_("Item {0} tracks expiry but Shelf Life In Days is not set.").format(item_code),
			title=_("Batch Configuration"),
		)


def is_expired(expiry_date, on_date=None) -> bool:
	return bool(expiry_date) and getdate(expiry_date) < getdate(on_date or today())


def get_batch_balances(item_code, warehouse, conn=None, include_expired=False, on_date=None):
	"""Positive batch balances for item+warehouse, ordered first-expiry-first.

	`conn` lets a caller read on a separate connection (for example the
	committed-read connection used inside `create_reservation`), so the result
	reflects the latest committed ledger rather than a stale REPEATABLE READ
	snapshot. Batches without an expiry date sort last, oldest first.
	"""
	db = conn or frappe.db
	rows = db.sql(_BATCH_BALANCE_SQL, {"item_code": item_code, "warehouse": warehouse}, as_dict=True)
	result = []
	for row in rows:
		if not include_expired and is_expired(row.get("expiry_date"), on_date):
			continue
		result.append(
			frappe._dict(
				batch_no=row["batch_no"],
				qty=flt(row["qty"]),
				expiry_date=row.get("expiry_date"),
				manufacturing_date=row.get("manufacturing_date"),
				batch_creation=row.get("batch_creation"),
			)
		)
	return sort_fefo(result)


def sort_fefo(rows):
	"""First-expiry-first; no-expiry batches last; ties by batch creation."""
	return sorted(
		rows,
		key=lambda r: (
			r.get("expiry_date") is None,
			getdate(r["expiry_date"]) if r.get("expiry_date") else getdate("2999-12-31"),
			str(r.get("batch_creation") or ""),
			r.get("batch_no") or "",
		),
	)


def get_usable_batches(item_code, warehouse, reserved_by_batch=None, conn=None, on_date=None):
	"""Unexpired batches with quantity left after `reserved_by_batch` is deducted."""
	reserved_by_batch = reserved_by_batch or {}
	usable = []
	for row in get_batch_balances(item_code, warehouse, conn=conn, on_date=on_date):
		free = flt(row.qty) - flt(reserved_by_batch.get(row.batch_no))
		if free > QTY_TOLERANCE:
			usable.append(frappe._dict(row, qty=free))
	return usable


def get_usable_qty(item_code, warehouse, reserved_by_batch=None, conn=None, on_date=None) -> float:
	return sum(
		flt(r.qty)
		for r in get_usable_batches(item_code, warehouse, reserved_by_batch, conn=conn, on_date=on_date)
	)


def allocate_fefo(usable_batches, qty):
	"""Split `qty` over `usable_batches` (already FEFO-ordered).

	Returns (allocations, shortfall) where allocations is a list of
	{"batch_no", "qty"} and shortfall is the quantity not covered.
	"""
	remaining = flt(qty)
	allocations = []
	for row in usable_batches:
		if remaining <= QTY_TOLERANCE:
			break
		take = min(flt(row.qty), remaining)
		if take > QTY_TOLERANCE:
			allocations.append(frappe._dict(batch_no=row.batch_no, qty=take, expiry_date=row.get("expiry_date")))
			remaining -= take
	return allocations, max(0.0, remaining if remaining > QTY_TOLERANCE else 0.0)


def get_produced_batches(stock_entry, item_code=None):
	"""Batches received by a submitted Stock Entry (inward rows), read from the ledger."""
	filters = {"voucher_type": "Stock Entry", "voucher_no": stock_entry, "is_cancelled": 0, "actual_qty": [">", 0]}
	if item_code:
		filters["item_code"] = item_code
	sles = frappe.get_all(
		"Stock Ledger Entry",
		filters=filters,
		fields=["item_code", "warehouse", "serial_and_batch_bundle"],
	)
	produced = []
	for sle in sles:
		if not sle.serial_and_batch_bundle:
			continue
		for entry in frappe.get_all(
			"Serial and Batch Entry",
			filters={"parent": sle.serial_and_batch_bundle},
			fields=["batch_no", "qty"],
		):
			if entry.batch_no:
				produced.append(
					frappe._dict(
						item_code=sle.item_code,
						warehouse=sle.warehouse,
						batch_no=entry.batch_no,
						qty=abs(flt(entry.qty)),
						expiry_date=frappe.db.get_value("Batch", entry.batch_no, "expiry_date"),
					)
				)
	return produced
