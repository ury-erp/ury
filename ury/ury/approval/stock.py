import frappe

from ury.ury.approval.documents import approval_branch
from ury.ury.approval.service import assert_approved, request_approval

SUPPORTED_DOCTYPES = {"Stock Entry", "Stock Reconciliation", "Journal Entry"}


def validate(doc, method=None):
	if doc.doctype not in SUPPORTED_DOCTYPES or doc.docstatus != 0:
		return
	settings = frappe.get_cached_doc("URY Approval Settings")
	if not settings.enable_stock_approval:
		return
	branch = approval_branch(doc) or settings.default_approval_branch
	if not branch:
		frappe.throw("Configure a Default Approval Branch for stock approvals")
	levels = [{"level": 1, "approver_role": settings.stock_approver_role, "approver_user": None}]
	request_approval(doc, "stock", branch, levels=levels)
	doc.flags.ury_stock_approval_required = True


def before_submit(doc, method=None):
	settings = frappe.get_cached_doc("URY Approval Settings")
	if settings.enable_stock_approval and doc.flags.get("ury_stock_approval_required"):
		assert_approved(doc, "stock")
