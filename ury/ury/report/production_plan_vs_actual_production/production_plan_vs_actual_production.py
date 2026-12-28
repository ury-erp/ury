# Copyright (c) 2026, Tridz Technologies and contributors
# For license information, please see license.txt

"""Suggested, approved and produced quantities of sales-plan Production Plan Items.

Made-to-order rows (custom_ury_no_work_order) have no Work Order on the plan:
they are produced per order, so their produced qty is read from the Work Orders
raised for that day's KOTs.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, flt, getdate

PRODUCTION_PLAN = "Production Plan"
PRODUCTION_PLAN_ITEM = "Production Plan Item"
SALES_PLAN = "URY Sales Plan"
BLOCK_DOCTYPE = "URY Production Block"
SUBMITTED = 1
CANCELLED = 2


def execute(filters=None):
	filters = frappe._dict(filters or {})
	return get_columns(), with_total_row(get_data(filters))


def get_columns():
	return [
		{"label": _("Date"), "fieldname": "date", "fieldtype": "Date", "width": 100},
		{"label": _("Production Plan"), "fieldname": "production_plan", "fieldtype": "Link", "options": "Production Plan", "width": 160},
		{"label": _("Department"), "fieldname": "department", "fieldtype": "Link", "options": "URY Production Department", "width": 140},
		{"label": _("Block"), "fieldname": "block", "fieldtype": "Link", "options": "URY Production Block", "width": 150},
		{"label": _("Item"), "fieldname": "item_code", "fieldtype": "Link", "options": "Item", "width": 130},
		{"label": _("Suggested Qty"), "fieldname": "suggested_qty", "fieldtype": "Float", "precision": 3, "width": 110},
		{"label": _("Approved Qty"), "fieldname": "approved_qty", "fieldtype": "Float", "precision": 3, "width": 110},
		{"label": _("Produced Qty"), "fieldname": "produced_qty", "fieldtype": "Float", "precision": 3, "width": 110},
		{"label": _("Planner Override"), "fieldname": "planner_override", "fieldtype": "Float", "precision": 3, "width": 120},
		{"label": _("Execution Gap"), "fieldname": "execution_gap", "fieldtype": "Float", "precision": 3, "width": 120},
		{"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 120},
	]


def get_data(filters):
	lines = get_plan_item_lines(filters)
	if any(cint(line.custom_ury_no_work_order) for line in lines):
		fill_made_to_order(lines, get_order_production(filters))
	sequences = get_block_sequences({line.block for line in lines})
	rows = [build_row(line, sequences) for line in lines]
	if filters.department:
		rows = [row for row in rows if row["department"] == filters.department]
	return sort_rows(rows)


# Database access

def get_plan_item_lines(filters):
	"""Return Production Plan Items of non-cancelled plans linked to the branch's sales plans."""
	PP = frappe.qb.DocType(PRODUCTION_PLAN)
	PPI = frappe.qb.DocType(PRODUCTION_PLAN_ITEM)
	SP = frappe.qb.DocType(SALES_PLAN)
	query = (
		frappe.qb.from_(PPI)
		.inner_join(PP)
		.on(PP.name == PPI.parent)
		.inner_join(SP)
		.on(SP.name == PP.custom_ury_sales_plan)
		.select(
			PP.name.as_("production_plan"),
			PP.docstatus.as_("plan_docstatus"),
			PP.status.as_("plan_status"),
			PP.custom_ury_department.as_("plan_department"),
			PP.custom_ury_production_block.as_("block"),
			PPI.item_code,
			PPI.planned_start_date,
			PPI.planned_qty,
			PPI.produced_qty,
			PPI.custom_ury_no_work_order,
			PPI.custom_ury_suggested_qty.as_("suggested_qty"),
			PPI.custom_ury_department.as_("item_department"),
		)
		.where(PP.docstatus != CANCELLED)
		.where(SP.company == filters.company)
		.where(SP.branch == filters.branch)
		.where(PPI.planned_start_date >= filters.from_date)
		.where(PPI.planned_start_date < add_days(filters.to_date, 1))
	)
	if filters.item_code:
		query = query.where(PPI.item_code == filters.item_code)
	if filters.production_block:
		query = query.where(PP.custom_ury_production_block == filters.production_block)
	return query.run(as_dict=True)


def get_order_production(filters):
	"""Return {(date, item_code): produced qty} of the branch's per-order Work Orders."""
	WO = frappe.qb.DocType("Work Order")
	KOT_ITEM = frappe.qb.DocType("URY KOT Items")
	KOT = frappe.qb.DocType("URY KOT")
	rows = (
		frappe.qb.from_(WO)
		.inner_join(KOT_ITEM)
		.on(KOT_ITEM.name == WO.custom_ury_kot_item)
		.inner_join(KOT)
		.on(KOT.name == KOT_ITEM.parent)
		.select(WO.production_item, WO.planned_start_date, WO.produced_qty)
		.where(WO.docstatus == SUBMITTED)
		.where(WO.company == filters.company)
		.where(KOT.branch == filters.branch)
		.where(WO.planned_start_date >= filters.from_date)
		.where(WO.planned_start_date < add_days(filters.to_date, 1))
	).run(as_dict=True)
	produced = {}
	for row in rows:
		key = (getdate(row.planned_start_date), row.production_item)
		produced[key] = flt(produced.get(key)) + flt(row.produced_qty)
	return produced


def get_block_sequences(block_names):
	names = [name for name in block_names if name]
	if not names:
		return {}
	rows = frappe.get_all(BLOCK_DOCTYPE, filters={"name": ["in", names]}, fields=["name", "sequence"])
	return {row.name: cint(row.sequence) for row in rows}


# Pure helpers

def fill_made_to_order(lines, produced):
	"""Put each day's order production on the item's first made-to-order row."""
	for line in lines:
		if cint(line.custom_ury_no_work_order):
			key = (getdate(line.planned_start_date), line.item_code)
			line.produced_qty = produced.pop(key, 0.0)

def build_row(line, sequences):
	block = line.block or ""
	approved = flt(line.planned_qty) if cint(line.plan_docstatus) == SUBMITTED else None
	suggested = flt(line.suggested_qty)
	produced = flt(line.produced_qty)
	return {
		"date": getdate(line.planned_start_date),
		"production_plan": line.production_plan,
		"department": line.item_department or line.plan_department or "",
		"block": block,
		"block_sequence": sequences.get(block, 0),
		"item_code": line.item_code,
		"suggested_qty": suggested,
		"approved_qty": approved,
		"produced_qty": produced,
		"planner_override": planner_override(approved, suggested),
		"execution_gap": execution_gap(produced, approved),
		"status": line.plan_status,
	}


def planner_override(approved_qty, suggested_qty):
	"""Return approved - suggested; None until the plan is submitted.

	A row with no suggestion (created before batch sizing, or not batch-sized)
	has nothing to override, so it is None too. A sized row never suggests 0:
	ERPNext refuses a zero-quantity plan row, so no such row exists.
	"""
	if approved_qty is None or flt(suggested_qty) <= 0:
		return None
	return flt(approved_qty - suggested_qty, 3)


def execution_gap(produced_qty, approved_qty):
	"""Return produced - approved; None until the plan is submitted."""
	if approved_qty is None:
		return None
	return flt(produced_qty - approved_qty, 3)


def with_total_row(rows):
	"""Append the totals row; an empty report stays empty."""
	if not rows:
		return rows
	return rows + [build_total_row(rows)]


def build_total_row(rows):
	"""Return the totals row.

	Suggested and produced are summed over every row. Approved, planner override and
	execution gap are summed over submitted rows only, matching their blank cells, so a
	draft row adds nothing and an all-draft report leaves them blank.
	"""
	totals = {"status": _("Total")}
	for field in ("suggested_qty", "produced_qty"):
		totals[field] = flt(sum(flt(row[field]) for row in rows), 3)
	for field in ("approved_qty", "planner_override", "execution_gap"):
		values = [row[field] for row in rows if row[field] is not None]
		totals[field] = flt(sum(values), 3) if values else None
	return totals


def sort_rows(rows):
	return sorted(
		rows,
		key=lambda row: (str(row["date"]), row["department"], row["block_sequence"], row["item_code"]),
	)
