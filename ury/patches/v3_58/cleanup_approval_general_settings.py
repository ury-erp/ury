import frappe

from ury.ury.approval.setup import create_approval_custom_fields


def execute():
	create_approval_custom_fields()
	_hide_obsolete_branch_fields()


def _hide_obsolete_branch_fields():
	fieldnames = (
		"custom_ury_allow_self_approval",
		"custom_ury_allow_within_budget_self_approval",
		"custom_ury_buying_price_list",
		"custom_ury_expense_approval_levels",
	)
	for fieldname in fieldnames:
		name = frappe.db.get_value("Custom Field", {"dt": "Branch", "fieldname": fieldname})
		if not name:
			continue
		doc = frappe.get_doc("Custom Field", name)
		doc.hidden = 1
		doc.description = (
			"This setting is no longer used by URY Approval Control and is retained for historical data only."
		)
		doc.flags.ignore_validate = True
		doc.save(ignore_permissions=True)
