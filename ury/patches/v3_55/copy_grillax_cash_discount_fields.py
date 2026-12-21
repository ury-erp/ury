import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_field
from frappe.query_builder.functions import IfNull

# The grillax app kept the cash discount set-up in `custom_` fields; ury uses its own.
# (doctype, grillax field, ury field, doctype the value links to)
FIELDS = [
	("POS Profile", "custom_cash_discount_account", "cash_discount_account", "Account"),
	("Sales Invoice", "custom_cash_discount_journal_entry", "cash_discount_journal_entry", "Journal Entry"),
]

SKIP_KEYS = {"doctype", "name", "dt", "creation", "modified", "modified_by", "owner", "docstatus", "idx", "module"}


def execute():
	"""Carry the grillax cash discount account and Journal Entry links over to the ury fields.

	The cash discount Journal Entry hook reads `POS Profile.cash_discount_account`. A site that
	came from grillax has the account in `custom_cash_discount_account`, so the hook found
	nothing and booked no cash discount. Copy it (and the Journal Entry link on each Sales
	Invoice) wherever the ury field is still empty. Sites that never had grillax are untouched.
	"""
	for doctype, old_field, new_field, link_doctype in FIELDS:
		if not frappe.db.has_column(doctype, old_field):
			continue

		# Fixtures sync after post_model_sync patches, so the ury field may not exist yet.
		ensure_field(doctype, new_field)
		if not frappe.db.has_column(doctype, new_field):
			continue

		copy_query(doctype, old_field, new_field, link_doctype).run()


def copy_query(doctype, old_field, new_field, link_doctype):
	# A value is only copied while the record it links to still exists.
	table = frappe.qb.DocType(doctype)
	linked = frappe.qb.DocType(link_doctype)
	return (
		frappe.qb.update(table)
		.set(table[new_field], table[old_field])
		.where(IfNull(table[new_field], "") == "")
		.where(IfNull(table[old_field], "") != "")
		.where(table[old_field].isin(frappe.qb.from_(linked).select(linked.name)))
	)


def ensure_field(doctype, fieldname):
	if frappe.db.exists("Custom Field", f"{doctype}-{fieldname}"):
		return

	fixtures = frappe.get_file_json(frappe.get_app_path("ury", "fixtures", "custom_field.json"))
	definition = next((f for f in fixtures if f.get("dt") == doctype and f.get("fieldname") == fieldname), None)
	if definition:
		create_custom_field(doctype, {k: v for k, v in definition.items() if k not in SKIP_KEYS})
