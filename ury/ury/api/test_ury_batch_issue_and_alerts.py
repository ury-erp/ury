"""Stage 6: ingredient issue multiple and production notifications.

Track sa-batch-production-release-1. Real records, rolled back.
"""

import frappe

from ury.ury.api.test_ury_batch_service import BatchTestCase
from ury.ury.api.ury_kot_notification import get_users_with_role
from ury.ury.api.ury_production_alerts import DEFAULT_ROLES, EXPIRED_STOCK, notify, recipient_roles
from ury.ury.api.ury_production_transfer import apply_issue_multiples
from ury.ury.tests import batch_fixtures as fx


class TestIssueMultiple(BatchTestCase):
	def test_request_rounds_up_to_issue_multiple(self):
		rice = fx.make_item("RICE").name
		salt = fx.make_item("SALT").name
		frappe.db.set_value("Item", rice, "custom_ury_issue_multiple", 5)
		frappe.clear_document_cache("Item", rice)
		allocations = apply_issue_multiples(
			[{"item_code": rice, "qty": 7.8, "stock_uom": "Nos"}, {"item_code": salt, "qty": 0.3, "stock_uom": "Nos"}]
		)
		self.assertEqual([a["qty"] for a in allocations], [10, 0.3])


class TestProductionNotify(BatchTestCase):
	def test_default_roles_when_rule_has_none(self):
		self.assertEqual(recipient_roles(EXPIRED_STOCK, None), list(DEFAULT_ROLES[EXPIRED_STOCK]))

	def test_notifies_users_of_the_roles(self):
		user = frappe.get_doc(
			{"doctype": "User", "email": "zz-batch-alert@example.com", "first_name": "ZZ Batch",
			 "send_welcome_email": 0, "roles": [{"role": "Stock Manager"}]}
		).insert(ignore_permissions=True)
		users = notify(EXPIRED_STOCK, None, "ZZ batch test subject", "ZZ batch test message")
		self.assertIn(user.name, users)
		expected = sorted({u["name"] for r in DEFAULT_ROLES[EXPIRED_STOCK] for u in get_users_with_role(r, None)})
		self.assertEqual(users, expected)
		self.assertTrue(frappe.db.exists("Notification Log", {"subject": "ZZ batch test subject", "for_user": user.name}))
