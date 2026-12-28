import frappe.sessions

no_cache = 1


def get_context(context):
	# A session has no CSRF token until something asks for one. Without this the
	# page sends "None" and every POST from the kitchen screen is refused.
	context.csrf_token = frappe.sessions.get_csrf_token()
	return context
