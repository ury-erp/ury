# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Record wastage and stock corrections for one production department.

Backs the Wastage and Stock Correction pages. The browser sends a department and
its items; branch, company, warehouse and cost center always come from the URY
Production Department. Saving goes through the normal documents, so Desk and
these pages share the same calculations, permissions and department rules
(``ury.ury.utils.department_scope``).
"""

from __future__ import annotations

import math

import frappe
from erpnext.stock.utils import get_stock_balance
from frappe import _
from frappe.query_builder.functions import Count, Sum
from frappe.utils import cint, flt, get_datetime, now_datetime

from ury.ury.api.ury_wastage import REASON_CATEGORIES, WASTAGE_DOCTYPE, append_audit
from ury.ury.doctype.ury_wastage.ury_wastage import get_item_valuation_rate
from ury.ury.utils.department_scope import (
	DEPARTMENT_DOCTYPE,
	assert_managed_department,
	get_managed_departments,
	is_department_restricted,
)

CORRECTION_DOCTYPE = "Stock Correction"
MANUAL_SOURCE = "Physical Audit"


@frappe.whitelist(methods=["GET"])
def get_departments(branch: str | None = None):
	"""Departments the user may record stock for, and what they may do there.

	``restricted`` marks a department head. ``permissions`` lets the pages hide
	actions the user's roles do not allow.
	"""
	_require_any_read()
	filters = {"enabled": 1}
	if branch:
		filters["branch"] = branch
	managed = get_managed_departments(branch=branch)
	if managed is not None:
		filters["name"] = ["in", managed]
	departments = []
	if managed is None or managed:
		departments = frappe.get_all(
			DEPARTMENT_DOCTYPE,
			filters=filters,
			fields=["name", "department_name", "branch", "company", "department_warehouse as warehouse"],
			order_by="department_name",
		)
	return {
		"restricted": is_department_restricted(),
		"departments": departments,
		"permissions": {
			doctype: {ptype: bool(frappe.has_permission(doctype, ptype)) for ptype in ("create", "submit", "cancel")}
			for doctype in (WASTAGE_DOCTYPE, CORRECTION_DOCTYPE)
		},
	}


@frappe.whitelist(methods=["GET"])
def get_department_items(department: str, posting_date: str | None = None, posting_time: str | None = None):
	"""Every enabled stock item kept in the department's warehouse, zero stock included.

	With a posting date, quantity and rate are as of that moment, matching what a
	back-dated Stock Correction compares the count with. Without one, items made
	from a BOM also carry ``wastage_rate``, the BOM cost URY Wastage values them at.
	"""
	_require_any_read()
	warehouse = _get_department(department).department_warehouse
	bin_table = frappe.qb.DocType("Bin")
	item = frappe.qb.DocType("Item")
	items = (
		_warehouse_items(warehouse)
		.select(
			item.name.as_("item_code"),
			item.item_name,
			item.item_group,
			item.stock_uom.as_("uom"),
			bin_table.actual_qty.as_("current_qty"),
			bin_table.valuation_rate,
			(item.has_batch_no | item.has_serial_no).as_("is_tracked"),
		)
		.orderby(item.item_name)
		.run(as_dict=True)
	)
	if posting_date:
		posting = _get_posting_datetime(posting_date, posting_time)
		for row in items:
			row.current_qty, row.valuation_rate = get_stock_balance(
				row.item_code, warehouse, posting.date(), posting.time(), with_valuation_rate=True
			)
		return items

	made_items = set(
		frappe.get_all(
			"BOM",
			filters={"is_active": 1, "item": ["in", [row.item_code for row in items]]},
			pluck="item",
			distinct=True,
		)
	)
	for row in items:
		if row.item_code in made_items:
			row.wastage_rate = get_item_valuation_rate(row.item_code, warehouse)
	return items


@frappe.whitelist(methods=["POST"])
def save_wastage(
	department: str,
	items: str | list,
	reason_category: str,
	reason_notes: str | None = None,
	name: str | None = None,
	submit: int = 0,
):
	"""Create or update a draft wastage, and submit it when ``submit`` is set."""
	if reason_category not in REASON_CATEGORIES:
		frappe.throw(_("Select a wastage reason."), title=_("Reason Required"))
	department_row = _get_department(department)
	rows = _validated_items(items, department_row.department_warehouse, allow_zero=False)

	doc = _get_draft(WASTAGE_DOCTYPE, name)
	if name and (doc.wastage_source != MANUAL_SOURCE or doc.issue_authorization):
		frappe.throw(_("Wastage {0} was created by another process and cannot be edited here.").format(name))
	doc.update(
		{
			"branch": department_row.branch,
			"company": department_row.company,
			"department": department,
			"warehouse": department_row.department_warehouse,
			"wastage_source": MANUAL_SOURCE,
			"reason_category": reason_category,
			"reason_notes": reason_notes,
		}
	)
	doc.set("items", [])
	for row in rows:
		doc.append("items", {"item_code": row.item_code, "qty": row.qty, "uom": row.uom})
	if not name:
		doc.captured_by = frappe.session.user
		doc.captured_on = now_datetime()
	append_audit(doc, "updated" if name else "captured", frappe.session.user, {"items": len(rows)})
	return _save(doc, submit)


@frappe.whitelist(methods=["POST"])
def save_stock_correction(
	department: str,
	items: str | list,
	posting_date: str | None = None,
	posting_time: str | None = None,
	name: str | None = None,
	submit: int = 0,
):
	"""Create or update a draft correction, and submit it when ``submit`` is set.

	Each item's ``qty`` is the counted quantity. Without a posting date and time
	the correction is posted as of now.
	"""
	department_row = _get_department(department)
	rows = _validated_items(items, department_row.department_warehouse, allow_zero=True)

	doc = _get_draft(CORRECTION_DOCTYPE, name)
	doc.update(
		{
			"branch": department_row.branch,
			"company": department_row.company,
			"department": department,
			"set_warehouse": department_row.department_warehouse,
			"cost_center": department_row.cost_center,
			"period_end_date": now_datetime(),
		}
	)
	_set_posting_datetime(doc, posting_date, posting_time)
	doc.set("items", [])
	for row in rows:
		doc.append(
			"items",
			{
				"item_code": row.item_code,
				"warehouse": department_row.department_warehouse,
				"qty": row.qty,
			},
		)
	return _save(doc, submit)


@frappe.whitelist(methods=["POST"])
def cancel_entry(doctype: str, name: str):
	"""Cancel a submitted wastage or correction and reverse its stock."""
	if doctype not in (WASTAGE_DOCTYPE, CORRECTION_DOCTYPE):
		frappe.throw(_("Only wastage and stock corrections can be cancelled here."), frappe.PermissionError)
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("cancel")
	doc.cancel()
	return _summary(doc)


@frappe.whitelist(methods=["GET"])
def list_stock_corrections(
	branch: str,
	department: str | None = None,
	from_date: str | None = None,
	to_date: str | None = None,
):
	"""Corrections of one branch, newest first, limited to a head's own departments."""
	if not branch:
		frappe.throw(_("Branch is required"))
	frappe.has_permission(CORRECTION_DOCTYPE, "read", throw=True)

	correction = frappe.qb.DocType(CORRECTION_DOCTYPE)
	item = frappe.qb.DocType("Stock Correction Item")
	query = (
		frappe.qb.from_(correction)
		.left_join(item)
		.on((item.parent == correction.name) & (item.parenttype == CORRECTION_DOCTYPE))
		.select(
			correction.name,
			correction.department,
			correction.branch,
			correction.set_warehouse.as_("warehouse"),
			correction.posting_date,
			correction.status,
			correction.docstatus,
			correction.owner,
			Count(item.name).as_("item_count"),
			Sum(item.amount_difference).as_("amount_difference"),
		)
		.where(correction.branch == branch)
		.groupby(correction.name)
		.orderby(correction.creation, order=frappe.qb.desc)
	)
	if department:
		if is_department_restricted():
			assert_managed_department(department)
		query = query.where(correction.department == department)
	elif is_department_restricted():
		managed = get_managed_departments(branch=branch)
		if not managed:
			return []
		query = query.where(correction.department.isin(managed))
	if from_date:
		query = query.where(correction.posting_date >= from_date)
	if to_date:
		query = query.where(correction.posting_date <= to_date)
	return query.run(as_dict=True)


def _require_any_read():
	if not (
		frappe.has_permission(WASTAGE_DOCTYPE, "read") or frappe.has_permission(CORRECTION_DOCTYPE, "read")
	):
		frappe.throw(_("You are not permitted to view department stock."), frappe.PermissionError)


def _get_department(department):
	assert_managed_department(department)
	row = frappe.db.get_value(
		DEPARTMENT_DOCTYPE,
		{"name": department, "enabled": 1},
		["name", "branch", "company", "department_warehouse", "cost_center"],
		as_dict=True,
	)
	if not row:
		frappe.throw(_("Production Department {0} does not exist or is disabled.").format(department))
	return row


def _warehouse_items(warehouse):
	bin_table = frappe.qb.DocType("Bin")
	item = frappe.qb.DocType("Item")
	return (
		frappe.qb.from_(bin_table)
		.inner_join(item)
		.on(item.name == bin_table.item_code)
		.where(bin_table.warehouse == warehouse)
		.where(item.disabled == 0)
		.where(item.is_stock_item == 1)
	)


def _validated_items(items, warehouse, allow_zero):
	"""Return the rows with their stock UOM, or stop with the first problem found."""
	rows = frappe.parse_json(items)
	if not isinstance(rows, list) or not rows:
		frappe.throw(_("Add at least one item."), title=_("No Items"))

	item = frappe.qb.DocType("Item")
	known = {
		row.name: row
		for row in _warehouse_items(warehouse)
		.select(item.name, item.stock_uom, item.has_batch_no, item.has_serial_no)
		.run(as_dict=True)
	}
	validated = []
	seen = set()
	for row in rows:
		item_code = row.get("item_code") if isinstance(row, dict) else None
		if not isinstance(item_code, str) or item_code not in known:
			frappe.throw(
				_("Item {0} is not kept in warehouse {1}.").format(
					frappe.bold(frappe.utils.escape_html(str(item_code))), frappe.bold(warehouse)
				),
				title=_("Item Not In Department"),
			)
		if item_code in seen:
			frappe.throw(_("Item {0} is entered twice.").format(frappe.bold(item_code)), title=_("Duplicate Item"))
		seen.add(item_code)
		if known[item_code].has_batch_no or known[item_code].has_serial_no:
			frappe.throw(
				_("Item {0} is tracked by batch or serial number. Record it in Desk.").format(frappe.bold(item_code)),
				title=_("Batch Or Serial Item"),
			)
		validated.append(
			frappe._dict(
				item_code=item_code,
				qty=_quantity(row.get("qty"), item_code, allow_zero),
				uom=known[item_code].stock_uom,
			)
		)
	return validated


def _quantity(value, item_code, allow_zero):
	# A blank count must not be read as zero, which would empty the item's stock.
	is_number = isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)
	if not is_number or value < 0 or (value == 0 and not allow_zero):
		frappe.throw(
			_("Enter a quantity of zero or more for item {0}.").format(frappe.bold(item_code))
			if allow_zero
			else _("Enter a quantity above zero for item {0}.").format(frappe.bold(item_code)),
			title=_("Invalid Quantity"),
		)
	return flt(value)


def _get_draft(doctype, name):
	if not name:
		return frappe.new_doc(doctype)
	doc = frappe.get_doc(doctype, name)
	doc.check_permission("write")
	if doc.docstatus != 0 or doc.get("status") not in (None, "", "Draft"):
		frappe.throw(_("{0} {1} is no longer a draft.").format(_(doctype), frappe.bold(name)))
	return doc


def _set_posting_datetime(doc, posting_date, posting_time):
	if not posting_date:
		doc.edit_posting_date = 0
		now = now_datetime()
		doc.posting_date, doc.posting_time = now.date(), now.time()
		return
	posting = _get_posting_datetime(posting_date, posting_time)
	doc.edit_posting_date = 1
	doc.posting_date, doc.posting_time = posting.date(), posting.time()


def _get_posting_datetime(posting_date, posting_time):
	posting = get_datetime(f"{posting_date} {posting_time or '00:00:00'}")
	if posting > now_datetime():
		frappe.throw(_("The posting date and time cannot be in the future."), title=_("Invalid Posting Date"))
	return posting


def _save(doc, submit):
	doc.save()
	if cint(submit):
		doc.submit()
		doc.reload()
	return _summary(doc)


def _summary(doc):
	return {"name": doc.name, "status": doc.status, "docstatus": doc.docstatus}
