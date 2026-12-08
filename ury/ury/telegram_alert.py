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


def _get_recipients() -> dict[str, str]:
	settings = frappe.get_doc("Alert Settings")
	return {
		(row.name1 or "").strip().lower(): (row.chat_id or "").strip()
		for row in settings.get("telegram_recipients") or []
		if (row.name1 or "").strip() and (row.chat_id or "").strip()
	}


def _resolve_chat_id(recipient_name: str | None = None, chat_id: str | None = None) -> str | None:
	if chat_id:
		return str(chat_id).strip()
	if not recipient_name:
		return None
	return _get_recipients().get(recipient_name.strip().lower())


def send_telegram_message(
	message=None,
	text=None,
	recipient_name=None,
	chat_id=None,
	parse_mode="Markdown",
):
	"""Send a Telegram message using URY Alert Settings.

	Compatible drop-in for the old HUF ``handle_send_message`` call:
	returns a JSON string with ``success`` and either ``results`` or ``error``.
	"""
	text = text or message
	if not text:
		return _error("text (or message) is required")

	token = _get_telegram_token()
	if not token:
		return _error("Telegram bot token not configured")

	target_chat_id = _resolve_chat_id(recipient_name, chat_id)
	if not target_chat_id:
		return _error("chat_id or recipient_name is required")

	url = f"{BASE_URL}{token}/sendMessage"
	payload = {
		"chat_id": target_chat_id,
		"text": text,
		"parse_mode": parse_mode,
	}

	try:
		response = requests.post(url, data=payload, timeout=5)
		try:
			data = response.json()
		except Exception:
			data = {"ok": False, "description": response.text or "Non-JSON response"}

		if response.status_code != 200 or not data.get("ok"):
			description = data.get("description", "Unknown Telegram API error")
			error_code = data.get("error_code", "?")
			error_msg = f"Telegram API error {error_code}: {description}"
			frappe.log_error("Telegram Notification Error", error_msg)
			return _error(error_msg)

		return json.dumps({"success": True, "results": data.get("result")}, default=str)
	except requests.exceptions.Timeout:
		error_msg = "Telegram sendMessage timed out"
		frappe.log_error("Telegram Notification Error", error_msg)
		return _error(error_msg)
	except Exception as exc:
		error_msg = f"Telegram sendMessage error: {str(exc)}"
		frappe.log_error("Telegram Notification Error", error_msg)
		return _error(error_msg)
