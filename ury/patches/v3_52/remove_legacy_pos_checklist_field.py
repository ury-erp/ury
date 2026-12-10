import frappe

CUSTOM_FIELD = "POS Profile-custom_checklist_items"


def execute():
	# Fixture sync only upserts; removing an entry from fixtures/custom_field.json
	# leaves existing rows in tabCustom Field behind on sites that already synced it.
	if frappe.db.exists("Custom Field", CUSTOM_FIELD):
		frappe.delete_doc("Custom Field", CUSTOM_FIELD, force=True, ignore_permissions=True)

	frappe.db.delete(
		"Property Setter",
		{"doc_type": "POS Profile", "field_name": "custom_checklist_items"},
	)
	frappe.clear_cache(doctype="POS Profile")
