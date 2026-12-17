import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_field

SOURCE_FIELD = "transfer_role_permissions"
TARGET_FIELD = "role_allowed_for_table_transfer"


def execute():
	"""Give table transfer its own role list on POS Profile.

	Table transfer used to be granted by `transfer_role_permissions`. Copy those
	rows into the new `role_allowed_for_table_transfer` field on every profile
	where it is still empty, so existing sites keep the same behaviour.
	"""
	# Fixtures sync after post_model_sync patches, so the field may not exist yet.
	if not frappe.db.exists("Custom Field", f"POS Profile-{TARGET_FIELD}"):
		create_custom_field(
			"POS Profile",
			{
				"fieldname": TARGET_FIELD,
				"fieldtype": "Table MultiSelect",
				"options": "Role Permitted",
				"label": "Role Permitted For Table Transfer",
				"insert_after": SOURCE_FIELD,
				"description": "Users with this role can move an order to another vacant table.",
				"module": "URY",
			},
		)
		frappe.clear_cache(doctype="POS Profile")

	source_rows = frappe.get_all(
		"Role Permitted",
		filters={"parenttype": "POS Profile", "parentfield": SOURCE_FIELD},
		fields=["parent", "role", "idx"],
		order_by="parent asc, idx asc",
	)
	if not source_rows:
		return

	already_set = set(
		frappe.get_all(
			"Role Permitted",
			filters={"parenttype": "POS Profile", "parentfield": TARGET_FIELD},
			pluck="parent",
		)
	)

	# Insert child rows directly: saving the POS Profile would run its full
	# validation, which legacy profiles may fail for unrelated reasons.
	for row in source_rows:
		if row.parent in already_set:
			continue
		frappe.get_doc(
			{
				"doctype": "Role Permitted",
				"parenttype": "POS Profile",
				"parentfield": TARGET_FIELD,
				"parent": row.parent,
				"role": row.role,
				"idx": row.idx,
			}
		).db_insert()
