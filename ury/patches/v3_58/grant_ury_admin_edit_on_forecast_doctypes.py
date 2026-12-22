import frappe
from frappe.permissions import add_permission, update_permission_property

# Sites whose doctype has Custom DocPerm rows ignore the permissions in the doctype JSON
# (v3_47 creates them for URY Production Settings). Mirror the URY Admin rows there.
DOCTYPES = ("URY Sales Event", "URY Branch Operating Exception", "URY Production Settings")


def execute():
	for doctype in DOCTYPES:
		if not frappe.db.exists("DocType", doctype):
			continue
		if not frappe.db.exists("Custom DocPerm", {"parent": doctype}):
			continue
		add_permission(doctype, "URY Admin", 0)
		for ptype in ("read", "write", "create"):
			update_permission_property(doctype, "URY Admin", 0, ptype, 1)
