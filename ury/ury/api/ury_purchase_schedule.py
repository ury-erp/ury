# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Interval purchasing cycle: due checks, draft Material Request creation, MR submit hook.

A cycle creates one DRAFT Purchase Material Request per schedule and cycle date. The user reviews
and submits it; ``on_material_request_submit`` then queues the draft Purchase Orders (grouped by
supplier) and stamps ``last_ordered_date`` on the schedule rows. Calculation lives in
``ury_purchase_projection.build_projection``.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, escape_html, flt, get_link_to_form, getdate, nowdate

from ury.ury.api.ury_purchase_projection import build_projection
from ury.ury.api.ury_supplier_purchase_order import enqueue_draft_purchase_orders_for_material_requests

SCHEDULE = "URY Purchase Schedule"
SCHEDULE_ITEM = "URY Purchase Schedule Item"
NOTIFY_ROLE = "Purchase Manager"
SKIPPED_COMMENT_PREFIX = "URY purchase cycle: items not requested"


# --- due checks ---------------------------------------------------------------


def _row_due_date(schedule, row):
	"""Date a Fixed Days row becomes due again (None when never ordered)."""
	last = row.get("last_ordered_date")
	if not last:
		return None
	return add_days(getdate(last), cint(schedule.interval_days_for(row)))


def _row_due(schedule, row, today):
	due_date = _row_due_date(schedule, row)
	return due_date is None or getdate(today) >= getdate(due_date)


def is_schedule_due(schedule, today):
	"""Weekly: today is the schedule weekday and enough weeks passed since the last cycle.
	Fixed Days: any row is due."""
	today = getdate(today)
	if schedule.schedule_type == "Fixed Days":
		return any(_row_due(schedule, row, today) for row in schedule.get("items") or [])

	if today.strftime("%A") != schedule.weekday:
		return False
	last = schedule.get("last_cycle_date")
	if not last:
		return True
	return (today - getdate(last)).days >= 7 * max(cint(schedule.repeat_every_weeks), 1)


def _draft_item_codes(schedule_name):
	"""Item codes already on a draft Material Request of this schedule."""
	MR = frappe.qb.DocType("Material Request")
	MRItem = frappe.qb.DocType("Material Request Item")
	rows = (
		frappe.qb.from_(MRItem)
		.inner_join(MR)
		.on(MR.name == MRItem.parent)
		.select(MRItem.item_code)
		.where(MR.docstatus == 0)
		.where(MR.custom_ury_purchase_schedule == schedule_name)
		.distinct()
	).run(as_dict=True)
	return {row["item_code"] for row in rows}


def _exclude_draft_items(schedule, rows):
	if not rows:
		return []
	on_draft = _draft_item_codes(schedule.name)
	return [row for row in rows if row.item_code not in on_draft]


def due_rows(schedule, today):
	"""Schedule rows to include in a cycle on `today`, without items already on a draft MR."""
	rows = list(schedule.get("items") or [])
	if schedule.schedule_type == "Fixed Days":
		rows = [row for row in rows if _row_due(schedule, row, today)]
	return _exclude_draft_items(schedule, rows)


def compute_next_cycle_date(schedule, today):
	"""Next date the schedule is due (display only); None when there is nothing to schedule."""
	today = getdate(today)
	if schedule.schedule_type == "Fixed Days":
		dates = [_row_due_date(schedule, row) or today for row in schedule.get("items") or []]
		return max(min(getdate(d) for d in dates), today) if dates else None

	earliest = today
	last = schedule.get("last_cycle_date")
	if last:
		earliest = max(today, add_days(getdate(last), 7 * max(cint(schedule.repeat_every_weeks), 1)))
	weekdays = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
	if schedule.weekday not in weekdays:
		return None
	offset = (weekdays.index(schedule.weekday) - earliest.weekday()) % 7
	return add_days(earliest, offset)


# --- cycle creation -----------------------------------------------------------


@frappe.whitelist()
def create_purchase_cycle(schedule, cycle_date=None):
	"""Manual run. Same guards as the scheduler: the schedule must be enabled and
	`cycle_date` must be a due date; rows are the due rows minus items already on a draft MR."""
	frappe.has_permission("Material Request", "create", throw=True)
	frappe.has_permission(SCHEDULE, "read", doc=schedule, throw=True)

	schedule_doc = frappe.get_doc(SCHEDULE, schedule)
	cycle_date = getdate(cycle_date or nowdate())
	if not schedule_doc.enabled:
		frappe.throw(
			_("{0} is disabled. Enable it before creating a purchase request.").format(schedule_doc.name),
			title=_("Schedule Disabled"),
		)

	# A repeat click returns the request this cycle already made, even though its items
	# are no longer due, so this check runs before the due check.
	existing = _existing_cycle_material_request(schedule_doc.name, cycle_date)
	if existing:
		return {"material_request": existing, "skipped": [], "existing": True}

	if not is_schedule_due(schedule_doc, cycle_date):
		next_date = compute_next_cycle_date(schedule_doc, cycle_date)
		message = _("{0} is not due on {1}.").format(schedule_doc.name, cycle_date)
		if next_date:
			message += " " + _("Next due date: {0}.").format(next_date)
		frappe.throw(message, title=_("Not Due"))

	return _create_cycle(schedule_doc, cycle_date, due_rows(schedule_doc, cycle_date))


def _existing_cycle_material_request(schedule_name, cycle_date):
	return frappe.db.get_value(
		"Material Request",
		{
			"custom_ury_purchase_schedule": schedule_name,
			"custom_ury_cycle_date": cycle_date,
			"docstatus": ("<", 2),
		},
		"name",
	)


def _create_cycle(schedule_doc, cycle_date, rows):
	"""Create the draft Material Request for `rows`. Returns
	``{"material_request": name | None, "skipped": [...], "existing": bool}``."""
	cycle_date = getdate(cycle_date)
	rows = list(rows or [])

	# Row lock serialises concurrent runs (scheduler vs manual) for the duplicate guard.
	frappe.db.get_value(SCHEDULE, schedule_doc.name, "name", for_update=True)

	# The duplicate guard runs before the empty-rows check: the manual run drops items that
	# are already on a draft request, so a second click would otherwise find no rows and
	# return nothing instead of the request this cycle already created.
	existing = _existing_cycle_material_request(schedule_doc.name, cycle_date)
	if existing:
		return {"material_request": existing, "skipped": [], "existing": True}

	if not rows:
		return {"material_request": None, "skipped": [], "existing": False}

	projection = build_projection(schedule_doc, cycle_date, rows)
	today = getdate(nowdate())
	items, skipped = [], []
	for row in projection:  # build_projection returns rows sorted by (item_group, item_code)
		if row.get("blocker") or flt(row.get("suggested_qty")) <= 0:
			skipped.append(
				{
					"item_code": row["item_code"],
					"reason": row.get("blocker") or row.get("reason") or "",
				}
			)
			continue
		items.append(_material_request_item(schedule_doc, row, cycle_date, today))

	mr_name = None
	if items:
		mr = frappe.get_doc(
			{
				"doctype": "Material Request",
				"material_request_type": "Purchase",
				"company": schedule_doc.company,
				"transaction_date": cycle_date,
				"schedule_date": min(item["schedule_date"] for item in items),
				"set_warehouse": schedule_doc.warehouse,
				"custom_ury_purchase_schedule": schedule_doc.name,
				"custom_ury_cycle_date": cycle_date,
				"items": items,
			}
		)
		mr.insert()
		mr_name = mr.name

	if skipped:
		_add_skipped_comment(mr_name, schedule_doc.name, skipped)

	# A cycle that created no request is not a cycle: the stamp would count it as done.
	if mr_name:
		_stamp_schedule_dates(schedule_doc, cycle_date, today)
		_notify_purchase_managers(schedule_doc, mr_name, cycle_date, len(items), len(skipped))
	return {"material_request": mr_name, "skipped": skipped, "existing": False}


def _material_request_item(schedule_doc, row, cycle_date, today):
	schedule_date = max(getdate(add_days(cycle_date, cint(row.get("lead_time_days")))), today)
	return {
		"item_code": row["item_code"],
		"qty": flt(row["suggested_qty"]),
		"uom": row.get("purchase_uom") or row.get("stock_uom"),
		"conversion_factor": flt(row.get("conversion_factor")) or 1.0,
		"warehouse": schedule_doc.warehouse,
		"schedule_date": schedule_date,
		"custom_ury_avg_daily_consumption": flt(row.get("avg_daily_consumption")),
		"custom_ury_coverage_days": cint(row.get("coverage_days")),
		"custom_ury_forecast_qty": flt(row.get("forecast_qty")),
		"custom_ury_buffer_qty": flt(row.get("buffer_qty")),
		"custom_ury_projected_available": flt(row.get("projected_available")),
		"custom_ury_suggested_qty": flt(row["suggested_qty"]),
	}


def _add_skipped_comment(mr_name, schedule_name, skipped):
	lines = "<br>".join(
		f"{escape_html(s['item_code'])}: {escape_html(str(s['reason']))}" for s in skipped
	)
	text = f"{SKIPPED_COMMENT_PREFIX}<br>{lines}"
	try:
		doc = frappe.get_doc("Material Request" if mr_name else SCHEDULE, mr_name or schedule_name)
		doc.add_comment("Comment", text)
	except Exception:
		frappe.log_error(title="URY purchase cycle comment failed", message=frappe.get_traceback())


def _stamp_schedule_dates(schedule_doc, cycle_date, today):
	"""`last_cycle_date` only moves forward; `next_cycle_date` is recomputed."""
	last = schedule_doc.get("last_cycle_date")
	if not last or getdate(last) < cycle_date:
		schedule_doc.last_cycle_date = cycle_date
	next_date = compute_next_cycle_date(schedule_doc, today)
	schedule_doc.next_cycle_date = next_date
	frappe.db.set_value(
		SCHEDULE,
		schedule_doc.name,
		{"last_cycle_date": schedule_doc.last_cycle_date, "next_cycle_date": next_date},
		update_modified=False,
	)


def _purchase_manager_users():
	users = frappe.get_all(
		"Has Role", filters={"role": NOTIFY_ROLE, "parenttype": "User"}, pluck="parent"
	)
	if not users:
		return []
	return frappe.get_all(
		"User", filters={"name": ("in", list(set(users))), "enabled": 1}, pluck="name"
	)


def _notify_purchase_managers(schedule_doc, mr_name, cycle_date, item_count, skipped_count):
	"""Notification Log (Alert) linking the draft MR. Never raises."""
	try:
		subject = _("Purchase request {0} drafted for {1} ({2} items, {3} not requested)").format(
			mr_name, schedule_doc.name, item_count, skipped_count
		)
		html = (
			f"<p>{_('Draft Material Request')} {get_link_to_form('Material Request', mr_name)} "
			f"{_('was created for cycle date')} {cycle_date}. {_('Review the quantities and submit it.')}</p>"
		)
		for user in _purchase_manager_users():
			frappe.get_doc(
				{
					"doctype": "Notification Log",
					"subject": subject,
					"for_user": user,
					"type": "Alert",
					"email_content": html,
					"document_type": "Material Request",
					"document_name": mr_name,
				}
			).insert(ignore_permissions=True)
	except Exception:
		frappe.log_error(title="URY purchase cycle notification failed", message=frappe.get_traceback())


def create_due_purchase_cycles():
	"""Scheduler (daily): one draft Material Request per due schedule."""
	today = getdate(nowdate())
	for name in frappe.get_all(SCHEDULE, filters={"enabled": 1}, pluck="name"):
		try:
			schedule = frappe.get_doc(SCHEDULE, name)
			if not is_schedule_due(schedule, today):
				continue
			rows = due_rows(schedule, today)
			if not rows:
				continue
			_create_cycle(schedule, today, rows)
			frappe.db.commit()
		except Exception:
			frappe.db.rollback()
			frappe.log_error(
				title=f"URY purchase cycle failed: {name}", message=frappe.get_traceback()
			)


# --- Material Request submit --------------------------------------------------


def on_material_request_submit(doc, method=None):
	"""Queue draft POs for a submitted schedule MR and stamp the schedule rows."""
	if not doc.get("custom_ury_purchase_schedule") or doc.get("material_request_type") != "Purchase":
		return

	schedule = frappe.get_doc(SCHEDULE, doc.custom_ury_purchase_schedule)
	supplier_by_item = {row.item_code: row.supplier for row in schedule.get("items") or [] if row.supplier}
	overrides = {
		item.name: supplier_by_item[item.item_code]
		for item in doc.get("items") or []
		if item.item_code in supplier_by_item
	}
	enqueue_draft_purchase_orders_for_material_requests(
		[doc.name], overrides, job_key=doc.name, context={"material_request": doc.name}
	)

	item_codes = list({item.item_code for item in doc.get("items") or []})
	cycle_date = doc.get("custom_ury_cycle_date") or doc.get("transaction_date")
	_update_last_ordered(schedule.name, item_codes, cycle_date)

	for row in schedule.get("items") or []:
		if row.item_code in item_codes:
			row.last_ordered_date = cycle_date
	frappe.db.set_value(
		SCHEDULE,
		schedule.name,
		"next_cycle_date",
		compute_next_cycle_date(schedule, nowdate()),
		update_modified=False,
	)


def _update_last_ordered(schedule_name, item_codes, ordered_date):
	if not item_codes:
		return
	Row = frappe.qb.DocType(SCHEDULE_ITEM)
	(
		frappe.qb.update(Row)
		.set(Row.last_ordered_date, ordered_date)
		.where(Row.parent == schedule_name)
		.where(Row.parenttype == SCHEDULE)
		.where(Row.item_code.isin(item_codes))
	).run()
