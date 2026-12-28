"""Read and Report access to the data behind URY's reports."""

import frappe
from frappe.permissions import add_permission, update_permission_property

APP_ROLES = ("System Manager", "URY Manager", "URY Admin")
CORE_ROLES = ("URY Manager", "URY Admin")
CORE_DOCTYPES = ("Item", "Item Price", "POS Invoice", "Purchase Invoice", "Stock Entry")


def execute():
	if not frappe.db.exists("Role", "URY Admin"):
		# Fixtures sync after patches, and after the install hook.
		frappe.get_doc({"doctype": "Role", "role_name": "URY Admin"}).insert(ignore_permissions=True)

	for doctype in CORE_DOCTYPES:
		grant(doctype, CORE_ROLES)

	# URY's own doctypes grant these in their JSON, which a site with Custom DocPerm ignores.
	modules = frappe.get_all("Module Def", filters={"app_name": "ury"}, pluck="name")
	for doctype in frappe.get_all("DocType", filters={"module": ["in", modules], "istable": 0}, pluck="name"):
		if frappe.db.exists("Custom DocPerm", {"parent": doctype}):
			grant(doctype, APP_ROLES)


def grant(doctype, roles):
	# Frappe does not allow Report on Single doctypes.
	ptypes = ("read",) if frappe.get_meta(doctype).issingle else ("read", "report")
	for role in roles:
		add_permission(doctype, role)
		for ptype in ptypes:
			update_permission_property(doctype, role, 0, ptype, 1)
