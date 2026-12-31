import json
import re

import frappe
import frappe.sessions
from frappe import _
from frappe.utils import cint
from frappe.utils.telemetry import capture

no_cache = 1

SCRIPT_TAG_PATTERN = re.compile(r"\<script[^<]*\</script\>")
CLOSING_SCRIPT_TAG_PATTERN = re.compile(r"</script\>")


def get_payment_panels():
	"""Payment dialog panels registered by installed apps through the `ury_payment_panels` hook.

	Each hook entry is a dotted path to a function returning `{"name": ..., "script": "/assets/<app>/..."}`
	(or None to opt out). A broken entry is logged and skipped; it must never stop the POS from booting.
	"""
	panels = []
	for path in frappe.get_hooks("ury_payment_panels"):
		try:
			panel = frappe.get_attr(path)()
		except Exception:
			frappe.log_error(title=f"ury_payment_panels: {path}")
			continue
		if not isinstance(panel, dict) or not panel.get("name"):
			continue
		script = str(panel.get("script") or "")
		if script.startswith("/assets/") and ".." not in script:
			panels.append({"name": str(panel["name"]), "script": script})
	return panels


def get_context(context):
	csrf_token = frappe.sessions.get_csrf_token()
	# Manually commit the CSRF token here
	frappe.db.commit()  # nosemgrep

	if frappe.session.user == "Guest":
		boot = frappe.website.utils.get_boot_data()
	else:
		try:
			boot = frappe.sessions.get()
		except Exception as e:
			raise frappe.SessionBootFailed from e

	# add server_script_enabled in boot
	if "server_script_enabled" in frappe.conf:
		enabled = frappe.conf.server_script_enabled
	else:
		enabled = True
	boot["server_script_enabled"] = enabled
	boot["ury_payment_panels"] = get_payment_panels()

	boot_json = frappe.as_json(boot, indent=None, separators=(",", ":"))
	boot_json = SCRIPT_TAG_PATTERN.sub("", boot_json)

	boot_json = CLOSING_SCRIPT_TAG_PATTERN.sub("", boot_json)
	boot_json = json.dumps(boot_json)

	context.update(
		{
			"build_version": frappe.utils.get_build_version(),
			"boot": boot_json,
			"csrf_token": csrf_token,
			"dev_server": cint(getattr(frappe.local, "dev_server", 0)),
		}
	)
	return context


@frappe.whitelist(methods=["POST"])
def get_context_for_dev():
	if not frappe.conf.developer_mode:
		frappe.throw(_("This method is only meant for developer mode"))
	if "System Manager" not in frappe.get_roles():
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	return json.loads(get_boot())


def get_boot():
	try:
		boot = frappe.sessions.get()
	except Exception as e:
		raise frappe.SessionBootFailed from e

	boot["push_relay_server_url"] = frappe.conf.get("push_relay_server_url")
	boot["ury_payment_panels"] = get_payment_panels()
	boot_json = frappe.as_json(boot, indent=None, separators=(",", ":"))
	boot_json = SCRIPT_TAG_PATTERN.sub("", boot_json)

	boot_json = CLOSING_SCRIPT_TAG_PATTERN.sub("", boot_json)
	boot_json = json.dumps(boot_json)

	return boot_json