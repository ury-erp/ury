# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe.utils import cint

DINE_IN = "Dine In"


def get_profile_bill_copies(pos_profile):
	"""Return the bill copy count configured on a POS Profile.

	Returns 1 when the profile is missing, the option is off, or the custom
	fields are not migrated yet.
	"""
	if not pos_profile:
		return 1

	try:
		profile = frappe.db.get_value(
			"POS Profile",
			pos_profile,
			["custom_enable_multiple_prints", "custom_print_count"],
			as_dict=True,
		)
	except Exception as e:
		# Fields not migrated yet: treat the option as off. Any other DB error propagates.
		if not frappe.db.is_missing_column(e):
			raise
		return 1

	if not profile or not cint(profile.get("custom_enable_multiple_prints")):
		return 1

	return max(1, cint(profile.get("custom_print_count")))


def _is_takeaway_table(restaurant_table):
	if not restaurant_table:
		return False
	return cint(frappe.db.get_value("URY Table", restaurant_table, "is_take_away")) == 1


def get_bill_print_copies(doctype, name):
	"""Return the number of bill copies for a document.

	Only POS Invoice bills can have multiple copies. Dine In orders print one copy,
	except on takeaway tables (URY Table.is_take_away), which follow the profile setting
	whatever the stored order type is.
	"""
	if doctype != "POS Invoice" or not name:
		return 1

	invoice = frappe.db.get_value(
		"POS Invoice", name, ["order_type", "pos_profile", "restaurant_table"], as_dict=True
	)
	if not invoice:
		return 1

	if invoice.get("order_type") == DINE_IN and not _is_takeaway_table(invoice.get("restaurant_table")):
		return 1

	return get_profile_bill_copies(invoice.get("pos_profile"))
