import frappe

from ury.ury.api.ury_production_settings import DEFAULT_FORECAST_WEEKS


def execute():
	"""Seed URY Production Settings with the default Sales Plan forecast weeks.

	Default is 1, 2 and 3 weeks ago at 50%, 30% and 20%. Sites that already
	have rows keep them.
	"""
	frappe.reload_doc("ury", "doctype", "ury_sales_forecast_week")
	frappe.reload_doc("ury", "doctype", "ury_production_settings")

	doc = frappe.get_single("URY Production Settings")
	if doc.get("sales_forecast_weeks"):
		return

	for weeks_ago, weight in DEFAULT_FORECAST_WEEKS:
		doc.append("sales_forecast_weeks", {"weeks_ago": weeks_ago, "weight": weight})
	doc.save(ignore_permissions=True)
