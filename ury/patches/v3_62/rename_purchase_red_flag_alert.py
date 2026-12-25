import frappe

# The placeholder "purchase red flag alert" is renamed to "purchase hike alert".
# This patch moves any previously configured recipients from the old child table
# field to the new one and copies the enable flag.


def execute():
	if not frappe.db.table_exists("tabAlert Settings"):
		return

	settings = frappe.get_single("Alert Settings")
	old_enabled = settings.get("enable_purchase_red_flag_alert")
	old_recipients = settings.get("red_flag_alert_recipients") or []

	if old_enabled or old_recipients:
		settings.enable_purchase_hike_alert = 1 if old_enabled else 0
		for row in old_recipients:
			settings.append(
				"purchase_hike_alert_recipients",
				{
					"name1": row.name1,
					"chat_id": row.chat_id,
				},
			)
		settings.save(ignore_permissions=True)
