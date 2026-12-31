import frappe

FIELD = "custom_ury_enable_purchase_approval"


def execute():
	"""Turn off purchase total approval. Its settings are hidden on Branch, so nobody could switch it off."""
	if frappe.db.has_column("Branch", FIELD):
		frappe.db.set_value("Branch", {FIELD: 1}, FIELD, 0, update_modified=False)
