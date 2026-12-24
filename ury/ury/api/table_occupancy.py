import frappe
from frappe.utils import cint
from ury.ury.api.realtime import publish_to_branch

TABLE_OCCUPANCY_EVENT = "ury_table_occupancy_updated"
TABLE_OCCUPANCY_FIELDS = [
	"name",
	"occupied",
	"latest_invoice_time",
	"restaurant_room",
	"branch",
	"disabled",
]


def publish_table_occupancy_update(table):
	if not table:
		return

	row = frappe.db.get_value("URY Table", table, TABLE_OCCUPANCY_FIELDS, as_dict=True)
	if not row:
		return

	payload = dict(row)
	payload["occupied"] = cint(payload.get("occupied"))
	payload["disabled"] = cint(payload.get("disabled"))
	if payload.get("latest_invoice_time") is not None:
		payload["latest_invoice_time"] = str(payload["latest_invoice_time"])

	publish_to_branch(row.get("branch"), TABLE_OCCUPANCY_EVENT, payload, after_commit=True)


def publish_table_occupancy_updates(tables):
	for table in dict.fromkeys(table for table in tables if table):
		publish_table_occupancy_update(table)
