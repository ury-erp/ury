import frappe
from frappe.utils import format_datetime, now_datetime
from datetime import date, datetime, timedelta

from ury.ury.telegram_alert import broadcast_telegram_alert


def check_pos_openings():
	if not frappe.db.has_column("POS Opening Entry", "custom_notified"):
		return
	pos_profiles = frappe.get_all("POS Profile", filters={"disabled": 0}, fields=["name", "branch"])
	for pos_profile in pos_profiles:
		open_pos_profiles = frappe.get_all(
			"POS Opening Entry",
			filters={
				"docstatus": 1,
				"status": "Open",
				"pos_profile": pos_profile.name,
				"custom_notified": 0,
				"posting_date": ["<", date.today()],
			},
			fields=["name", "pos_profile", "status", "branch", "period_start_date"],
		)
		if open_pos_profiles:
			telegram_message = "The following PoS is currently open:\n\n"
			for open_pos_profile in open_pos_profiles:
				opened_time = format_datetime(open_pos_profile.period_start_date)
				telegram_message += (
					f"Branch: *{open_pos_profile.branch}* \n"
					f"POS Profile: *{open_pos_profile.pos_profile}*\n"
					f"Opened Time: *{opened_time}*\n\n"
				)
				frappe.db.set_value(
					"POS Opening Entry", open_pos_profile.name, "custom_notified", 1, update_modified=False
				)
			broadcast_telegram_alert(
				telegram_message,
				check_field="enable_pending_pos_closing_alert",
				table_field="pos_closing_alert_recipients",
			)


def check_failed_bulk_production():
	failed_docs = frappe.get_all(
		"Bulk Production",
		filters={"status": "Failed", "docstatus": 1, "notified": 0},
		fields=["name", "status", "branch", "warehouse", "posting_date"],
	)
	if failed_docs:
		message = "The following Bulk Productions have failed:\n\n"
		for doc in failed_docs:
			frappe.db.set_value("Bulk Production", doc["name"], "notified", 1, update_modified=False)
			message += (
				f"ID: *{doc['name']}* \n"
				f"Date: *{doc['posting_date']}* \n"
				f"Branch: *{doc['branch']}* \n"
				f"Warehouse: *{doc['warehouse']}* \n\n"
			)
		broadcast_telegram_alert(
			message,
			check_field="enable_failed_bulk_production_alert",
			table_field="bulk_production_alert_recipients",
		)


def check_daily_production():
	today = date.today()
	branch_field = "custom_branch" if frappe.db.has_column("Production Plan", "custom_branch") else "branch"
	branches = frappe.get_all("Branch", fields=["name"])
	p_branches = []
	for branch in branches:
		filters = {
			"posting_date": today,
			branch_field: branch.name,
			"status": ["in", ["Completed", "In Process"]],
		}
		if not frappe.db.exists("Production Plan", filters):
			p_branches.append(branch.name)
	if p_branches:
		message = f"Production Plan not created/completed. \nDate: *{today}*"
		for p_branch in p_branches:
			message += f"\nBranch: *{p_branch}*"
		broadcast_telegram_alert(
			message,
			check_field="enable_pending_production_plan_alert",
			table_field="production_plan_alert_recipients",
		)


def check_failed_stock_correction():
	if not frappe.db.has_column("Stock Correction", "notified"):
		return
	yesterday = (datetime.now() - timedelta(days=1)).date()
	failed_docs = frappe.get_all(
		"Stock Correction",
		filters={"status": "Failed", "notified": 0, "posting_date": yesterday},
		fields=["name", "status", "branch", "set_warehouse", "posting_date"],
	)
	if failed_docs:
		message = f"Stock Correction failures for {yesterday}:\n\n"
		for doc in failed_docs:
			frappe.db.set_value(
				"Stock Correction", doc["name"], "notified", 1, update_modified=False
			)
			message += (
				f"ID: *{doc['name']}*\n"
				f"Date: *{doc['posting_date']}*\n"
				f"Branch: *{doc['branch']}*\n"
				f"Warehouse: *{doc['set_warehouse']}*\n\n"
			)
		broadcast_telegram_alert(message)


def check_failed_daily_p_and_l():
	if not frappe.db.has_column("URY Daily P and L", "custom_notified"):
		return
	yesterday = (datetime.now() - timedelta(days=1)).date()
	failed_docs = frappe.get_all(
		"URY Daily P and L",
		filters={"custom_status": "Failed", "custom_notified": 0, "date": yesterday},
		fields=["name", "custom_status", "branch", "date"],
	)
	if failed_docs:
		message = f"URY Daily P and L failures for {yesterday}:\n\n"
		for doc in failed_docs:
			frappe.db.set_value(
				"URY Daily P and L", doc["name"], "custom_notified", 1, update_modified=False
			)
			message += (
				f"ID: *{doc['name']}*\n" f"Date: *{doc['date']}*\n" f"Branch: *{doc['branch']}*\n\n"
			)
		broadcast_telegram_alert(message)
