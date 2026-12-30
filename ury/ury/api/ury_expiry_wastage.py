"""Midnight job: raise Draft URY Wastage for expired batch stock.

Scheduled `0 0 * * *` in hooks.py, so it runs at midnight in the System
Settings timezone. Detection and write-off are separate steps: this job only
creates Draft wastage (reason Expired, source Batch Expiry, one row per batch);
a manager approves it through `approve_wastage`, which posts a Material Issue
naming the batch. Track sa-batch-production-release-1.

Rules:
- Expired = `Batch.expiry_date` before the run date; quantity per batch and
  warehouse comes from the stock ledger, never a URY counter.
- Quantity to raise = ledger quantity minus quantity already in open Draft
  wastage rows for the same batch and warehouse. Submitted wastage has
  already left the ledger through its Stock Entry.
- A batch and warehouse with a Rejected Batch Expiry draft for the same
  quantity is skipped until its quantity changes (user decision 2026-11-11).
- One Draft per (branch, company, warehouse). Each warehouse runs in its own
  savepoint, with the batch rows locked, so one failure never undoes another
  and a rerun raises nothing twice.
- Never submits.
"""

import frappe
from frappe import _
from frappe.query_builder.functions import Coalesce, Sum
from frappe.utils import flt, getdate, today

from ury.ury.api.ury_production_alerts import EXPIRED_STOCK, notify

SOURCE = "Batch Expiry"
QTY_TOLERANCE = 1e-6


def _expired_stock_query(on_date):
	"""Batch stock per (item, warehouse, company, batch) already past expiry on `on_date`."""
	SLE = frappe.qb.DocType("Stock Ledger Entry")
	SBE = frappe.qb.DocType("Serial and Batch Entry")
	Batch = frappe.qb.DocType("Batch")
	return (
		frappe.qb.from_(SLE)
		.inner_join(SBE).on(SBE.parent == SLE.serial_and_batch_bundle)
		.inner_join(Batch).on(Batch.name == SBE.batch_no)
		.select(
			SLE.item_code.as_("item_code"),
			SLE.warehouse.as_("warehouse"),
			SLE.company.as_("company"),
			SBE.batch_no.as_("batch_no"),
			Batch.expiry_date.as_("expiry_date"),
			Sum(SBE.qty).as_("qty"),
		)
		.where(SLE.is_cancelled == 0)
		.where(SLE.docstatus < 2)
		.where(Batch.expiry_date.isnotnull())
		.where(Batch.expiry_date < on_date)
		.groupby(SLE.item_code, SLE.warehouse, SLE.company, SBE.batch_no, Batch.expiry_date)
		.having(Sum(SBE.qty) > 0)
		.orderby(SLE.warehouse, Batch.expiry_date, SBE.batch_no)
	)


def run(on_date=None):
	"""Scheduler entry point. Returns the names of the Draft wastage created."""
	on_date = getdate(on_date or today())
	by_warehouse = {}
	for row in _expired_stock_query(on_date).run(as_dict=True):
		by_warehouse.setdefault((row.warehouse, row.company), []).append(row)

	created = []
	for (warehouse, company), rows in by_warehouse.items():
		frappe.db.savepoint("ury_expiry_wastage")
		try:
			name = _raise_for_warehouse(warehouse, company, rows, on_date)
			if name:
				created.append(name)
		except Exception:
			frappe.db.rollback(save_point="ury_expiry_wastage")
			frappe.log_error(
				title=_("Expired stock wastage failed for {0}").format(warehouse), message=frappe.get_traceback()
			)
	return created


def _raise_for_warehouse(warehouse, company, rows, on_date):
	branch = branch_for_warehouse(warehouse)
	if not branch:
		frappe.log_error(
			title=_("Expired stock wastage skipped for {0}").format(warehouse),
			message=_("No branch could be resolved for warehouse {0}; no Draft wastage created.").format(warehouse),
		)
		return None

	batches = sorted({row.batch_no for row in rows})
	# Serialise concurrent or repeated runs over the same batches.
	_lock_batches(batches)

	items = []
	for row in rows:
		ledger_qty = flt(row.qty)
		if _rejected_for_same_qty(row.batch_no, warehouse, ledger_qty):
			continue
		raise_qty = ledger_qty - _open_draft_qty(row.batch_no, warehouse)
		if raise_qty <= QTY_TOLERANCE:
			continue
		items.append(
			{
				"item_code": row.item_code,
				"batch_no": row.batch_no,
				"qty": raise_qty,
				"uom": frappe.get_cached_value("Item", row.item_code, "stock_uom"),
			}
		)
	if not items:
		return None

	doc = frappe.get_doc(
		{
			"doctype": "URY Wastage",
			"branch": branch,
			"company": company,
			"warehouse": warehouse,
			"status": "Draft",
			"wastage_source": SOURCE,
			"reason_category": "Expired",
			"reason_notes": _("Expired batch stock found by the {0} expiry check.").format(on_date),
			"captured_by": "Administrator",
			"items": items,
		}
	)
	doc.flags.ignore_permissions = True
	doc.insert(ignore_permissions=True)

	notify(
		EXPIRED_STOCK,
		branch,
		_("Expired stock: {0} batch(es) in {1}").format(len(items), warehouse),
		_("Draft wastage {0} lists expired batch stock in {1}. Review and approve it to write the stock off.").format(
			doc.name, warehouse
		),
	)
	return doc.name


def _lock_batches(batches):
	Batch = frappe.qb.DocType("Batch")
	frappe.qb.from_(Batch).select(Batch.name).where(Batch.name.isin(batches)).for_update().run()


def _open_draft_qty(batch_no, warehouse):
	WI = frappe.qb.DocType("Wastage Item")
	W = frappe.qb.DocType("URY Wastage")
	total = (
		frappe.qb.from_(WI)
		.inner_join(W).on((W.name == WI.parent) & (WI.parenttype == "URY Wastage"))
		.select(Coalesce(Sum(WI.qty), 0))
		.where(WI.batch_no == batch_no)
		.where(W.warehouse == warehouse)
		.where(W.docstatus == 0)
		.where(W.status.isin(["Draft", "Approved"]))
	).run()
	return flt(total[0][0])


def _rejected_for_same_qty(batch_no, warehouse, ledger_qty):
	WI = frappe.qb.DocType("Wastage Item")
	W = frappe.qb.DocType("URY Wastage")
	rejected = (
		frappe.qb.from_(WI)
		.inner_join(W).on((W.name == WI.parent) & (WI.parenttype == "URY Wastage"))
		.select(WI.qty)
		.where(WI.batch_no == batch_no)
		.where(W.warehouse == warehouse)
		.where(W.status == "Rejected")
		.where(W.wastage_source == SOURCE)
	).run()
	return any(abs(flt(qty) - flt(ledger_qty)) <= QTY_TOLERANCE for (qty,) in rejected)


def branch_for_warehouse(warehouse):
	"""The branch that owns a warehouse, from URY production and POS setup."""
	for doctype, field in (
		("URY Production Department", "department_warehouse"),
		("URY Production Unit", "warehouse"),
		("POS Profile", "warehouse"),
		("URY Item Production Configuration", "direct_retail_warehouse"),
		("URY Item Production Configuration", "external_receiving_warehouse"),
	):
		if frappe.db.has_column(doctype, field):
			branch = frappe.db.get_value(doctype, {field: warehouse}, "branch")
			if branch:
				return branch
	return None
