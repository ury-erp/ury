import frappe
import frappe.sessions

no_cache = 1


def get_context(context):
	context.csrf_token = frappe.sessions.get_csrf_token()
	# Manually commit the CSRF token here
	frappe.db.commit()  # nosemgrep
	return context
