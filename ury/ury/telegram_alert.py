import json

import requests

import frappe


BASE_URL = "https://api.telegram.org/bot"


def _error(msg: str) -> str:
	return json.dumps({"success": False, "error": msg}, default=str)


def _get_telegram_token() -> str | None:
	settings = frappe.get_doc("Alert Settings")
	token = settings.get_password("telegram_token") if settings.telegram_token else None
	return token or frappe.conf.get("telegram_token")


def _get_recipients(table_field: str | None = None) -> dict[str, str]:
	settings = frappe.get_doc("Alert Settings")
	if table_field:
		rows = frappe.get_all(
			"Telegram Notification Recipients",
			filters={"parent": settings.name, "parenttype": "Alert Settings", "parentfield": table_field},
			fields=["name1", "chat_id"],
		)
		return {
			(row.name1 or "").strip().lower(): (row.chat_id or "").strip()
			for row in rows
			if (row.name1 or "").strip() and (row.chat_id or "").strip()
		}
	return {
		(row.name1 or "").strip().lower(): (row.chat_id or "").strip()
		for row in settings.get("telegram_recipients") or []
		if (row.name1 or "").strip() and (row.chat_id or "").strip()
	}


def _resolve_chat_id(
	recipient_name: str | None = None,
	chat_id: str | None = None,
	table_field: str | None = None,
) -> str | None:
	if chat_id:
		return str(chat_id).strip()
	if not recipient_name:
		return None
	recipients = _get_recipients(table_field=table_field)
	return recipients.get(recipient_name.strip().lower())


def _send_to_chat(token: str, chat_id: str, text: str, parse_mode: str = "Markdown"):
	url = f"{BASE_URL}{token}/sendMessage"
	payload = {
		"chat_id": chat_id,
		"text": text,
		"parse_mode": parse_mode,
	}
	response = requests.post(url, data=payload, timeout=5)
	try:
		data = response.json()
	except Exception:
		data = {"ok": False, "description": response.text or "Non-JSON response"}

	if response.status_code != 200 or not data.get("ok"):
		description = data.get("description", "Unknown Telegram API error")
		error_code = data.get("error_code", "?")
		raise RuntimeError(f"Telegram API error {error_code}: {description}")

	return json.dumps({"success": True, "results": data.get("result")}, default=str)


def send_telegram_message(
	message=None,
	text=None,
	recipient_name=None,
	chat_id=None,
	table_field=None,
	parse_mode="Markdown",
):
	"""Send a Telegram message using URY Alert Settings.

	Single recipient mode (used by approval notifications):
	    send_telegram_message(recipient_name="Finance Head", text="...")

	Broadcast mode (used by operational alerts):
	    send_telegram_message(text="...", table_field="pos_closing_alert_recipients")

	Returns a JSON string with ``success`` and either ``results`` or ``error``,
	matching the old HUF ``handle_send_message`` response shape.
	"""
	text = text or message
	if not text:
		return _error("text (or message) is required")

	token = _get_telegram_token()
	if not token:
		return _error("Telegram bot token not configured")

	# Broadcast to every recipient in a configured child table.
	if table_field:
		recipients = _get_recipients(table_field=table_field)
		if not recipients:
			return _error(f"No Telegram recipients configured for {table_field}")
		last_response = None
		for _name, target_chat_id in recipients.items():
			try:
				last_response = _send_to_chat(token, target_chat_id, text, parse_mode=parse_mode)
			except Exception as exc:
				error_msg = f"Telegram sendMessage error: {str(exc)}"
				frappe.log_error("Telegram Notification Error", error_msg)
				return _error(error_msg)
		return last_response or _error("No recipients delivered")

	# Single recipient mode.
	target_chat_id = _resolve_chat_id(recipient_name, chat_id)
	if not target_chat_id:
		return _error("chat_id or recipient_name is required")

	try:
		return _send_to_chat(token, target_chat_id, text, parse_mode=parse_mode)
	except requests.exceptions.Timeout:
		error_msg = "Telegram sendMessage timed out"
		frappe.log_error("Telegram Notification Error", error_msg)
		return _error(error_msg)
	except Exception as exc:
		error_msg = f"Telegram sendMessage error: {str(exc)}"
		frappe.log_error("Telegram Notification Error", error_msg)
		return _error(error_msg)


def broadcast_telegram_alert(message, check_field=None, table_field=None, parse_mode="Markdown"):
	"""Grillax-compatible broadcast helper.

	If ``check_field`` is provided and not enabled in Alert Settings, the alert
	is skipped silently. The message is sent to every row in the child table
	identified by ``table_field``.
	"""
	if check_field and not frappe.db.get_single_value("Alert Settings", check_field):
		return
	if not table_field:
		raise ValueError("table_field is required for broadcast alerts")
	return send_telegram_message(text=message, table_field=table_field, parse_mode=parse_mode)
