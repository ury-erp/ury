import frappe

from ury.ury.approval.setup import create_approval_custom_fields

OLD_PARENTFIELD = "custom_ury_backdated_approval_levels"
NEW_PARENTFIELD = "custom_ury_backdated_approval_roles"
OLD_DOCTYPE = "URY Approval Level"
NEW_DOCTYPE = "URY Backdated Approval Role"


def execute():
	create_approval_custom_fields()

	if not frappe.db.table_exists(NEW_DOCTYPE):
		return

	old_field = frappe.db.get_value("Custom Field", {"dt": "Branch", "fieldname": OLD_PARENTFIELD})
	if not old_field:
		return

	rows = frappe.db.sql(
		f"""
		SELECT name, parent, idx, approver_role
		FROM `tab{OLD_DOCTYPE}`
		WHERE parenttype = 'Branch' AND parentfield = %(old_parentfield)s
		ORDER BY parent, idx
		""",
		{"old_parentfield": OLD_PARENTFIELD},
		as_dict=True,
	)

	for row in rows:
		if not row.approver_role:
			continue
		if frappe.db.exists(NEW_DOCTYPE, {"parent": row.parent, "parentfield": NEW_PARENTFIELD, "role": row.approver_role}):
			continue
		frappe.get_doc(
			{
				"doctype": NEW_DOCTYPE,
				"parent": row.parent,
				"parenttype": "Branch",
				"parentfield": NEW_PARENTFIELD,
				"role": row.approver_role,
				"idx": row.idx,
			}
		).insert(ignore_permissions=True)

	frappe.db.set_value("Custom Field", old_field, "hidden", 1)
