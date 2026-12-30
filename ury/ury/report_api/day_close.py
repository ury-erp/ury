import frappe
from frappe.utils import add_days, getdate

from ury.ury.report_api.utils import require_manager


@frappe.whitelist(methods=["GET"])
def get_close_day_checklist(branch, service_date):
	"""Close-day blocker checklist for a single branch/service date.

	Assembles four independently-sourced signals that already exist
	elsewhere in the schema -- this endpoint does no new bookkeeping of
	its own, it just reads and packages what's already there:

	  - open_tables: URY Table.occupied for the branch (same source as
	    ury_dashboard.get_dashboard_stats' "active_tables").
	  - unposted_production: the branch's Work Orders created up to the
	    end of the service date and still open (see
	    _count_open_work_orders).
	  - closing_counts_done: whether a submitted POS Closing Entry exists
	    for this branch's POS Profile(s) on this date (POS Profile has a
	    `branch` custom field, used the same way in
	    ury/doctype/sub_pos_closing/sub_pos_closing.py and
	    ury/api/ury_kot_validation.py).
	  - wastage_unsigned: count of URY Wastage records still in
	    Draft or Approved (not yet Submitted/Rejected) for this branch.

	Each item reports a boolean `blocking` the frontend can render as a
	checklist state; nothing here infers or enforces an actual close-day
	workflow gate -- that judgment call is left to the manager reading
	the checklist.
	"""
	require_manager()

	if not branch:
		frappe.throw("branch is required")
	if not service_date:
		frappe.throw("service_date is required")

	service_date = getdate(service_date)

	open_tables = frappe.db.count("URY Table", {"branch": branch, "occupied": 1})

	unposted_production = _count_open_work_orders(branch, service_date)

	pos_profiles = frappe.get_all("POS Profile", filters={"branch": branch}, pluck="name")
	closing_counts_done = False
	if pos_profiles:
		closing_counts_done = bool(
			frappe.db.count(
				"POS Closing Entry",
				{
					"pos_profile": ["in", pos_profiles],
					"posting_date": service_date,
					"docstatus": 1,
				},
			)
		)

	wastage_unsigned = frappe.db.count(
		"URY Wastage",
		{"branch": branch, "status": ["in", ["Draft", "Approved"]]},
	)

	fulfilment_rows = frappe.get_all(
		"URY Fulfilment Record",
		filters={
			"branch": branch,
			"company": frappe.db.get_value("Branch", branch, "company"),
			"fulfilled_at": ["between", [service_date, add_days(service_date, 1)]],
		},
		fields=["name", "posted_to_erpnext", "posting_reference"],
	)
	unposted_fulfilment = [row for row in fulfilment_rows if not row.get("posted_to_erpnext") or not row.get("posting_reference")]

	posting_intents = frappe.get_all(
		"URY Fulfilment Posting Intent",
		filters={
			"branch": branch,
			"company": frappe.db.get_value("Branch", branch, "company"),
			"ready_at": ["between", [service_date, add_days(service_date, 1)]],
			"status": ["in", ["PENDING", "POSTING", "FAILED"]],
		},
		fields=["name", "status"],
	)
	stale_reservations = frappe.get_all(
		"URY Stock Reservation",
		filters={
			"branch": branch,
			"company": frappe.db.get_value("Branch", branch, "company"),
			"creation": ["<", add_days(service_date, 1)],
			"status": "Reserved",
		},
		fields=["name"],
	)

	items = [
		{
			"key": "open_tables",
			"label": "Open tables",
			"count": open_tables,
			"blocking": open_tables > 0,
		},
		{
			"key": "unposted_production",
			"label": "Unposted production (Work Orders)",
			"count": unposted_production,
			"blocking": unposted_production > 0,
		},
		{
			"key": "closing_counts",
			"label": "Closing counts",
			"count": 0 if closing_counts_done else 1,
			"blocking": not closing_counts_done,
		},
		{
			"key": "wastage_signoff",
			"label": "Wastage sign-off",
			"count": wastage_unsigned,
			"blocking": wastage_unsigned > 0,
		},
		{
			"key": "fulfilment_posting",
			"label": "Fulfilment stock posting",
			"count": len(unposted_fulfilment) + len(posting_intents),
			"blocking": bool(unposted_fulfilment or posting_intents),
			"scope_note": "V3 fulfilment records or posting intents without submitted ERPNext posting evidence",
		},
		{
			"key": "stale_reservations",
			"label": "Stale stock reservations",
			"count": len(stale_reservations),
			"blocking": bool(stale_reservations),
			"scope_note": "Reserved rows created before the close date require reconciliation or expiry",
		},
	]

	return {
		"branch": branch,
		"service_date": str(service_date),
		"items": items,
		"has_pos_profile": bool(pos_profiles),
	}


def _count_open_work_orders(branch, service_date):
	"""The branch's Work Orders created up to the end of the service date and still open.

	Work Order has no `branch` field. Its finished goods go to a production
	department's warehouse, and the department has the branch. Disabled
	departments count too: their open Work Orders still need closing.
	"""
	warehouses = frappe.get_all(
		"URY Production Department", filters={"branch": branch}, pluck="department_warehouse"
	)
	if not warehouses:
		return 0

	return frappe.db.count(
		"Work Order",
		{
			"docstatus": 1,
			"status": ["not in", ["Completed", "Stopped", "Closed", "Cancelled"]],
			"fg_warehouse": ["in", warehouses],
			"creation": ["<", add_days(service_date, 1)],
		},
	)
