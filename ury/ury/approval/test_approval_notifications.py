import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, now_datetime, random_string

from ury.ury.approval.notifications import (
	process_pending_escalations,
	send_approval_event,
	send_pending_digests,
	send_purchase_return_alert,
)
from ury.ury.approval.service import request_approval
from ury.ury.tests.factories import make_branch


class TestApprovalNotifications(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.branch = make_branch(branch=f"URY Telegram {random_string(8)}")
		self.rm_role = f"RM {random_string(8)}"
		self.finance_role = f"Finance {random_string(8)}"
		self.company = frappe.db.get_value("Account", {"root_type": "Expense", "is_group": 0}, "company")
		service = frappe.db.get_value("Integration Service", {"service_name": "telegram"}, "name")
		self.settings = frappe.get_doc(
			{
				"doctype": "Integration Settings",
				"service": service,
				"is_active": 1,
				"is_default": 1,
				"credentials": [
					{"key": "token", "value": "test-token"},
					{"key": "webhook_secret", "value": "test-secret"},
				],
				"recipients": [
					{"recipient_name": self.rm_role, "recipient_id": "1001"},
					{"recipient_name": self.finance_role, "recipient_id": "1002"},
					{"recipient_name": "Ops Alerts", "recipient_id": "1003"},
					{"recipient_name": "Administrator", "recipient_id": "1004"},
				],
			}
		).insert(ignore_permissions=True)

	def _request(self, levels=None):
		doc = frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"company": self.company,
				"payment_type": "Pay",
				"base_paid_amount": 1001,
				"paid_amount": 1001,
				"custom_ury_branch": self.branch.name,
			}
		)
		return request_approval(
			doc,
			"payment",
			self.branch.name,
			levels=levels
			or [
				{"level": 1, "approver_role": self.rm_role, "approver_user": None},
				{"level": 2, "approver_role": self.finance_role, "approver_user": None},
			],
			amount=1001,
		)

	def _success(self, **kwargs):
		return json.dumps({"success": True, "results": {"message_id": 42}})

	def test_pending_alert_uses_existing_telegram_recipient_and_deduplicates(self):
		with patch("huf.ai.tools.telegram.handle_send_message", side_effect=self._success) as send:
			request = self._request()
			send_approval_event(request, "pending")
		deliveries = frappe.get_all(
			"URY Approval Delivery",
			filters={"approval_request": request.name, "event": "pending"},
		)
		self.assertEqual(len(deliveries), 1)
		delivery = frappe.get_doc("URY Approval Delivery", deliveries[0].name)
		self.assertEqual(delivery.status, "Sent")
		self.assertEqual(delivery.recipient_name, self.rm_role)
		self.assertEqual(send.call_count, 1)

	def test_configured_additional_recipient_receives_pending_alert(self):
		self.branch.append(
			"custom_ury_notification_rules",
			{"enabled": 1, "event": "pending", "control_type": "payment", "telegram_recipient": "Ops Alerts"},
		)
		self.branch.save(ignore_permissions=True)
		frappe.clear_cache(doctype="Branch")
		with patch("huf.ai.tools.telegram.handle_send_message", side_effect=self._success):
			request = self._request()
		names = frappe.get_all(
			"URY Approval Delivery",
			filters={"approval_request": request.name, "event": "pending"},
			pluck="recipient_name",
		)
		self.assertEqual(set(names), {self.rm_role, "Ops Alerts"})

	def test_telegram_failure_does_not_change_approval_status(self):
		with patch(
			"huf.ai.tools.telegram.handle_send_message",
			return_value=json.dumps({"success": False, "error": "chat unavailable"}),
		):
			request = self._request()
		delivery = frappe.get_doc("URY Approval Delivery", {"approval_request": request.name})
		self.assertEqual(delivery.status, "Failed")
		self.assertIn("chat unavailable", delivery.error)
		self.assertEqual(request.reload().status, "Pending")

	def test_purchase_return_alerts_finance_without_approval_request(self):
		frappe.get_doc({"doctype": "Role", "role_name": self.rm_role}).insert(ignore_permissions=True)
		settings = frappe.get_doc("URY Approval Settings")
		settings.default_approval_branch = self.branch.name
		settings.master_data_approver_role = self.rm_role
		settings.save(ignore_permissions=True)
		doc = frappe.get_doc(
			{
				"doctype": "Purchase Invoice",
				"name": f"PUR-RET-{random_string(6)}",
				"is_return": 1,
				"owner": "Administrator",
				"base_grand_total": -100,
				"custom_ury_branch": self.branch.name,
			}
		)
		with patch("huf.ai.tools.telegram.handle_send_message", side_effect=self._success):
			send_purchase_return_alert(doc)
		delivery = frappe.get_doc(
			"URY Approval Delivery", {"event": "purchase_return", "recipient_name": self.rm_role}
		)
		self.assertEqual(delivery.status, "Sent")
		self.assertIsNone(delivery.approval_request)
		self.assertFalse(frappe.db.exists("URY Approval Request", {"reference_name": doc.name}))

	def test_pending_reminder_escalation_and_digest(self):
		with patch("huf.ai.tools.telegram.handle_send_message", side_effect=self._success):
			request = self._request()
			request.created_at = add_days(now_datetime(), -3)
			request.flags.ury_approval_internal = True
			request.save(ignore_permissions=True)
			process_pending_escalations()
			request.reload()
			self.assertTrue(request.last_reminder_at)
			self.assertEqual(request.escalated_from_level, 1)
			self.assertEqual(request.escalated_to_level, 2)
			send_pending_digests()
		events = frappe.get_all(
			"URY Approval Delivery",
			filters={"approval_request": request.name},
			pluck="event",
		)
		self.assertIn("reminder", events)
		self.assertIn("escalation", events)
		self.assertIn("digest", events)
