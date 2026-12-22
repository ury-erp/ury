"""Grant URY Manager capture and approval rights on URY Wastage.

Owner decision (OB-9): URY Manager can capture and approve wastage. The
doctype JSON carries the same rows for fresh installs; this patch applies them
to existing sites. Idempotent: `add_permission` returns early when the role
already has a rule at that permlevel, and `update_permission_property` only
sets flags.
"""

import frappe
from frappe.core.doctype.doctype.doctype import validate_permissions_for_doctype
from frappe.permissions import add_permission, update_permission_property

DOCTYPE = "URY Wastage"
ROLE = "URY Manager"

PERMISSIONS = {
	"read": 1,
	"report": 1,
	"create": 1,
	"write": 1,
	"submit": 1,
	"cancel": 1,
	"print": 1,
	"email": 1,
}


def execute():
	if not frappe.db.exists("DocType", DOCTYPE):
		return
	add_permission(DOCTYPE, ROLE, 0)
	for ptype, value in PERMISSIONS.items():
		update_permission_property(
			doctype=DOCTYPE, role=ROLE, permlevel=0, ptype=ptype, value=value, validate=False
		)
	validate_permissions_for_doctype(DOCTYPE)
