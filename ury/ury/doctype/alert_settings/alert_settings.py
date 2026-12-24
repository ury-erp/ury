# Copyright (c) 2026, Safwan Erooth and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


def parse_roles(value):
	"""Role names from a one-per-line text, order kept, blanks and duplicates dropped."""
	roles = []
	for line in (value or "").splitlines():
		line = line.strip()
		if line and line not in roles:
			roles.append(line)
	return roles


class AlertSettings(Document):
	def validate(self):
		# notify_roles is text because Frappe does not save a table inside a child table.
		for rule in self.custom_alerts or []:
			roles = parse_roles(rule.notify_roles)
			unknown = [role for role in roles if not frappe.db.exists("Role", role)]
			if unknown:
				frappe.throw(
					_("Row {0}: unknown Role {1} in Notify Roles").format(rule.idx, ", ".join(unknown))
				)
			rule.notify_roles = "\n".join(roles)


@frappe.whitelist()
def get_alert_rule(alert_type, branch=None):
	"""
	Look up an alert rule by type and optional branch override.

	Returns the matching rule dict if found and enabled, otherwise None.
	Prioritizes branch-specific overrides over global defaults.

	Args:
		alert_type: The alert type to look up (e.g., "Payment Delay")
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
				return _rule_dict(rule)

	# Fall back to global default (alert_type match, no branch)
	for rule in settings.custom_alerts:
		if rule.alert_type == alert_type and not rule.branch and rule.enabled:
			return _rule_dict(rule)

	return None


def _rule_dict(rule):
	"""Rule as a dict; notify_roles becomes [{"role": name}] so existing readers keep working."""
	data = rule.as_dict()
	data["notify_roles"] = [{"role": role} for role in parse_roles(rule.notify_roles)]
	return data
