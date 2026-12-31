import frappe
from frappe import _

from ury.ury.approval.documents import approval_branch
from ury.ury.approval.service import assert_approved, request_approval


@frappe.whitelist(methods=["POST"])
def request_cancellation(reference_doctype: str, reference_name: str):
	doc = frappe.get_doc(reference_doctype, reference_name)
	if doc.docstatus != 1:
		frappe.throw(_("Only a submitted document can be sent for cancellation approval"))
	if not frappe.has_permission(reference_doctype, ptype="cancel", doc=doc):
		frappe.throw(_("You do not have permission to cancel this document"), frappe.PermissionError)
	settings = frappe.get_cached_doc("URY Approval Settings")
	if not settings.enable_cancellation_approval:
		frappe.throw(_("Cancellation approval is not enabled"), frappe.PermissionError)
	branch = approval_branch(doc) or settings.default_approval_branch
	if not branch:
		frappe.throw(_("Configure a Default Approval Branch for cancellation approvals"))
	levels = [{"level": 1, "approver_role": settings.cancellation_approver_role, "approver_user": None}]
	return request_approval(doc, "cancellation", branch, action="cancel", levels=levels)


def before_cancel(doc, method=None):
	settings = frappe.get_cached_doc("URY Approval Settings")
	if settings.enable_cancellation_approval:
		assert_approved(doc, "cancellation", action="cancel")
