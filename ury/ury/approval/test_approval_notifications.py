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
from ury.ury.doctype.alert_settings.alert_settings import send_test_telegram_alert
from ury.ury.tests.factories import make_branch


class TestApprovalNotifications(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.branch = make_branch(branch=f"URY Telegram {random_string(8)}")
		self.rm_role = f"RM {random_string(8)}"
		self.finance_role = f"Finance {random_string(8)}"
		self.company = frappe.db.get_value("Account", {"root_type": "Expense", "is_group": 0}, "company")

		settings = frappe.get_doc("Alert Settings")
		settings.telegram_token = "test-token"
		settings.enable_approval_alert = 1
		settings.set(
			"approval_alert_recipients",
			[
				{"name1": self.rm_role, "chat_id": "1001"},
				{"name1": self.finance_role, "chat_id": "1002"},
				{"name1": "Ops Alerts", "chat_id": "1003"},
				{"name1": "Administrator", "chat_id": "1004"},
			],
		)
		settings.save(ignore_permissions=True)
		frappe.clear_cache(doctype="Alert Settings")

	def _request(self, levels=None):
		doc = frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"name": f"PE-TEST-{random_string(8)}",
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

	def test_notification_path_does_not_depend_on_huf_integration_settings(self):
		original_get_doc = frappe.get_doc

		def guard_against_huf(*args, **kwargs):
			if args and args[0] == "Integration Settings":
				raise AssertionError(
					"Approval notification path should not read HUF Integration Settings"
				)
			return original_get_doc(*args, **kwargs)

		with patch("ury.ury.approval.notifications.send_telegram_message", side_effect=self._success):
			with patch.object(frappe, "get_doc", side_effect=guard_against_huf):
				request = self._request()
		delivery = frappe.get_doc("URY Approval Delivery", {"approval_request": request.name})
		self.assertEqual(delivery.status, "Sent")

	def test_pending_alert_uses_existing_telegram_recipient_and_deduplicates(self):
		with patch("ury.ury.approval.notifications.send_telegram_message", side_effect=self._success) as send:
			request = self._request()
			# A second explicit call must not duplicate deliveries.
			send_approval_event(request, "pending")
		deliveries = frappe.get_all(
			"URY Approval Delivery",
			filters={"approval_request": request.name, "event": "pending"},
			fields=["name", "recipient_name"],
		)
		# Approver + the three additional recipients configured in Alert Settings.
		self.assertEqual(len(deliveries), 4)
		names = {d.recipient_name for d in deliveries}
		self.assertEqual(names, {self.rm_role, self.finance_role, "Ops Alerts", "Administrator"})
		self.assertEqual(send.call_count, 4)

	def test_configured_additional_recipients_receive_pending_alert(self):
		with patch("ury.ury.approval.notifications.send_telegram_message", side_effect=self._success):
			request = self._request()
		names = frappe.get_all(
			"URY Approval Delivery",
			filters={"approval_request": request.name, "event": "pending"},
			pluck="recipient_name",
		)
		# Approver (rm_role) plus every name in Alert Settings approval_alert_recipients.
		self.assertEqual(set(names), {self.rm_role, self.finance_role, "Ops Alerts", "Administrator"})

	def test_telegram_failure_does_not_change_approval_status(self):
		with patch(
			"ury.ury.approval.notifications.send_telegram_message",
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
		with patch("ury.ury.approval.notifications.send_telegram_message", side_effect=self._success):
			send_purchase_return_alert(doc)
		delivery = frappe.get_doc(
			"URY Approval Delivery", {"event": "purchase_return", "recipient_name": self.rm_role}
		)
		self.assertEqual(delivery.status, "Sent")
		self.assertIsNone(delivery.approval_request)
		self.assertFalse(frappe.db.exists("URY Approval Request", {"reference_name": doc.name}))

	def test_pending_reminder_escalation_and_digest(self):
		with patch("ury.ury.approval.notifications.send_telegram_message", side_effect=self._success):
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

	def test_backdated_approval_alert_notifies_configured_recipients(self):
		request = frappe.get_doc(
			{
				"doctype": "URY Approval Request",
				"reference_doctype": "Journal Entry",
				"reference_name": f"JE-BACKDATED-{random_string(8)}",
				"control_type": "backdated",
				"action": "Submit",
				"branch": self.branch.name,
				"requester": "Administrator",
				"status": "Pending",
				"current_level": 1,
				"document_version_hash": "test-hash",
				"created_at": now_datetime(),
				"approval_plan": json.dumps(
					[
						{
							"level": 1,
							"approver_role": self.finance_role,
							"approver_user": None,
						}
					]
				),
			}
		)
		request.flags.ury_approval_internal = True
		request.insert(ignore_permissions=True)
		with patch("ury.ury.approval.notifications.send_telegram_message", side_effect=self._success) as send:
			send_approval_event(request, "backdated")
		deliveries = frappe.get_all(
			"URY Approval Delivery",
			filters={"approval_request": request.name, "event": "backdated"},
			pluck="recipient_name",
		)
		# Current-level approver + every name in Alert Settings approval_alert_recipients.
		self.assertEqual(set(deliveries), {self.finance_role, self.rm_role, "Ops Alerts", "Administrator"})
		self.assertEqual(send.call_count, 4)

	def test_send_test_telegram_alert_delivers_to_enabled_recipient_tables(self):
		settings = frappe.get_doc("Alert Settings")
		settings.telegram_token = "test-token"
		settings.enable_approval_alert = 1
		settings.enable_pending_pos_closing_alert = 1
		# keep only one row in approval recipients to keep call count predictable
		settings.set("approval_alert_recipients", [{"name1": self.rm_role, "chat_id": "1001"}])
		settings.set(
			"pos_closing_alert_recipients",
			[
				{"name1": "Ops Alerts", "chat_id": "1003"},
				{"name1": "Administrator", "chat_id": "1004"},
			],
		)
		# Disable other alert types so the test call count reflects only the two enabled tables above.
		settings.enable_purchase_hike_alert = 0
		settings.set("purchase_hike_alert_recipients", [])
		settings.enable_failed_bulk_production_alert = 0
		settings.set("bulk_production_alert_recipients", [])
		settings.enable_pending_production_plan_alert = 0
		settings.set("production_plan_alert_recipients", [])
		settings.save(ignore_permissions=True)
		frappe.clear_cache(doctype="Alert Settings")

		with patch("ury.ury.doctype.alert_settings.alert_settings.send_telegram_message", side_effect=self._success) as send:
			result = send_test_telegram_alert()

		self.assertTrue(result["sent"])
		self.assertEqual(send.call_count, 2)
		self.assertIn(self.rm_role, result["delivered_to"])
		self.assertIn("Ops Alerts", result["delivered_to"])
