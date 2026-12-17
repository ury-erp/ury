"""Access details of the logged-in user, without reading the User document.

``roles`` and ``role_profile_name`` are permlevel-1 fields on User. Restaurant
roles (URY Captain, URY Cashier) have no permlevel-1 access, because level 1
also holds ``user_type``, ``restrict_ip`` and ``api_key``. Screens that need the
session user's own roles call this method instead of ``getDoc("User", me)``.

It only ever returns the caller's own data.
"""

import frappe


@frappe.whitelist()
def get_session_user_access() -> dict:
	user = frappe.session.user
	if user == "Guest":
		frappe.throw(frappe._("Not permitted"), frappe.PermissionError)

	return {
		"user": user,
		"roles": frappe.get_roles(user),
		"role_profile_name": frappe.db.get_value("User", user, "role_profile_name"),
	}
