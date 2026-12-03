"""
Clean no_of_pax field in Sales Invoice before schema migration.

This patch ensures that the custom no_of_pax field (Int type) can be migrated
from varchar to int without data truncation errors. It converts NULL and empty
string values to 0 before the ALTER TABLE runs.
"""

import frappe


def execute():
	"""Set NULL/empty no_of_pax values to 0 to allow varchar->int migration."""
	if not frappe.db.table_exists("Sales Invoice"):
		return

	# Check if column exists and is varchar (pre-migration state)
	column_info = frappe.db.sql(
		"""
		SELECT COLUMN_TYPE
		FROM information_schema.COLUMNS
		WHERE TABLE_SCHEMA = %s
		  AND TABLE_NAME = 'tabSales Invoice'
		  AND COLUMN_NAME = 'no_of_pax'
		""",
		frappe.conf.db_name,
		as_dict=True,
	)

	if not column_info:
		# Column doesn't exist yet, nothing to clean
		return

	column_type = column_info[0].get("COLUMN_TYPE", "").lower()

	# Only clean if it's still varchar (hasn't been migrated yet)
	if "varchar" in column_type or "char" in column_type:
		frappe.db.sql(
			"""
			UPDATE `tabSales Invoice`
			SET no_of_pax = '0'
			WHERE no_of_pax IS NULL OR no_of_pax = ''
			"""
		)
		frappe.db.commit()
