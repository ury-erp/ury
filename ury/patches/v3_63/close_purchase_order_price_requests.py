import frappe

from ury.ury.approval.service import OPEN_STATUSES, _set_status


def execute():
	"""Close waiting Purchase Order price requests. The price is now checked on the receipt."""
	names = frappe.get_all(
		"URY Approval Request",
		filters={
			"reference_doctype": "Purchase Order",
			"control_type": "purchase_price",
			"status": ["in", list(OPEN_STATUSES)],
		},
		pluck="name",
	)
	for name in names:
		_set_status(
			frappe.get_doc("URY Approval Request", name),
			"Invalidated",
			"cancel",
			"Purchase Orders no longer need price approval",
		)
