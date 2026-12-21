"""Role access for URY Purchase Schedule (PR #686, F-4, F-5, owner decision).

- URY Manager gets full access to URY Purchase Schedule. Without it the
  schedule cannot be read, saved or used for Create Purchase Request.
  URY Manager already has Material Request create, Item read, Supplier read,
  Warehouse read and Branch read, so those are not granted again.
- Purchase Manager needs Warehouse read to pick the receiving warehouse and
  the stock scope, Branch read because the schedule's branch is required, and
  Item read because ERPNext's Material Request validation checks it for the
  user who runs the cycle.
- Stock Manager and Purchase User need Branch read for the same reason.

Only rows that are missing are added. Idempotent: an existing rule is kept, and
the flags are set again on each run. Standard rules are copied to Custom DocPerm
by `add_permission` before the first custom rule.

Called from `ury.install.ensure_role_permissions` as well, because a fresh
install marks patches complete without running them.
"""

import frappe
from frappe.permissions import add_permission, update_permission_property

SCHEDULE = "URY Purchase Schedule"
FULL_ACCESS = ("select", "read", "write", "create", "delete", "report", "export", "print")
READ = ("select", "read", "report")

GRANTS = [
	(SCHEDULE, "URY Manager", FULL_ACCESS),
	("Warehouse", "Purchase Manager", READ),
	# ERPNext's Material Request validation checks Item read for the user who runs the cycle.
	("Item", "Purchase Manager", READ),
	("Branch", "Purchase Manager", READ),
	("Branch", "Stock Manager", READ),
	("Branch", "Purchase User", READ),
]


def execute():
	for doctype, role, ptypes in GRANTS:
		if not frappe.db.exists("DocType", doctype) or not frappe.db.exists("Role", role):
			continue
		_grant(doctype, role, ptypes)
	frappe.clear_cache()


def _grant(doctype, role, ptypes, permlevel=0):
	# Check first: add_permission only msgprints when the rule already exists.
	if not frappe.db.exists("Custom DocPerm", {"parent": doctype, "role": role, "permlevel": permlevel, "if_owner": 0}):
		add_permission(doctype, role, permlevel)
	for ptype in ptypes:
		update_permission_property(doctype, role, permlevel, ptype, 1, validate=False)
