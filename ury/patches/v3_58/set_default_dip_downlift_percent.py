import frappe


def execute():
	"""Set the Low Sales Day Reduction default (20%) on sites where it was never set."""
	frappe.reload_doc("ury", "doctype", "ury_production_settings")
	current = frappe.db.get_single_value("URY Production Settings", "dip_downlift_percent")
	if current is None or current == "":
		frappe.db.set_single_value("URY Production Settings", "dip_downlift_percent", 20)
