"""Remove all permlevel-1 access on User from URY Captain and URY Cashier.

``patches/v2_0/default_permissions`` gave both roles ``read + write`` on User at
permlevel 1. Level 1 on User holds ``roles``, ``role_profile_name``,
``role_profiles``, ``user_type``, ``block_modules``, ``restrict_ip``,
``login_after``/``login_before`` and ``api_key``. Frappe lets every user write
their own User record (``User.share_with_self``), so a Captain or Cashier could
add System Manager to their own roles.

The screens that read the session user's roles from the User doc (urypos,
``@ury/core`` ``getUserRoles``, the Quality Review form script) now call
``ury.ury.api.session_user.get_session_user_access``, so the roles need no
level-1 access at all. The baseline no longer creates the rows; this patch
deletes them on existing sites.

Idempotent. Only the level-1 User rows of the two roles are deleted; their
level-0 rows, URY Manager and every other role are untouched.
"""

import frappe

ROLES = ("URY Captain", "URY Cashier")


def execute():
	names = frappe.get_all(
		"Custom DocPerm",
		filters={"parent": "User", "role": ["in", ROLES], "permlevel": 1},
		pluck="name",
	)
	for name in names:
		frappe.delete_doc("Custom DocPerm", name, ignore_permissions=True, force=True)

	frappe.clear_cache(doctype="User")
