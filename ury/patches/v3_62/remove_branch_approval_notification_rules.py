import frappe

# The Branch-level Approval Alert Recipients table (URY Approval Notification
# Rule) is replaced by Alert Settings > Telegram Alert > Approval alert
# recipients. This patch removes the old custom field, its child rows, and the
# now-unused child DocType itself.
DEPRECATED_FIELDS = {
	"Branch": ["custom_ury_notification_rules"],
}

DEPRECATED_CHILDTABLE_ROWS = (
	("Branch", "custom_ury_notification_rules", "URY Approval Notification Rule"),
)

DEPRECATED_DOCTYPES = ("URY Approval Notification Rule",)


def execute():
	_delete_deprecated_child_table_rows()
	_delete_deprecated_custom_fields()
	_delete_deprecated_doctypes()


def _delete_deprecated_child_table_rows():
	for parenttype, parentfield, child_doctype in DEPRECATED_CHILDTABLE_ROWS:
		if not frappe.db.table_exists(child_doctype):
			continue
		frappe.db.delete(child_doctype, {"parenttype": parenttype, "parentfield": parentfield})


def _delete_deprecated_custom_fields():
	for doctype, fieldname in (
		(doctype, fieldname) for doctype, fields in DEPRECATED_FIELDS.items() for fieldname in fields
	):
		name = frappe.db.get_value("Custom Field", {"dt": doctype, "fieldname": fieldname})
		if name:
			frappe.delete_doc("Custom Field", name, ignore_permissions=True)
		frappe.db.sql_ddl(
			"ALTER TABLE `tab{0}` DROP COLUMN IF EXISTS `{1}`".format(doctype, fieldname)
		)


def _delete_deprecated_doctypes():
	for doctype in DEPRECATED_DOCTYPES:
		if frappe.db.table_exists(doctype):
			frappe.db.sql_ddl("DROP TABLE IF EXISTS `tab{0}`".format(doctype))
		if frappe.db.exists("DocType", doctype):
			frappe.delete_doc("DocType", doctype, ignore_permissions=True, force=True)
