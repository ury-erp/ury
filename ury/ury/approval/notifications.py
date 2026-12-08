import json
from collections import defaultdict

import frappe
from frappe.utils import flt, get_url_to_form, now_datetime, nowdate


def send_approval_event(request_doc, event, remarks=None):
	recipients = _recipients_for_event(request_doc, event)
	for recipient in recipients:
		dedupe_key = (
			f"{request_doc.name}:{event}:{request_doc.current_level}:{recipient['recipient_name'].lower()}"
		)
		_deliver(request_doc, event, recipient, dedupe_key, remarks=remarks)


def _recipients_for_event(request_doc, event):
	levels = json.loads(request_doc.approval_plan)
	current_level = (
		request_doc.get("escalated_to_level") if event == "escalation" else request_doc.current_level
	)
	current_level = current_level or request_doc.current_level
	level = next((row for row in levels if row["level"] == current_level), {})
	recipients = []
	if event in {"pending", "approved", "rejected", "backdated", "reminder", "escalation", "digest"}:
		if event in {"approved", "rejected"}:
			recipients.append(
				{"recipient_name": request_doc.requester, "recipient_user": request_doc.requester}
			)
		else:
			recipients.append(
				{
					"recipient_name": level.get("approver_user") or level.get("approver_role"),
					"recipient_user": level.get("approver_user"),
				}
			)
	config = frappe.get_cached_doc("Branch", request_doc.branch)
	for row in config.get("custom_ury_notification_rules") or []:
		if not row.enabled or row.event != event:
			continue
		if row.control_type and row.control_type != request_doc.control_type:
			continue
		recipients.append(
			{
				"recipient_name": row.telegram_recipient or row.approver_user or row.approver_role,
				"recipient_user": row.approver_user,
			}
		)
	available = _configured_recipients()
	unique = {}
	for recipient in recipients:
		name = (recipient.get("recipient_name") or "").strip()
		key = name.lower()
		if name and key in available:
			unique[key] = {**recipient, "recipient_name": available[key]}
	return list(unique.values())


def _configured_recipients():
	if not frappe.db.table_exists("Integration Settings"):
		return {}
	settings = frappe.get_all(
		"Integration Settings",
		filters={"service": "telegram", "is_active": 1},
		fields=["name"],
		order_by="is_default desc, modified desc",
		limit=1,
	)
	if not settings:
		return {}
	doc = frappe.get_doc("Integration Settings", settings[0].name)
	return {
		(row.recipient_name or "").strip().lower(): (row.recipient_name or "").strip()
		for row in doc.recipients
		if (row.recipient_name or "").strip() and (row.recipient_id or "").strip()
	}


def _deliver(request_doc, event, recipient, dedupe_key, remarks=None, message=None):
	if frappe.db.exists("URY Approval Delivery", {"dedupe_key": dedupe_key}):
		return
	delivery = frappe.get_doc(
		{
			"doctype": "URY Approval Delivery",
			"approval_request": request_doc.name,
			"event": event,
			"recipient_user": recipient.get("recipient_user"),
			"recipient_name": recipient["recipient_name"],
			"channel": "Telegram",
			"status": "Pending",
			"dedupe_key": dedupe_key,
			"attempts": 0,
		}
	)
	delivery.insert(ignore_permissions=True)
	_send_delivery(delivery, request_doc, remarks=remarks, message=message)
	return delivery


def _send_delivery(delivery, request_doc, remarks=None, message=None):
	from huf.ai.tools.telegram import handle_send_message

	delivery.attempts = (delivery.attempts or 0) + 1
	text = message or _message(request_doc, delivery.event, remarks)
	try:
		response = handle_send_message(recipient_name=delivery.recipient_name, text=text)
		payload = json.loads(response)
		if not payload.get("success"):
			raise ValueError(payload.get("error") or "Telegram delivery failed")
		delivery.status = "Sent"
		delivery.provider_response = response
		delivery.sent_at = now_datetime()
		delivery.error = None
	except Exception as exc:
		delivery.status = "Failed"
		delivery.error = str(exc)[:1000]
		delivery.provider_response = response if "response" in locals() else None
	delivery.save(ignore_permissions=True)


def _message(request_doc, event, remarks=None):
	if request_doc.control_type == "purchase_price":
		return _purchase_price_message(request_doc, event, remarks)
	link = get_url_to_form(request_doc.reference_doctype, request_doc.reference_name)
	lines = [
		f"URY approval {event}: {request_doc.reference_doctype} {request_doc.reference_name}",
		f"Control: {request_doc.control_type}; Branch: {request_doc.branch}",
		f"Status: {request_doc.status}; Level: {request_doc.current_level}",
	]
	if request_doc.requested_amount:
		lines.append(f"Amount: {request_doc.requested_amount}")
	if remarks:
		lines.append(f"Remarks: {remarks}")
	lines.append(link)
	return "\n".join(lines)


def _purchase_price_message(request_doc, event, remarks=None):
	link = get_url_to_form(request_doc.reference_doctype, request_doc.reference_name)
	if event in {"approved"}:
		header = "PURCHASE PRICE APPROVED"
	elif event in {"rejected"}:
		header = "PURCHASE PRICE REJECTED"
	elif event in {"pending", "price_hike", "high_impact"}:
		header = "PURCHASE PRICE APPROVAL REQUIRED"
	else:
		header = f"PURCHASE PRICE {event.upper()}"

	lines = [
		header,
		f"Transaction: {request_doc.reference_doctype} {request_doc.reference_name}",
		f"Branch: {request_doc.branch}",
	]

	details = []
	if request_doc.details:
		try:
			parsed = json.loads(request_doc.details)
			if isinstance(parsed, list):
				details = parsed
		except (TypeError, ValueError):
			details = []

	levels = []
	if request_doc.approval_plan:
		try:
			parsed = json.loads(request_doc.approval_plan)
			if isinstance(parsed, list):
				levels = parsed
		except (TypeError, ValueError):
			levels = []
	current_level = next(
		(level for level in levels if level.get("level") == request_doc.current_level), {}
	)

	for row in details:
		if not isinstance(row, dict):
			continue
		item = row.get("item_code") or "Item"
		item_name = row.get("item_name")
		if item_name and item_name != item:
			item = f"{item} ({item_name})"
		reference_rate = flt(row.get("reference_rate"))
		rate = flt(row.get("rate"))
		difference = flt(row.get("difference"))
		percentage = flt(row.get("percentage"))
		reference_source = row.get("reference_source") or "Price List"
		lines.append("")
		lines.append(f"Item: {item}")
		lines.append(f"Reference Price: {reference_rate}")
		lines.append(f"Reference Source: {reference_source}")
		lines.append(f"Current Purchase Rate: {rate}")
		lines.append(f"Price Increase: {difference} ({percentage:.2f}%)")
		if row.get("inherited_from"):
			inherited = row["inherited_from"]
			lines.append(
				f"Approval inherited from: {inherited.get('source_doctype')} {inherited.get('source_document')}"
			)
		else:
			lines.append(f"Approval Level: Level {row.get('approval_level')}")
			if current_level.get("approver_role"):
				lines.append(f"Approver: {current_level['approver_role']}")

	if remarks:
		lines.append("")
		lines.append(f"Remarks: {remarks}")
	lines.append("")
	lines.append(link)
	return "\n".join(lines)


def send_purchase_return_alert(doc):
	if not doc.get("is_return"):
		return
	from ury.ury.approval.documents import approval_branch

	settings = frappe.get_cached_doc("URY Approval Settings")
	branch = approval_branch(doc) or settings.default_approval_branch
	request_doc = frappe._dict(
		name=None,
		reference_doctype=doc.doctype,
		reference_name=doc.name,
		control_type="purchase_return",
		branch=branch,
		requester=doc.owner,
		status="Submitted",
		current_level=1,
		approval_plan="[]",
		requested_amount=doc.get("base_grand_total"),
	)
	role = settings.master_data_approver_role
	recipients = [{"recipient_name": role, "recipient_user": None}]
	recipients.extend(_recipients_for_event(request_doc, "purchase_return"))
	available = _configured_recipients()
	seen = set()
	for recipient in recipients:
		key = (recipient.get("recipient_name") or "").lower()
		if not key or key not in available or key in seen:
			continue
		seen.add(key)
		recipient["recipient_name"] = available[key]
		_deliver(
			request_doc,
			"purchase_return",
			recipient,
			f"{doc.name}:purchase_return:{key}",
			message=f"Purchase return submitted: {doc.doctype} {doc.name}\nBranch: {branch}",
		)


def process_pending_escalations():
	now = now_datetime()
	rows = frappe.get_all(
		"URY Approval Request",
		filters={"status": ["in", ["Pending", "Changes Requested"]]},
		fields=["name", "created_at"],
	)
	for row in rows:
		request_doc = frappe.get_doc("URY Approval Request", row.name)
		age_hours = (now - request_doc.created_at).total_seconds() / 3600
		if age_hours >= 24 and not request_doc.last_reminder_at:
			send_approval_event(request_doc, "reminder")
			request_doc.last_reminder_at = now
			request_doc.flags.ury_approval_internal = True
			request_doc.save(ignore_permissions=True)
		if age_hours < 48 or request_doc.escalated_at:
			continue
		levels = json.loads(request_doc.approval_plan)
		next_level = next((row for row in levels if row["level"] > request_doc.current_level), None)
		request_doc.escalated_from_level = request_doc.current_level
		request_doc.escalated_to_level = next_level["level"] if next_level else None
		request_doc.escalated_at = now
		request_doc.flags.ury_approval_internal = True
		request_doc.save(ignore_permissions=True)
		send_approval_event(request_doc, "escalation")


def send_pending_digests():
	groups = defaultdict(list)
	rows = frappe.get_all(
		"URY Approval Request",
		filters={"status": ["in", ["Pending", "Changes Requested"]]},
		fields=["name"],
	)
	for row in rows:
		request_doc = frappe.get_doc("URY Approval Request", row.name)
		for recipient in _recipients_for_event(request_doc, "digest"):
			groups[recipient["recipient_name"].lower()].append((recipient, request_doc))
	for key, entries in groups.items():
		recipient, first_request = entries[0]
		lines = [f"URY pending approvals: {len(entries)} request(s)"]
		lines.extend(
			f"- {request_doc.reference_doctype} {request_doc.reference_name}: {get_url_to_form(request_doc.reference_doctype, request_doc.reference_name)}"
			for _, request_doc in entries[:10]
		)
		dedupe_key = f"digest:{nowdate()}:{key}"
		_deliver(first_request, "digest", recipient, dedupe_key, message="\n".join(lines))


def retry_failed_deliveries():
	rows = frappe.get_all(
		"URY Approval Delivery",
		filters={"status": "Failed", "attempts": ["<", 3]},
		fields=["name", "approval_request"],
		limit=100,
	)
	for row in rows:
		delivery = frappe.get_doc("URY Approval Delivery", row.name)
		request_doc = frappe.get_doc("URY Approval Request", row.approval_request)
		_send_delivery(delivery, request_doc)
