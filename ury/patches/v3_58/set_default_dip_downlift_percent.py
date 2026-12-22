import frappe

from ury.ury.api.ury_production_settings import _stored_dip_downlift_percent


def execute():
	"""Set the Low Sales Day Reduction default (20%) on sites where it was never set."""
	frappe.reload_doc("ury", "doctype", "ury_production_settings")
	if _stored_dip_downlift_percent() is None:
		frappe.db.set_single_value("URY Production Settings", "dip_downlift_percent", 20)
