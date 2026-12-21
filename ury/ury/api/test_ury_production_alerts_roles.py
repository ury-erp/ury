"""F-13: an Alert Rule's saved notify_roles rows decide the alert recipients.

Track sa-pr-stack-e2e-tests (PR #681). Real records, rolled back.
"""

import frappe

from ury.ury.api.test_ury_batch_service import BatchTestCase
from ury.ury.api.ury_kot_notification import get_users_with_role
from ury.ury.api.ury_production_alerts import DEFAULT_ROLES, EXPIRED_STOCK, notify, recipient_roles


class TestAlertRuleRoles(BatchTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.reload_doc("URY", "doctype", "alert_rule")
		frappe.reload_doc("URY", "doctype", "alert_settings")

	def add_rule(self, roles):
		settings = frappe.get_single("Alert Settings")
		row = {"alert_type": EXPIRED_STOCK, "enabled": 1, "notify_roles": "\n".join(roles)}
		settings.append("custom_alerts", row)
		settings.flags.ignore_mandatory = True
		settings.save(ignore_permissions=True)

	def test_configured_roles_are_used(self):
		self.add_rule(["Purchase Manager"])
		self.assertEqual(recipient_roles(EXPIRED_STOCK), ["Purchase Manager"])

	def test_notify_reaches_only_the_configured_role_users(self):
		purchase_user = frappe.get_doc(
			{"doctype": "User", "email": "zz-f13-purchase@example.com", "first_name": "ZZ F13 Purchase",
			 "send_welcome_email": 0, "roles": [{"role": "Purchase Manager"}]}
		).insert(ignore_permissions=True)
		stock_user = frappe.get_doc(
			{"doctype": "User", "email": "zz-f13-stock@example.com", "first_name": "ZZ F13 Stock",
			 "send_welcome_email": 0, "roles": [{"role": "Stock Manager"}]}
		).insert(ignore_permissions=True)
		self.add_rule(["Purchase Manager"])
		users = notify(EXPIRED_STOCK, None, "ZZ f13 subject", "ZZ f13 message")
		expected = sorted({u["name"] for u in get_users_with_role("Purchase Manager", None)})
		self.assertEqual(users, expected)
		self.assertIn(purchase_user.name, users)
		self.assertNotIn(stock_user.name, users)

	def test_rule_without_roles_uses_defaults(self):
		self.add_rule([])
		self.assertEqual(recipient_roles(EXPIRED_STOCK), list(DEFAULT_ROLES[EXPIRED_STOCK]))

	def test_unknown_role_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.add_rule(["ZZ No Such Role"])

	def test_duplicate_roles_are_removed(self):
		self.add_rule(["Purchase Manager", "Purchase Manager"])
		self.assertEqual(recipient_roles(EXPIRED_STOCK), ["Purchase Manager"])
