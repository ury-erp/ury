import frappe


def execute():
	"""A written-off URY Wastage is now "Submitted", not "Authorized"."""
	frappe.db.set_value(
		"URY Wastage", {"status": "Authorized"}, "status", "Submitted", update_modified=False
	)
