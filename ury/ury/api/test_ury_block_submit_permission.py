"""Anyone who may submit a Production Plan can act on a block plan (no
department manager check)."""

import frappe

from ury.ury.api.test_ury_production_role_permissions import RoleOnlyCase, PLAN
from ury.ury.api.ury_production_blocks import assert_can_submit_plan

HEAD_ROLE = "URY Department Head"


class TestBlockSubmitNeedsOnlyPermission(RoleOnlyCase):
	def test_department_head_who_is_not_the_manager_submits(self):
		manager, plan = self.release_block_one_as_department_head()
		other = self.make_user("zz-not-manager@example.com", HEAD_ROLE)
		frappe.db.set_value("User", other, "enabled", 1)
		frappe.db.set_value(
			"URY Production Department",
			frappe.db.get_value(PLAN, plan, "custom_ury_department"),
			"department_manager",
			None,
		)

		self.submit_as(other, plan, "Early release for the test")

		self.assertEqual(frappe.db.get_value(PLAN, plan, "docstatus"), 1)

	def test_user_without_submit_permission_is_refused(self):
		_manager, plan = self.release_block_one_as_department_head()
		cashier = self.make_user("zz-no-submit@example.com", "URY Cashier")

		frappe.set_user(cashier)
		try:
			with self.assertRaises(frappe.PermissionError):
				assert_can_submit_plan(frappe.get_doc(PLAN, plan))
		finally:
			frappe.set_user("Administrator")
