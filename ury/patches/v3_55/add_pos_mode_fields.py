import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from ury.setup_customizations import get_pos_mode_fields, get_rider_fields


def execute():
	"""Add the POS mode, rider and reprint fields, and keep existing tills on Standard."""
	fields = get_pos_mode_fields()

	# Adding a column with a default fills existing rows with it, so the column is
	# first created without one: blank then means "never chosen".
	without_default = [
		{key: value for key, value in df.items() if not (key == "default" and df["fieldname"] == "custom_pos_mode")}
		for df in fields
	]
	if not frappe.db.exists("Custom Field", "POS Profile-custom_pos_mode"):
		create_custom_fields({"POS Profile": without_default}, update=True)

	# Only blank rows, so a rerun never resets a mode someone chose.
	frappe.db.sql(
		"""UPDATE `tabPOS Profile` SET custom_pos_mode = 'Standard'
		WHERE COALESCE(custom_pos_mode, '') = ''"""
	)

	create_custom_fields({"POS Profile": fields, "POS Invoice": get_rider_fields()}, update=True)
