"""Production notifications through Frappe Notification Log (no custom alert doctype).

Recipients come from the Alert Settings rule for the alert type (branch rule
first, then the global rule), resolved to branch users with
`get_users_with_role`. Delivery uses `create_system_notification`, which
already suppresses a repeat of the same subject to the same user within five
minutes. Track sa-batch-production-release-1.

Alert types (Alert Rule `alert_type` options):
    Production Configuration Missing, Ingredient Shortage, Production Failure,
    Expired Stock
"""

import frappe

PRODUCTION_CONFIGURATION_MISSING = "Production Configuration Missing"
INGREDIENT_SHORTAGE = "Ingredient Shortage"
PRODUCTION_FAILURE = "Production Failure"
EXPIRED_STOCK = "Expired Stock"


def notify(alert_type, branch, subject, message):
	"""Send one Notification Log per recipient. Never raises; returns the users notified."""
	try:
		from ury.ury.api.ury_kot_notification import create_system_notification, get_users_with_role
		from ury.ury.doctype.alert_settings.alert_settings import get_alert_rule

		rule = get_alert_rule(alert_type, branch)
		if not rule:
			return []
		users = set()
		for role_row in rule.get("notify_roles") or []:
			role = role_row.get("role")
			if role:
				users.update(get_users_with_role(role, branch) or [])
		for user in sorted(users):
			create_system_notification(message, user, subject)
		return sorted(users)
	except Exception:
		frappe.log_error(title=f"URY production alert failed: {alert_type}", message=frappe.get_traceback())
		return []
