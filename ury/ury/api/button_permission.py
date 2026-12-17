import frappe


@frappe.whitelist()
def cancel_check():
	"""Return whether the session user may cancel POS Invoices (DocType level).

	frappe.has_permission() returns a bool and only raises when throw=True.
	Callers (Desk ury_order.js, urypos, Serve) compare the result to a strict true.
	"""
	return bool(frappe.has_permission("POS Invoice", "cancel"))
