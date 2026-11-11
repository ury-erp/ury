"""Production notifications through Frappe Notification Log (no custom alert doctype).

Recipients: the roles on the Alert Settings rule for the alert type (branch rule
first, then the global rule) when it has any, otherwise DEFAULT_ROLES for the
type (same precedent as `ury_order_reservation_service.PLAN_ALERT_ROLES`).
Roles resolve to users assigned to the branch via `get_users_with_role`.
Delivery uses `create_system_notification`, which suppresses a repeat of the
same subject to the same user within five minutes.
Track sa-batch-production-release-1.

Note: `Alert Rule.notify_roles` is a table inside the `Alert Rule` child table.
Frappe does not persist grandchild rows, so configured roles are currently
always empty and DEFAULT_ROLES apply. Recorded in the track as a pre-existing
defect (it also affects the Cancel Delay and Product Block alerts).
"""

import frappe

PRODUCTION_CONFIGURATION_MISSING = "Production Configuration Missing"
INGREDIENT_SHORTAGE = "Ingredient Shortage"
PRODUCTION_FAILURE = "Production Failure"
EXPIRED_STOCK = "Expired Stock"

DEFAULT_ROLES = {
	PRODUCTION_CONFIGURATION_MISSING: ("URY Manager", "Production Manager"),
	INGREDIENT_SHORTAGE: ("URY Manager", "Production Manager", "Stock Manager"),
	PRODUCTION_FAILURE: ("URY Manager", "Production Manager"),
	EXPIRED_STOCK: ("URY Manager", "Stock Manager"),
}


def recipient_roles(alert_type, branch=None):
	from ury.ury.doctype.alert_settings.alert_settings import get_alert_rule

	rule = get_alert_rule(alert_type, branch) or {}
	roles = [
		(row.get("role") if isinstance(row, dict) else getattr(row, "role", None))
		for row in (rule.get("notify_roles") or [])
	]
	return [role for role in roles if role] or list(DEFAULT_ROLES.get(alert_type, ()))


def notify(alert_type, branch, subject, message):
	"""Send one Notification Log per recipient. Never raises; returns the users notified."""
	try:
		from ury.ury.api.ury_kot_notification import create_system_notification, get_users_with_role

		users = set()
		for role in recipient_roles(alert_type, branch):
			users.update(user["name"] for user in get_users_with_role(role, branch) or [])
		for user in sorted(users):
			create_system_notification(message, user, subject)
		return sorted(users)
	except Exception:
		frappe.log_error(title=f"URY production alert failed: {alert_type}", message=frappe.get_traceback())
		return []
