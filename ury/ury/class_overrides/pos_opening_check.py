import frappe
from frappe import _
from frappe.utils import cint


def outdated_opening_check_enabled(pos_profile):
	"""Read the POS Profile flag. A missing value (unset, or column not migrated) is off."""
	if not pos_profile:
		return False
	return bool(cint(frappe.get_cached_doc("POS Profile", pos_profile).get("validate_outdated_pos_opening")))


def validate_single_open_opening_entry(pos_profile):
	"""ERPNext's SalesInvoice.validate_pos_opening_entry without the outdated-date check.

	Missing and multiple open entries still block the invoice.
	"""
	opening_entries = frappe.get_all(
		"POS Opening Entry",
		fields=["name"],
		filters={"pos_profile": pos_profile, "status": "Open"},
		limit=2,
	)
	if not opening_entries:
		frappe.throw(
			title=_("POS Opening Entry Missing"),
			msg=_("No open POS Opening Entry found for POS Profile {0}.").format(frappe.bold(pos_profile)),
		)
	if len(opening_entries) > 1:
		frappe.throw(
			title=_("Multiple POS Opening Entry"),
			msg=_(
				"POS Profile - {0} has multiple open POS Opening Entries. Please close or cancel the existing entries before proceeding."
			).format(pos_profile),
		)
