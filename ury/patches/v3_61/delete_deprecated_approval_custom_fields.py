import frappe

from ury.ury.approval.setup import create_approval_custom_fields

# Custom fields that were replaced or removed during the v16 approval-control
# redesign. Keeping them around as hidden fields causes branch configurations
# to look different between sites (some have the old fields, some do not) and
# can make support / migrations harder.
DEPRECATED_FIELDS = {
	"Branch": [
		"custom_ury_enable_purchase_total_approval",
		"custom_ury_backdated_approval_levels",
		"custom_ury_expense_approval_levels",
		"custom_ury_allow_self_approval",
		"custom_ury_buying_price_list",
	]
}

# Old child tables whose rows should be cleaned up before their parent table
# field is removed. Each tuple is (parenttype, parentfield, child_doctype).
DEPRECATED_CHILDTABLE_ROWS = (
	("Branch", "custom_ury_backdated_approval_levels", "URY Approval Level"),
	("Branch", "custom_ury_expense_approval_levels", "URY Expense Approval Level"),
)


def execute():
	_migrate_remaining_purchase_total_switch()
	_delete_deprecated_child_table_rows()
	_delete_deprecated_custom_fields()
	# Re-apply the current field definition so the Branch form is consistent
	# after the old fields are removed.
	create_approval_custom_fields()


def _migrate_remaining_purchase_total_switch():
	"""Any branch that still uses the old purchase-total switch gets the new one."""
	column = "custom_ury_enable_purchase_total_approval"
	if not frappe.db.has_column("Branch", column):
		return
	for branch in frappe.get_all("Branch", filters={column: 1}, pluck="name"):
		frappe.db.set_value("Branch", branch, "custom_ury_enable_purchase_approval", 1)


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
		# The column may already have been dropped by Custom Field deletion; use
		# IF EXISTS so the statement is idempotent.
		frappe.db.sql_ddl(
			"ALTER TABLE `tab{0}` DROP COLUMN IF EXISTS `{1}`".format(doctype, fieldname)
		)
