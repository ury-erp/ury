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


# The POS's own entry rule (deriveAllowedRoles in pos/src/store/slices/config-slice.ts):
# the fixed URY POS roles, plus every role the branch's POS Profile names in these tables.
URY_POS_ROLES = ("URY Captain", "URY Cashier", "URY Manager")
POS_PROFILE_ROLE_TABLES = (
	"role_allowed_for_billing",
	"transfer_role_permissions",
	"role_allowed_for_table_transfer",
	"role_restricted_for_table_order",
)


@frappe.whitelist()
def can_open_pos() -> bool:
	"""Whether the POS (/pos) lets the session user in, so screens can hide links to it."""
	user = frappe.session.user
	if user == "Guest":
		return False

	branch = frappe.db.get_value("URY User", {"user": user, "parenttype": "Branch"}, "parent")
	pos_profile = branch and frappe.db.exists("POS Profile", {"branch": branch})
	if not pos_profile:
		# The POS cannot load without the branch's POS Profile.
		return False
	if user == "Administrator":
		return True

	profile = frappe.get_doc("POS Profile", pos_profile)
	allowed = set(URY_POS_ROLES)
	for table in POS_PROFILE_ROLE_TABLES:
		allowed.update(row.role for row in profile.get(table) or [])
	return bool(allowed.intersection(frappe.get_roles(user)))
