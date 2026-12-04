"""Remove the permlevel-1 write on User from URY Captain and URY Cashier.

``patches/v2_0/default_permissions`` gave both roles ``read + write`` on User at
permlevel 1. Level 1 on User holds ``roles``, ``role_profile_name``,
``role_profiles``, ``user_type``, ``block_modules``, ``restrict_ip``,
``login_after``/``login_before`` and ``api_key``. Frappe lets every user write
their own User record (``frappe.core.doctype.user.user.has_permission``), so a
Captain or Cashier could add System Manager to their own roles.

The baseline now grants level-1 read only. That does not clear a ``write=1``
already stored on existing sites, so this patch clears it. Level-1 read stays:
the POS frontends read ``roles`` from the session user's User doc.

Idempotent. Only the level-1 User rows of the two roles are touched; URY
Manager and every other role keep their rows.
"""

import frappe
from frappe.permissions import update_permission_property

ROLES = ("URY Captain", "URY Cashier")
REVOKE = ("write", "create", "delete", "submit", "cancel", "amend")


def execute():
	for role in ROLES:
		row = frappe.db.get_value(
			"Custom DocPerm",
			{"parent": "User", "role": role, "permlevel": 1},
			["name", *REVOKE],
			as_dict=True,
		)
		if not row:
			continue
		for ptype in REVOKE:
			if row.get(ptype):
				update_permission_property("User", role, 1, ptype, 0, validate=False)

	frappe.clear_cache(doctype="User")
