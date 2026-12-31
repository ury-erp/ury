import frappe

from ury.ury.approval.setup import create_approval_custom_fields

OLD_DOCTYPE = "URY Approval Level"
NEW_DOCTYPE = "URY Purchase Approval Level"
PARENTFIELD = "custom_ury_purchase_approval_levels"


def execute():
	limit_column = (
		"purchase_total_threshold"
		if frappe.db.has_column(OLD_DOCTYPE, "purchase_total_threshold")
		else "NULL"
	)
	rows = frappe.db.sql(
		f"""
		SELECT name, creation, modified, modified_by, owner, docstatus, parent, idx,
			level, {limit_column} AS purchase_total_threshold, approver_role
		FROM `tab{OLD_DOCTYPE}`
		WHERE parenttype = 'Branch' AND parentfield = %(parentfield)s
		ORDER BY parent, idx
		""",
		{"parentfield": PARENTFIELD},
		as_dict=True,
	)
	for row in rows:
		if frappe.db.exists(NEW_DOCTYPE, row.name):
			continue
		doc = frappe.get_doc(
			{
				"doctype": NEW_DOCTYPE,
				"name": row.name,
				"creation": row.creation,
				"modified": row.modified,
				"modified_by": row.modified_by,
				"owner": row.owner,
				"docstatus": row.docstatus,
				"parent": row.parent,
				"parentfield": PARENTFIELD,
				"parenttype": "Branch",
				"idx": row.idx,
				"level": row.level,
				"payment_limit": row.purchase_total_threshold,
				"approver_role": row.approver_role,
			}
		)
		doc.db_insert()

	for row in rows:
		if not frappe.db.exists(NEW_DOCTYPE, row.name):
			frappe.throw(f"Could not migrate purchase approval level {row.name}")
		frappe.db.delete(OLD_DOCTYPE, {"name": row.name})

	create_approval_custom_fields()
