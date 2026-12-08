# Copyright (c) 2026, Safwan Erooth and contributors
# For license information, please see license.txt

import json

import frappe
from frappe.model.document import Document
from frappe.utils import get_url, now_datetime

from ury.ury.telegram_alert import send_telegram_message


class AlertSettings(Document):
	def validate(self):
		if self.has_value_changed("telegram_token") and frappe.session.user != "Administrator":
			frappe.throw(
				_("Only the Administrator user can change the Telegram bot token."),
				frappe.PermissionError,
			)


@frappe.whitelist()
def get_alert_rule(alert_type, branch=None):
	"""
	Look up an alert rule by type and optional branch override.

	Returns the matching rule dict if found and enabled, otherwise None.
	Prioritizes branch-specific overrides over global defaults.

	Args:
		alert_type: The alert type to look up (e.g. "Payment Delay")
		branch: Optional branch name for branch-specific overrides

	Returns:
		dict: The matching alert rule row, or None if not found/not enabled
	"""
	settings = frappe.get_single("Alert Settings")

	if not settings.custom_alerts:
		return None

	# First priority: exact match on alert_type and branch
	if branch:
		for rule in settings.custom_alerts:
			if rule.alert_type == alert_type and rule.branch == branch and rule.enabled:
				return rule.as_dict()

	# Fall back to global default (alert_type match, no branch)
	for rule in settings.custom_alerts:
		if rule.alert_type == alert_type and not rule.branch and rule.enabled:
			return rule.as_dict()

	return None


@frappe.whitelist()
def send_test_telegram_alert():
	"""Send a test Telegram alert to every enabled recipient table.

	Returns a JSON summary with ``sent``, ``delivered_to`` and ``errors`` so the
	desk action can show meaningful success or failure feedback.
	"""
	settings = frappe.get_single("Alert Settings")
	if not settings.telegram_token:
		return {"sent": False, "delivered_to": [], "errors": ["Telegram bot token is not configured"]}

	test_message = (
		f"*URY Telegram Alert Test*\n"
		f"Site: {get_url()}\n"
		f"Time: {now_datetime()}\n"
		f"This is a test message from Alert Settings."
	)

	alert_types = [
		("enable_approval_alert", "approval_alert_recipients"),
		("enable_pending_pos_closing_alert", "pos_closing_alert_recipients"),
		("enable_purchase_hike_alert", "purchase_hike_alert_recipients"),
		("enable_failed_bulk_production_alert", "bulk_production_alert_recipients"),
		("enable_pending_production_plan_alert", "production_plan_alert_recipients"),
	]

	delivered_to = []
	errors = []
	any_enabled = False

	for enable_field, table_field in alert_types:
		if not settings.get(enable_field):
			continue
		any_enabled = True
		recipients = settings.get(table_field) or []
		if not recipients:
			errors.append(f"{table_field.replace('_', ' ').title()}: enabled but no recipients configured")
			continue
		try:
			response = send_telegram_message(text=test_message, table_field=table_field)
			payload = json.loads(response)
			if payload.get("success"):
				delivered_to.extend((row.name1 or row.chat_id) for row in recipients if row.chat_id)
			else:
				errors.append(f"{table_field}: {payload.get('error', 'Unknown error')}")
		except Exception as exc:
			errors.append(f"{table_field}: {str(exc)}")

	if not any_enabled:
		return {"sent": False, "delivered_to": [], "errors": ["No Telegram alert type is enabled"]}

	return {"sent": bool(delivered_to), "delivered_to": delivered_to, "errors": errors}
