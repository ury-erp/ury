import frappe

from ury.ury.approval.setup import create_approval_custom_fields


def execute():
	if frappe.db.has_column("Branch", "custom_ury_enable_purchase_total_approval"):
		for branch in frappe.get_all(
			"Branch", filters={"custom_ury_enable_purchase_total_approval": 1}, pluck="name"
		):
			frappe.db.set_value("Branch", branch, "custom_ury_enable_purchase_approval", 1)
	if frappe.db.exists("Custom Field", "Branch-custom_ury_enable_purchase_total_approval"):
		frappe.db.set_value("Custom Field", "Branch-custom_ury_enable_purchase_total_approval", "hidden", 1)
	create_approval_custom_fields()
