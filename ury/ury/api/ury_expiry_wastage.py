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
  wastage rows for the same batch and warehouse. Authorized wastage has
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
from frappe.utils import flt, getdate, today

from ury.ury.api.ury_production_alerts import EXPIRED_STOCK, notify

SOURCE = "Batch Expiry"
QTY_TOLERANCE = 1e-6

_EXPIRED_STOCK_SQL = """
	SELECT
		sle.item_code AS item_code,
		sle.warehouse AS warehouse,
		sle.company AS company,
		sbe.batch_no AS batch_no,
		batch.expiry_date AS expiry_date,
		SUM(sbe.qty) AS qty
	FROM `tabStock Ledger Entry` sle
	INNER JOIN `tabSerial and Batch Entry` sbe ON sbe.parent = sle.serial_and_batch_bundle
	INNER JOIN `tabBatch` batch ON batch.name = sbe.batch_no
	WHERE sle.is_cancelled = 0
	  AND sle.docstatus < 2
	  AND batch.expiry_date IS NOT NULL
	  AND batch.expiry_date < %(on_date)s
	GROUP BY sle.item_code, sle.warehouse, sle.company, sbe.batch_no, batch.expiry_date
	HAVING SUM(sbe.qty) > 0
	ORDER BY sle.warehouse, batch.expiry_date, sbe.batch_no
"""


def run(on_date=None):
	"""Scheduler entry point. Returns the names of the Draft wastage created."""
	on_date = getdate(on_date or today())
	by_warehouse = {}
	for row in frappe.db.sql(_EXPIRED_STOCK_SQL, {"on_date": on_date}, as_dict=True):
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
	frappe.db.sql("SELECT name FROM `tabBatch` WHERE name IN %(names)s FOR UPDATE", {"names": batches})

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


def _open_draft_qty(batch_no, warehouse):
	return flt(
		frappe.db.sql(
			"""
			SELECT COALESCE(SUM(wi.qty), 0)
			FROM `tabWastage Item` wi
			INNER JOIN `tabURY Wastage` w ON w.name = wi.parent AND wi.parenttype = 'URY Wastage'
			WHERE wi.batch_no = %(batch_no)s
			  AND w.warehouse = %(warehouse)s
			  AND w.docstatus = 0
			  AND w.status = 'Draft'
			""",
			{"batch_no": batch_no, "warehouse": warehouse},
		)[0][0]
	)


def _rejected_for_same_qty(batch_no, warehouse, ledger_qty):
	rejected = frappe.db.sql(
		"""
		SELECT wi.qty
		FROM `tabWastage Item` wi
		INNER JOIN `tabURY Wastage` w ON w.name = wi.parent AND wi.parenttype = 'URY Wastage'
		WHERE wi.batch_no = %(batch_no)s
		  AND w.warehouse = %(warehouse)s
		  AND w.status = 'Rejected'
		  AND w.wastage_source = %(source)s
		""",
		{"batch_no": batch_no, "warehouse": warehouse, "source": SOURCE},
	)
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
