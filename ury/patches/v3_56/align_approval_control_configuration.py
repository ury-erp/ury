import frappe

from ury.ury.approval.setup import create_approval_custom_fields


def execute():
	create_approval_custom_fields()
	if frappe.db.has_column("Branch", "custom_ury_period_admin_role"):
		frappe.db.sql(
			"UPDATE `tabBranch` SET custom_ury_period_admin_role = %s "
			"WHERE custom_ury_period_admin_role IS NULL OR custom_ury_period_admin_role = ''",
			"Finance Head",
		)
