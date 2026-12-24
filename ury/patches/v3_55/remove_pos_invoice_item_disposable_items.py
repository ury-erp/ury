import frappe

CUSTOM_FIELD = "POS Invoice Item-disposable_items"


def execute():
	# POS Invoice Item is a child table, and Frappe does not allow a Table field in a child
	# table: while this field exists, saving any other custom field on POS Invoice Item fails
	# with "Child Table POS Invoice Item cannot have a Table field disposable_items".
	# Fixture sync only upserts, so the row has to be removed on sites that already synced it.
	if frappe.db.exists("Custom Field", CUSTOM_FIELD):
		frappe.delete_doc("Custom Field", CUSTOM_FIELD, force=True, ignore_permissions=True)

	frappe.db.delete(
		"Property Setter",
		{"doc_type": "POS Invoice Item", "field_name": "disposable_items"},
	)
	frappe.clear_cache(doctype="POS Invoice Item")
