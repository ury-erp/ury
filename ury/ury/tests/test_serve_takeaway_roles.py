"""POS Profile `role_allowed_for_serve_takeaway`: field config and the `serve_takeaway_allowed`
flag returned by `get_captain_context()` (billing roles OR the new multiselect)."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.doctype.ury_order import ury_order

MODULE = "ury.ury.doctype.ury_order.ury_order"


class TestServeTakeawayRoles(FrappeTestCase):
	def setUp(self):
		self.profile_name = frappe.db.get_value("POS Profile", {"disabled": 0, "branch": ["is", "set"]}, "name")
		if not self.profile_name:
			self.skipTest("No branch-linked POS Profile on this site")
		self.profile = frappe.get_doc("POS Profile", self.profile_name)

	def tearDown(self):
		frappe.db.rollback()

	def _flag(self, user_roles, billing=(), takeaway=()):
		self.profile.set("role_allowed_for_billing", [])
		for role in billing:
			self.profile.append("role_allowed_for_billing", {"role": role})
		self.profile.set("role_allowed_for_serve_takeaway", [])
		for role in takeaway:
			self.profile.append("role_allowed_for_serve_takeaway", {"role": role})
		self.profile.save(ignore_permissions=True)

		with (
			patch(f"{MODULE}.frappe.get_roles", return_value=list(user_roles)),
			patch(f"{MODULE}.getBranch", return_value=self.profile.branch),
			patch(f"{MODULE}.getRoom", return_value=[]),
			patch(f"{MODULE}.get_user_pos_profiles", return_value=[self.profile_name]),
			patch(f"{MODULE}.get_requested_pos_profile", return_value=self.profile_name),
			patch(f"{MODULE}.pos_opening_check", return_value={"opening_exists": True}),
		):
			return ury_order.get_captain_context()["pos_profile"]["serve_takeaway_allowed"]

	def test_field_is_role_permitted_multiselect(self):
		field = frappe.get_meta("POS Profile").get_field("role_allowed_for_serve_takeaway")
		self.assertEqual((field.fieldtype, field.options), ("Table MultiSelect", "Role Permitted"))

	def test_captain_without_any_grant_is_denied(self):
		self.assertFalse(self._flag(["URY Captain"], billing=["URY Cashier"]))

	def test_listed_role_is_allowed_without_billing(self):
		self.assertTrue(self._flag(["URY Captain"], billing=["URY Cashier"], takeaway=["URY Captain"]))

	def test_billing_role_stays_allowed_with_empty_multiselect(self):
		self.assertTrue(self._flag(["URY Cashier"], billing=["URY Cashier"]))
