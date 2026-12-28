# Copyright (c) 2026, Tridz Technologies and contributors
# For license information, please see license.txt

"""Planned sales (URY Sales Plan) against actual POS sales, per date and item.

With by_block, planned quantity is split by the block demand of the sales
plan's Production Plans, and actual lines are bucketed by the block window of
their posting_time within the item's department.

Actual sales are every submitted POS Invoice of the branch and date range. A
return is a submitted POS Invoice with is_return set and nets against its sale
through a negative qty. The original invoice is not filtered by its status,
because a return changes it to "Credit Note Issued" while it stays submitted;
a status filter would drop it and lose the sale. Only POS Invoice is read,
never Sales Invoice: a consolidated POS Invoice gets a Sales Invoice, and
reading both would count the same sale twice.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, get_time

from ury.ury.api.ury_production_blocks import block_windows, get_department_blocks

SALES_PLAN = "URY Sales Plan"
SALES_PLAN_ITEM = "URY Sales Plan Item"
POS_INVOICE = "POS Invoice"
POS_INVOICE_ITEM = "POS Invoice Item"
PRODUCTION_PLAN = "Production Plan"
PRODUCTION_PLAN_ITEM = "Production Plan Item"
ITEM_CONFIG = "URY Item Production Configuration"

# Quantity columns summed into the totals row. Text and percentage columns are not summed.
TOTAL_FIELDS = ("planned_qty", "actual_qty", "variance")


def execute(filters=None):
	filters = frappe._dict(filters or {})
	return get_columns(cint(filters.by_block)), with_total_row(get_data(filters))


def get_columns(by_block=False):
	columns = [
		{"label": _("Date"), "fieldname": "date", "fieldtype": "Date", "width": 100},
		{"label": _("Item"), "fieldname": "item_code", "fieldtype": "Link", "options": "Item", "width": 130},
		{"label": _("Item Name"), "fieldname": "item_name", "fieldtype": "Data", "width": 160},
		{"label": _("Department"), "fieldname": "department", "fieldtype": "Link", "options": "URY Production Department", "width": 140},
	]
	if by_block:
		columns.append({"label": _("Block"), "fieldname": "block", "fieldtype": "Link", "options": "URY Production Block", "width": 150})
	columns += [
		{"label": _("Planned Qty"), "fieldname": "planned_qty", "fieldtype": "Float", "precision": 3, "width": 110},
		{"label": _("Actual Qty"), "fieldname": "actual_qty", "fieldtype": "Float", "precision": 3, "width": 110},
		{"label": _("Variance"), "fieldname": "variance", "fieldtype": "Float", "precision": 3, "width": 110},
		{"label": _("Variance %"), "fieldname": "variance_pct", "fieldtype": "Percent", "width": 100},
	]
	return columns


def get_data(filters):
	by_block = cint(filters.by_block)
	plan_lines = get_plan_lines(filters)
	sold_lines = get_sold_lines(filters)
	departments = get_item_departments(filters, plan_lines)
	windows = get_windows_by_department(departments, sold_lines) if by_block else {}
	block_demand = group_block_demand(get_block_demand_rows(plan_lines)) if by_block else {}

	planned = planned_by_key(plan_lines, block_demand)
	actual = actual_by_key(sold_lines, departments, windows)
	item_names = get_item_names({line.item_code for line in plan_lines + sold_lines})
	return build_rows(planned, actual, departments, item_names, filters.department)


# Database access

def get_plan_lines(filters):
	"""Return submitted Sales Plan Item rows for the branch and date range."""
	SP = frappe.qb.DocType(SALES_PLAN)
	SPI = frappe.qb.DocType(SALES_PLAN_ITEM)
	query = (
		frappe.qb.from_(SPI)
		.inner_join(SP)
		.on(SP.name == SPI.parent)
		.select(SP.name.as_("sales_plan"), SP.plan_date, SPI.item_code, SPI.qty, SPI.department)
		.where(SP.docstatus == 1)
		.where(SP.status != "Superseded/Cancelled")
		.where(SP.company == filters.company)
		.where(SP.branch == filters.branch)
		.where(SP.plan_date.between(filters.from_date, filters.to_date))
	)
	if filters.item_code:
		query = query.where(SPI.item_code == filters.item_code)
	return query.run(as_dict=True)


def get_sold_lines(filters):
	"""Return POS Invoice Item rows of submitted POS Invoices in the branch and date range.

	Filtering on docstatus = 1 (not on status) keeps invoices that a return moved to
	"Credit Note Issued", and drops drafts (0) and cancelled invoices (2). Returns
	keep their is_return flag and count negative in actual_by_key.
	"""
	PI = frappe.qb.DocType(POS_INVOICE)
	PII = frappe.qb.DocType(POS_INVOICE_ITEM)
	query = (
		frappe.qb.from_(PII)
		.inner_join(PI)
		.on(PI.name == PII.parent)
		.select(PI.posting_date, PI.posting_time, PI.is_return, PII.item_code, PII.qty)
		.where(PI.docstatus == 1)
		.where(PI.company == filters.company)
		.where(PI.branch == filters.branch)
		.where(PI.posting_date.between(filters.from_date, filters.to_date))
	)
	if filters.item_code:
		query = query.where(PII.item_code == filters.item_code)
	return query.run(as_dict=True)


def get_block_demand_rows(plan_lines):
	"""Return block demand rows of the Production Plans created from the sales plans."""
	sales_plans = {line.sales_plan for line in plan_lines}
	item_codes = {line.item_code for line in plan_lines}
	if not sales_plans or not item_codes:
		return []

	PP = frappe.qb.DocType(PRODUCTION_PLAN)
	PPI = frappe.qb.DocType(PRODUCTION_PLAN_ITEM)
	return (
		frappe.qb.from_(PPI)
		.inner_join(PP)
		.on(PP.name == PPI.parent)
		.select(
			PP.custom_ury_sales_plan.as_("sales_plan"),
			PP.custom_ury_production_block.as_("block"),
			PPI.item_code,
			PPI.custom_ury_block_demand.as_("demand"),
		)
		.where(PP.docstatus != 2)
		.where(PP.custom_ury_sales_plan.isin(list(sales_plans)))
		.where(PPI.item_code.isin(list(item_codes)))
	).run(as_dict=True)


def get_item_departments(filters, plan_lines):
	"""Return {item_code: department}; planned departments win over item configuration."""
	config_filters = {"branch": filters.branch, "active": 1}
	if filters.item_code:
		config_filters["item"] = filters.item_code
	configs = frappe.get_all(ITEM_CONFIG, filters=config_filters, fields=["item", "department"])

	departments = {row.item: row.department for row in configs if row.department}
	departments.update({line.item_code: line.department for line in plan_lines if line.department})
	return departments


def get_windows_by_department(departments, sold_lines):
	"""Return {department: block windows} for departments that sold items map to."""
	sold_departments = {departments.get(line.item_code) for line in sold_lines} - {None, ""}
	return {dept: block_windows(get_department_blocks(dept)) for dept in sold_departments}


def get_item_names(item_codes):
	if not item_codes:
		return {}
	rows = frappe.get_all("Item", filters={"name": ["in", list(item_codes)]}, fields=["name", "item_name"])
	return {row.name: row.item_name for row in rows}


# Pure helpers

def group_block_demand(rows):
	"""Return {(sales_plan, item_code): {block: demand qty}}."""
	grouped = {}
	for row in rows:
		blocks = grouped.setdefault((row.sales_plan, row.item_code), {})
		add_to(blocks, row.block or "", row.demand)
	return grouped


def total_plan_lines(plan_lines):
	"""Return {(sales_plan, date, item_code): qty} so block shares are not double counted."""
	totals = {}
	for line in plan_lines:
		add_to(totals, (line.sales_plan, str(line.plan_date), line.item_code), line.qty)
	return totals


def planned_by_key(plan_lines, block_demand):
	"""Return {(date, item_code, block): planned qty}.

	An item without block demand keeps its whole planned qty on an empty block.
	"""
	planned = {}
	for (sales_plan, plan_date, item_code), qty in total_plan_lines(plan_lines).items():
		shares = block_demand.get((sales_plan, item_code)) or {"": qty}
		for block, block_qty in shares.items():
			add_to(planned, (plan_date, item_code, block), block_qty)
	return planned


def actual_by_key(sold_lines, departments, windows):
	"""Return {(date, item_code, block): signed sold qty}; returns are negative."""
	actual = {}
	for line in sold_lines:
		dept_windows = windows.get(departments.get(line.item_code), [])
		block = block_for_minute(dept_windows, minute_of(line.posting_time))
		key = (str(line.posting_date), line.item_code, block)
		add_to(actual, key, signed_qty(line.qty, line.is_return))
	return actual


def build_rows(planned, actual, departments, item_names, department=None):
	rows = []
	for key in sorted(set(planned) | set(actual)):
		date, item_code, block = key
		dept = departments.get(item_code) or ""
		if department and dept != department:
			continue

		planned_qty = flt(planned.get(key))
		actual_qty = flt(actual.get(key))
		if not planned_qty and not actual_qty:
			# Neither planned nor net sold (e.g. a sale fully returned): no signal.
			continue
		variance, variance_pct = variance_of(planned_qty, actual_qty)
		rows.append({
			"date": date,
			"item_code": item_code,
			"item_name": item_names.get(item_code, ""),
			"department": dept,
			"block": block,
			"planned_qty": planned_qty,
			"actual_qty": actual_qty,
			"variance": variance,
			"variance_pct": variance_pct,
		})
	return rows


def with_total_row(rows):
	"""Append the totals row; an empty report stays empty."""
	if not rows:
		return rows
	return rows + [build_total_row(rows)]


def build_total_row(rows):
	"""Return the totals row. Quantities are summed; variance % is recomputed from the totals."""
	totals = {field: flt(sum(flt(row[field]) for row in rows), 3) for field in TOTAL_FIELDS}
	_variance, variance_pct = variance_of(totals["planned_qty"], totals["actual_qty"])
	return {"item_name": _("Total"), **totals, "variance_pct": variance_pct}


def variance_of(planned_qty, actual_qty):
	"""Return (actual - planned, percent of planned); percent is None when nothing was planned."""
	variance = flt(actual_qty - planned_qty, 3)
	if not planned_qty:
		return variance, None
	return variance, flt(variance / planned_qty * 100, 2)


def block_for_minute(windows, minute):
	"""Return the block whose window holds the minute of day, or "" when none does."""
	if minute is None:
		return ""
	for name, start, end in windows:
		if start <= minute < end:
			return name
	return ""


def minute_of(posting_time):
	if not posting_time:
		return None
	value = get_time(posting_time)
	return value.hour * 60 + value.minute


def signed_qty(qty, is_return):
	return -abs(flt(qty)) if cint(is_return) else flt(qty)


def add_to(totals, key, qty):
	totals[key] = totals.get(key, 0.0) + flt(qty)
