import json

import frappe
from frappe.utils import now_datetime

from ury.ury.approval.documents import approval_branch
from ury.ury.approval.service import assert_approved, request_approval

SUPPORTED_DOCTYPES = {"Item", "Supplier", "BOM", "Product Bundle", "Item Price", "URY Menu", "Employee", "POS Profile"}


def validate(doc, method=None):
	if doc.doctype not in SUPPORTED_DOCTYPES or frappe.flags.get("ury_master_data_apply"):
		return
	settings = frappe.get_cached_doc("URY Approval Settings")
	if not settings.enable_master_data_approval:
		return
	if doc.doctype == "BOM" and doc.docstatus != 0:
		return
	branch = approval_branch(doc) or settings.default_approval_branch
	if not branch:
		frappe.throw("Configure a Default Approval Branch for master-data approvals")
	stored = None
	if not doc.get("__islocal") and doc.name and frappe.db.exists(doc.doctype, doc.name):
		stored = frappe.get_doc(doc.doctype, doc.name)
	if doc.get("__islocal") and doc.meta.has_field("disabled"):
		doc.disabled = 1
	role = _approver_role(doc, settings)
	payload = doc.as_dict()
	request_doc = request_approval(
		doc,
		"master_data",
		branch,
		levels=[{"level": 1, "approver_role": role, "approver_user": None}],
		details=json.dumps({"target_doctype": doc.doctype, "target_name": doc.name}),
	)
	values = {
		"target_doctype": doc.doctype,
		"target_name": doc.name,
		"action": "Create" if doc.get("__islocal") else "Update",
		"branch": branch,
		"company": doc.get("company") or frappe.db.get_value("Branch", branch, "company"),
		"status": "Pending",
		"payload": json.dumps(payload, default=str),
	}
	existing = frappe.db.exists("URY Master Data Change", {"approval_request": request_doc.name})
	if existing:
		change = frappe.get_doc("URY Master Data Change", existing)
		change.update(values)
		change.save(ignore_permissions=True)
	else:
		change = frappe.get_doc({"doctype": "URY Master Data Change", "approval_request": request_doc.name, **values})
		change.insert(ignore_permissions=True)
	if stored:
		doc.update(stored.as_dict())


def before_submit(doc, method=None):
	if doc.doctype != "BOM":
		return
	settings = frappe.get_cached_doc("URY Approval Settings")
	if settings.enable_master_data_approval:
		assert_approved(doc, "master_data")


def apply_approved_change(request_doc):
	if request_doc.control_type != "master_data" or request_doc.status != "Approved":
		return
	change = frappe.db.exists("URY Master Data Change", {"approval_request": request_doc.name, "status": "Pending"})
	if not change:
		return
	change = frappe.get_doc("URY Master Data Change", change)
	if change.target_doctype != "BOM":
		doc = frappe.get_doc(change.target_doctype, change.target_name)
		if change.action == "Create" and doc.meta.has_field("disabled"):
			doc.disabled = 0
		else:
			doc.update(json.loads(change.payload))
		doc.flags.ury_master_data_apply = True
		frappe.flags.ury_master_data_apply = True
		try:
			doc.save(ignore_permissions=True)
		finally:
			frappe.flags.ury_master_data_apply = False
	change.status = "Applied"
	change.applied_at = now_datetime()
	change.save(ignore_permissions=True)


def reject_change(request_doc):
	if request_doc.control_type != "master_data":
		return
	for row in frappe.get_all("URY Master Data Change", filters={"approval_request": request_doc.name, "status": "Pending"}):
		change = frappe.get_doc("URY Master Data Change", row.name)
		change.status = "Rejected"
		change.save(ignore_permissions=True)


def _approver_role(doc, settings):
	if doc.doctype in {"URY Menu", "Employee"}:
		return settings.operations_approver_role
	if doc.doctype == "Item Price" and doc.get("selling"):
		return settings.operations_approver_role
	return settings.master_data_approver_role
