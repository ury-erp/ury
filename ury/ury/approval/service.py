import hashlib
import json
import re

import frappe
from frappe import _
from frappe.utils import cstr, flt, get_time, now_datetime

from ury.ury.approval.config import control_enabled, get_approval_levels

OPEN_STATUSES = ("Pending", "Changes Requested")
FINAL_STATUSES = ("Approved", "Rejected", "Invalidated")
VOLATILE_FIELDS = {
	"modified",
	"modified_by",
	"creation",
	"owner",
	"idx",
	"docstatus",
	"status",
	"__islocal",
	"__onload",
	"__unsaved",
	"_liked_by",
	"_comments",
	"_assign",
	"_user_tags",
}
LIFECYCLE_FIELDS = {
	"Employee Advance": {
		"advance_account",
		"claimed_amount",
		"paid_amount",
		"pending_amount",
		"return_amount",
	},
	"Purchase Invoice": {"remarks"},
	"Payment Entry": {"base_total_allocated_amount", "total_allocated_amount"},
}


def _strip_volatile_fields(value, fieldnames, root=True):
	if isinstance(value, dict):
		if not root:
			value.pop("name", None)
		for fieldname in fieldnames:
			value.pop(fieldname, None)
		for nested in value.values():
			_strip_volatile_fields(nested, fieldnames, root=False)
	elif isinstance(value, list):
		for nested in value:
			_strip_volatile_fields(nested, fieldnames, root=False)


def _normalize_time_fields(meta, data):
	for field in meta.get("fields", {"fieldtype": "Time"}):
		value = data.get(field.fieldname)
		if value not in (None, ""):
			data[field.fieldname] = get_time(value).isoformat()


def _normalize_document_times(doc, data):
	_normalize_time_fields(doc.meta, data)
	for table in doc.meta.get_table_fields():
		child_meta = frappe.get_meta(table.options)
		for row in data.get(table.fieldname) or []:
			_normalize_time_fields(child_meta, row)


def _without_whole_number_suffixes(value):
	return re.sub(r"(?<![\d.])(\d+)\.0+(?!\d)", r"\1", value or "")


def _restore_native_purchase_rates(doc, data):
	if (
		doc.doctype not in {"Purchase Order", "Purchase Receipt", "Purchase Invoice"}
		or not doc.name
		or doc.get("__islocal")
		or not frappe.db.exists(doc.doctype, doc.name)
	):
		return
	child_doctype = f"{doc.doctype} Item"
	if not frappe.get_meta(child_doctype).has_field("last_purchase_rate"):
		return
	stored_rows = frappe.get_all(
		child_doctype,
		filters={"parent": doc.name},
		fields=["name", "last_purchase_rate"],
	)
	stored_rates = {row.name: row.last_purchase_rate for row in stored_rows}
	for row in data.get("items") or []:
		if row.get("name") in stored_rates and "last_purchase_rate" in row:
			row["last_purchase_rate"] = stored_rates[row["name"]]


def document_hash(doc, action="submit"):
	data = doc.as_dict()
	blank_word_fields = [
		fieldname
		for fieldname in ("in_words", "base_in_words")
		if doc.meta.has_field(fieldname) and not data.get(fieldname)
	]
	if (
		blank_word_fields
		and doc.name
		and not doc.get("__islocal")
		and frappe.db.exists(doc.doctype, doc.name)
	):
		stored_words = frappe.db.get_value(doc.doctype, doc.name, blank_word_fields, as_dict=True)
		for fieldname in blank_word_fields:
			data[fieldname] = stored_words.get(fieldname)
	if doc.doctype == "Purchase Receipt":
		for row in data.get("items") or []:
			row["received_stock_qty"] = 0
	_restore_native_purchase_rates(doc, data)
	if (
		doc.doctype == "Payment Entry"
		and data.get("remarks")
		and doc.name
		and not doc.get("__islocal")
		and frappe.db.exists(doc.doctype, doc.name)
	):
		stored = frappe.db.get_value(doc.doctype, doc.name, ["docstatus", "remarks"], as_dict=True)
		if stored.docstatus == 0 and _without_whole_number_suffixes(
			data["remarks"]
		) == _without_whole_number_suffixes(stored.remarks):
			data["remarks"] = stored.remarks
	if doc.meta.has_field("set_posting_time") and not doc.get("set_posting_time"):
		data.pop("posting_date", None)
		data.pop("posting_time", None)
	_normalize_document_times(doc, data)
	data.pop("doctype", None)
	_strip_volatile_fields(data, VOLATILE_FIELDS | LIFECYCLE_FIELDS.get(doc.doctype, set()))
	payload = json.dumps(
		{"document": data, "action": action}, sort_keys=True, default=str, separators=(",", ":")
	)
	return hashlib.sha256(payload.encode()).hexdigest()


def request_approval(doc, control_type, branch, action="submit", levels=None, amount=None, details=None):
	if not doc.name:
		doc.set_new_name()
	version_hash = document_hash(doc, action)
	levels = levels or get_approval_levels(branch, control_type, doc)
	if not levels:
		frappe.throw(_("No approvers are configured for this request"))
	_lock_branch(branch)
	existing = _latest_request(doc.doctype, doc.name, control_type, action)
	if existing and existing.status in OPEN_STATUSES:
		return _update_open_request(existing, doc, branch, version_hash, levels, amount, details)
	if existing and existing.status == "Approved" and existing.document_version_hash == version_hash:
		return existing
	if existing and existing.status == "Approved":
		_set_status(
			existing, "Invalidated", "cancel", "Document version changed after approval", release=False
		)
	request_doc = frappe.get_doc(
		{
			"doctype": "URY Approval Request",
			"reference_doctype": doc.doctype,
			"reference_name": doc.name,
			"control_type": control_type,
			"action": action,
			"branch": branch,
			"requester": frappe.session.user,
			"status": "Pending",
			"current_level": levels[0]["level"],
			"requested_amount": amount,
			"document_version_hash": version_hash,
			"approval_plan": json.dumps(levels, sort_keys=True),
			"details": details,
			"created_at": now_datetime(),
		}
	)
	request_doc.flags.ury_approval_internal = True
	request_doc.insert(ignore_permissions=True)
	_append_log(request_doc, "submit")
	_notify_status_change(request_doc, None, "Pending")
	return request_doc


def _update_open_request(request_doc, doc, branch, version_hash, levels, amount, details):
	old_status = request_doc.status
	changed = request_doc.document_version_hash != version_hash
	approval_plan = json.dumps(levels, sort_keys=True)
	route_changed = request_doc.approval_plan != approval_plan
	request_doc.document_version_hash = version_hash
	request_doc.branch = branch
	request_doc.requested_amount = amount
	request_doc.details = details
	request_doc.approval_plan = approval_plan
	if changed or route_changed:
		request_doc.current_level = levels[0]["level"]
		if request_doc.status == "Changes Requested":
			request_doc.status = "Pending"
	request_doc.flags.ury_approval_internal = True
	request_doc.save(ignore_permissions=True)
	if old_status != request_doc.status:
		_append_log(request_doc, "submit", "Changes requested document resubmitted")
	elif route_changed:
		_append_log(request_doc, "submit", "Approval route recalculated")
	if old_status != request_doc.status or route_changed:
		_notify_status_change(request_doc, old_status, request_doc.status, level_changed=route_changed)
	return request_doc


def assert_approved(doc, control_type, action="submit"):
	version_hash = document_hash(doc, action)
	request_doc = _latest_request(doc.doctype, doc.name, control_type, action)
	if (
		not request_doc
		or request_doc.status != "Approved"
		or request_doc.document_version_hash != version_hash
	):
		frappe.throw(
			_("{0} approval is required for {1} {2}").format(
				control_type.replace("_", " ").title(), doc.doctype, doc.name
			),
			frappe.PermissionError,
		)
	return request_doc


def invalidate_requests(doc, control_type=None, action="submit", remarks=None, force=False):
	filters = {
		"reference_doctype": doc.doctype,
		"reference_name": doc.name,
		"action": action,
		"status": ["in", ["Pending", "Approved", "Changes Requested"]],
	}
	if control_type:
		filters["control_type"] = control_type
	version_hash = document_hash(doc, action)
	for row in frappe.get_all("URY Approval Request", filters=filters):
		request_doc = frappe.get_doc("URY Approval Request", row.name)
		if force or request_doc.document_version_hash != version_hash:
			_set_status(request_doc, "Invalidated", "cancel", remarks or "Document version changed")


@frappe.whitelist(methods=["GET"])
def get_document_approvals(reference_doctype: str, reference_name: str, action: str = "submit"):
	document = frappe.get_doc(reference_doctype, reference_name)
	if not frappe.has_permission(reference_doctype, ptype="read", doc=document):
		frappe.throw(
			_("You do not have permission to read {0} {1}").format(reference_doctype, reference_name),
			frappe.PermissionError,
		)

	rows = frappe.get_all(
		"URY Approval Request",
		filters={
			"reference_doctype": reference_doctype,
			"reference_name": reference_name,
			"action": action,
		},
		fields=["name"],
		order_by="creation desc",
	)
	requests = []
	seen_controls = set()
	for row in rows:
		request_doc = frappe.get_doc("URY Approval Request", row.name)
		if request_doc.control_type in seen_controls:
			continue
		seen_controls.add(request_doc.control_type)
		# Old requests must not block the form once purchase total approval is off.
		if request_doc.control_type == "purchase_total" and not control_enabled(
			request_doc.branch, "purchase_total"
		):
			continue
		levels = json.loads(request_doc.approval_plan)
		level = next(
			(item for item in levels if item["level"] == request_doc.current_level),
			{},
		)
		next_level = next(
			(item for item in levels if item["level"] > request_doc.current_level),
			{},
		)
		action_allowed = (action == "submit" and document.docstatus == 0) or (
			action == "cancel" and document.docstatus == 1
		)
		can_decide = action_allowed and request_doc.status in OPEN_STATUSES
		if can_decide:
			try:
				_validate_approver(request_doc)
			except frappe.PermissionError:
				can_decide = False
				frappe.local.message_log = []
		requests.append(
			{
				"name": request_doc.name,
				"control_type": request_doc.control_type,
				"status": request_doc.status,
				"current_level": request_doc.current_level,
				"total_levels": max((item["level"] for item in levels), default=request_doc.current_level),
				"approver_role": level.get("approver_role"),
				"approver_user": level.get("approver_user"),
				"next_approver_role": next_level.get("approver_role"),
				"next_approver_user": next_level.get("approver_user"),
				"requested_amount": request_doc.requested_amount,
				"branch": request_doc.branch,
				"price_comparisons": _price_comparison_details(request_doc, document),
				"is_open": request_doc.status in OPEN_STATUSES,
				"can_decide": can_decide,
				"is_requester": request_doc.requester == frappe.session.user,
			}
		)
	return requests


def _price_comparison_details(request_doc, document):
	if request_doc.control_type != "purchase_price" or not request_doc.details:
		return None
	try:
		details = json.loads(request_doc.details)
	except (TypeError, ValueError):
		return []
	if not isinstance(details, list):
		return []
	item_rows = {row.name: row for row in document.get("items") or []}
	for comparison in details:
		if not isinstance(comparison, dict):
			continue
		row = item_rows.get(comparison.get("item_row"))
		if not row:
			row = next(
				(
					item
					for item in document.get("items") or []
					if item.item_code == comparison.get("item_code")
				),
				None,
			)
		comparison.setdefault("currency", document.get("currency"))
		if row:
			comparison.setdefault("item_name", row.get("item_name"))
			comparison.setdefault("quantity", row.get("qty"))
			comparison.setdefault("uom", row.get("uom"))
	return details


@frappe.whitelist(methods=["POST"])
def decide_approval(request_name, action, remarks=None):
	if action not in {"approve", "reject"}:
		frappe.throw(_("Unsupported approval action"))
	if action == "reject" and not cstr(remarks).strip():
		frappe.throw(_("Enter remarks to reject this request"), title=_("Remarks Missing"))
	request_doc = frappe.get_doc("URY Approval Request", request_name)
	if request_doc.status not in OPEN_STATUSES:
		frappe.throw(_("Only an open approval request can be decided"))
	_validate_approver(request_doc)
	old_status = request_doc.status
	old_level = request_doc.current_level
	levels = json.loads(request_doc.approval_plan)
	current_index = next(
		(index for index, level in enumerate(levels) if level["level"] == request_doc.current_level),
		None,
	)
	if current_index is None:
		frappe.throw(_("The current approval level is not present in the approval plan"))
	if action == "approve":
		if current_index + 1 < len(levels):
			request_doc.current_level = levels[current_index + 1]["level"]
		else:
			request_doc.status = "Approved"
			request_doc.decided_at = now_datetime()
	else:
		request_doc.status = "Rejected"
		request_doc.decided_at = now_datetime()
	request_doc.flags.ury_approval_internal = True
	request_doc.save(ignore_permissions=True)
	if frappe.session.user == request_doc.requester and action == "approve":
		remarks = (remarks or "") + _(" [Self-approved by requester]")
	_append_log(request_doc, action, remarks)
	if old_status != request_doc.status or old_level != request_doc.current_level:
		_notify_status_change(
			request_doc,
			old_status,
			request_doc.status,
			remarks=remarks,
			level_changed=old_level != request_doc.current_level,
		)
	if action == "approve" and request_doc.status == "Approved":
		from ury.ury.approval.master_data import apply_approved_change

		apply_approved_change(request_doc)
	if action == "reject":
		from ury.ury.approval.budget import release_for_request
		from ury.ury.approval.master_data import reject_change

		reject_change(request_doc)
		release_for_request(request_doc)
	_publish_status_change(request_doc)
	return request_doc


@frappe.whitelist(methods=["POST"])
def cancel_approval(request_name, remarks=None):
	request_doc = frappe.get_doc("URY Approval Request", request_name)
	if frappe.session.user != request_doc.requester and "System Manager" not in frappe.get_roles():
		frappe.throw(_("Only the requester can cancel this approval request"), frappe.PermissionError)
	_set_status(request_doc, "Invalidated", "cancel", remarks)
	return request_doc


def _validate_approver(request_doc):
	user = frappe.session.user
	if not frappe.db.get_value("User", user, "enabled"):
		frappe.throw(_("Disabled users cannot decide approval requests"), frappe.PermissionError)
	levels = json.loads(request_doc.approval_plan)
	level = next((row for row in levels if row["level"] == request_doc.current_level), None)
	if not level:
		frappe.throw(_("No approver configured for the current level"), frappe.PermissionError)
	allowed = user == level.get("approver_user") or (
		level.get("approver_role") and level["approver_role"] in frappe.get_roles(user)
	)
	if not allowed and request_doc.get("escalated_to_level"):
		escalated = next(
			(row for row in levels if row["level"] == request_doc.escalated_to_level),
			None,
		)
		if escalated:
			allowed = user == escalated.get("approver_user") or (
				escalated.get("approver_role") and escalated["approver_role"] in frappe.get_roles(user)
			)
	if not allowed:
		frappe.throw(_("You are not the configured approver for this level"), frappe.PermissionError)


def _set_status(request_doc, status, log_action, remarks=None, release=True):
	old_status = request_doc.status
	if old_status == status:
		return
	request_doc.status = status
	request_doc.decided_at = now_datetime() if status in FINAL_STATUSES else None
	request_doc.flags.ury_approval_internal = True
	request_doc.save(ignore_permissions=True)
	_append_log(request_doc, log_action, remarks)
	_notify_status_change(request_doc, old_status, status)
	_publish_status_change(request_doc)
	if release and status in {"Rejected", "Invalidated"}:
		from ury.ury.approval.budget import release_for_request

		release_for_request(request_doc)


def _append_log(request_doc, action, remarks=None):
	log_doc = frappe.get_doc(
		{
			"doctype": "URY Approval Log",
			"approval_request": request_doc.name,
			"requester": request_doc.requester,
			"approver": frappe.session.user if action != "submit" else None,
			"action": action,
			"action_at": now_datetime(),
			"remarks": remarks,
		}
	)
	log_doc.flags.ury_approval_internal = True
	log_doc.insert(ignore_permissions=True)


def _notify_status_change(request_doc, old_status, new_status, remarks=None, level_changed=False):
	if old_status == new_status and not level_changed:
		return
	recipients = {request_doc.requester}
	if new_status == "Pending":
		levels = json.loads(request_doc.approval_plan)
		level = next((row for row in levels if row["level"] == request_doc.current_level), {})
		if level.get("approver_user"):
			recipients.add(level["approver_user"])
		if level.get("approver_role"):
			recipients.update(
				frappe.get_all("Has Role", filters={"role": level["approver_role"]}, pluck="parent")
			)
	subject = _("Approval {0}: {1} {2}").format(
		new_status, request_doc.reference_doctype, request_doc.reference_name
	)
	if new_status == "Rejected" and remarks:
		subject = _("{0}. Remarks: {1}").format(subject, remarks)
	for user in recipients:
		if not user or not frappe.db.get_value("User", user, "enabled"):
			continue
		frappe.get_doc(
			{
				"doctype": "Notification Log",
				"type": "Alert",
				"document_type": request_doc.reference_doctype,
				"document_name": request_doc.reference_name,
				"for_user": user,
				"from_user": frappe.session.user,
				"subject": subject,
			}
		).insert(ignore_permissions=True)
	from ury.ury.approval.notifications import send_approval_event

	event = "pending" if new_status == "Pending" else new_status.lower()
	send_approval_event(request_doc, event, remarks=remarks)


def _publish_status_change(request_doc):
	frappe.publish_realtime(
		"ury_approval_status_changed",
		{
			"reference_doctype": request_doc.reference_doctype,
			"reference_name": request_doc.reference_name,
			"control_type": request_doc.control_type,
			"status": request_doc.status,
			"current_level": request_doc.current_level,
			"request_name": request_doc.name,
		},
	)


def _latest_request(reference_doctype, reference_name, control_type, action):
	rows = frappe.get_all(
		"URY Approval Request",
		filters={
			"reference_doctype": reference_doctype,
			"reference_name": reference_name,
			"control_type": control_type,
			"action": action,
		},
		order_by="creation desc",
		limit=1,
	)
	return frappe.get_doc("URY Approval Request", rows[0].name) if rows else None


def _lock_branch(branch):
	frappe.qb.get_query("Branch", fields=["name"], filters={"name": branch}, for_update=True).run()
