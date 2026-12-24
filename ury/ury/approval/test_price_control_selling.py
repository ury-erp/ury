"""Purchase price control must never affect selling."""

import frappe
from frappe.tests import IntegrationTestCase

from ury.ury.tests.factories import make_branch, make_item, make_user

LIMIT_DOCTYPES = ("URY Item Price Warning Limit", "URY Item Price Approval Limit")


class TestPriceControlSelling(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")

	def test_limit_rows_ignore_user_permissions(self):
		for doctype in LIMIT_DOCTYPES:
			for field in frappe.get_meta(doctype).get_link_fields():
				with self.subTest(doctype=doctype, field=field.fieldname):
					self.assertTrue(field.ignore_user_permissions)

	def test_branch_user_can_read_item_with_limits_for_other_branches(self):
		own_branch = make_branch(branch="_Test Price Control Own")
		other_branch = make_branch(branch="_Test Price Control Other")
		item = make_item(item_code="_Test Price Control Selling Item", is_stock_item=0)
		item.custom_ury_enable_price_control = 1
		item.set("custom_ury_price_warning_limits", [])
		item.set("custom_ury_price_approval_limits", [])
		for branch in (other_branch, own_branch):
			item.append(
				"custom_ury_price_warning_limits",
				{"branch": branch.name, "warning_price_limit": 10, "enabled": 1},
			)
		item.append(
			"custom_ury_price_approval_limits",
			{
				"level": 1,
				"branch": other_branch.name,
				"approver_role": "System Manager",
				"approval_price_limit": 20,
			},
		)
		item.save(ignore_permissions=True)
		user = make_user("price-control-seller@example.com", ["Sales User"])
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": user.name,
				"allow": "Branch",
				"for_value": own_branch.name,
				"apply_to_all_doctypes": 1,
			}
		).insert(ignore_permissions=True)

		frappe.set_user(user.name)
		# The same check ERPNext runs when it loads item details for an invoice.
		frappe.get_doc("Item", item.name).check_permission()
