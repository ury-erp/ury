"""Dashboard reports follow the permissions of their Desk report."""

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.report_api import sales

DATES = ("2026-01-01", "2026-01-31")


def user_with(role):
	email = f"_test_report_{frappe.scrub(role)}@example.com"
	if not frappe.db.exists("User", email):
		frappe.get_doc({
			"doctype": "User", "email": email, "first_name": role,
			"send_welcome_email": 0, "roles": [{"role": role}],
		}).insert(ignore_permissions=True)
	return email


class TestDashboardFollowsDeskReport(FrappeTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")

	def read_as(self, role):
		frappe.set_user("Administrator")
		frappe.set_user(user_with(role))
		return sales.get_daywise_sales(*DATES)

	def test_roles_allowed_on_the_report(self):
		for role in ("URY Manager", "URY Admin", "Accounts User"):
			with self.subTest(role):
				self.assertIn("summary", self.read_as(role))

	def test_cashier_is_refused(self):
		with self.assertRaises(frappe.PermissionError):
			self.read_as("URY Cashier")

	def test_role_permission_for_report_applies(self):
		custom_role = frappe.get_doc({
			"doctype": "Custom Role", "report": "Daywise Sales", "roles": [{"role": "Accounts User"}],
		}).insert(ignore_permissions=True)
		self.addCleanup(custom_role.delete, ignore_permissions=True)
		with self.assertRaises(frappe.PermissionError):
			self.read_as("URY Manager")
