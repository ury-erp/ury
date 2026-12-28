import frappe


def publish_to_branch(branch, event, message=None, **kwargs):
	"""Publish a realtime event only to the users listed in the branch."""
	users = frappe.get_all("URY User", filters={"parent": branch, "parenttype": "Branch"}, pluck="user")
	for user in users:
		frappe.publish_realtime(event, message, user=user, **kwargs)


def publish_to_invoice_branch(invoice, event, message=None, **kwargs):
	branch = invoice and frappe.db.get_value("POS Invoice", invoice, "branch")
	publish_to_branch(branch, event, message, **kwargs)
