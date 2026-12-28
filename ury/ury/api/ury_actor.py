import frappe
from frappe import _


def resolve_actor(actor=None):
	"""Return the user to check and record as having done an action.

	Endpoints that take `actor` are callable from the browser, so nobody but
	Administrator may name someone else.
	"""
	user = frappe.session.user
	if actor and actor != user and user != "Administrator":
		frappe.throw(_("You cannot act as another user."), frappe.PermissionError)
	return actor or user
