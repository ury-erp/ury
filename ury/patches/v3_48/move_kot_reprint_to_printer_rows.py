"""Move the POS Profile KOT reprint setup onto printer rows.

Track ``sa-kot-reprint-by-production-unit`` (decisions D3, D12, D13). KOT reprint is now
controlled only by ``URY Printer Settings`` rows (``custom_kot_reprint`` and
``custom_kot_reprint_format``). The POS Profile fields ``custom_enable_kot_reprint``,
``custom_reprint_kot_format``, ``custom_table_order_printer`` and
``custom_parcel_order_printer`` are hidden and no longer read.

For every POS Profile that had reprint switched on with a format, the old routing is
carried over so the site keeps reprinting where it did before:

- Parcel printer: a reprint row on the POS Profile (takeaway orders).
- Table printer: a reprint row on each URY Room of the profile's branch (dine-in).

An existing row for that printer is flagged; otherwise a row with only the reprint fields
is added. No other rows are touched, so bill-only and Production Unit rows keep their
behaviour. A parent that already has a reprint row for the printer is skipped, so the
patch is idempotent.

Rows are written directly (``db_set`` / ``db_insert``) instead of saving the parent, to
avoid parent validation and on_update side effects during migrate.
"""

import frappe

PRINTER_SETTINGS = "URY Printer Settings"
PARENTFIELD = "printer_settings"


def execute():
	if not frappe.db.has_column(PRINTER_SETTINGS, "custom_kot_reprint"):
		return
	if not frappe.db.has_column("POS Profile", "custom_enable_kot_reprint"):
		return

	profiles = frappe.get_all(
		"POS Profile",
		filters={"custom_enable_kot_reprint": 1},
		fields=[
			"name",
			"branch",
			"custom_reprint_kot_format",
			"custom_table_order_printer",
			"custom_parcel_order_printer",
		],
	)

	changed, skipped = [], []
	for profile in profiles:
		print_format = profile.custom_reprint_kot_format
		if not print_format or not (profile.custom_table_order_printer or profile.custom_parcel_order_printer):
			skipped.append(profile.name)
			continue

		if profile.custom_parcel_order_printer:
			if ensure_reprint_row("POS Profile", profile.name, profile.custom_parcel_order_printer, print_format):
				changed.append(f"POS Profile {profile.name}")

		if profile.custom_table_order_printer and profile.branch:
			for room in frappe.get_all("URY Room", filters={"branch": profile.branch}, pluck="name"):
				if ensure_reprint_row("URY Room", room, profile.custom_table_order_printer, print_format):
					changed.append(f"URY Room {room}")

	if changed or skipped:
		print(
			"KOT reprint moved to printer rows. Updated: {0}. Skipped profiles without a format or printers: {1}".format(
				", ".join(changed) or "none", ", ".join(skipped) or "none"
			)
		)


def ensure_reprint_row(parenttype, parent, printer, print_format):
	"""Make sure ``printer`` on ``parent`` takes KOT reprints. Returns True if a row changed."""
	if not frappe.db.exists("Network Printer Settings", printer):
		return False

	rows = frappe.get_all(
		PRINTER_SETTINGS,
		filters={"parenttype": parenttype, "parent": parent, "parentfield": PARENTFIELD, "printer": printer},
		fields=["name", "custom_kot_reprint", "custom_kot_reprint_format"],
		order_by="idx asc",
	)

	if any(row.custom_kot_reprint for row in rows):
		return False

	if rows:
		frappe.db.set_value(
			PRINTER_SETTINGS,
			rows[0].name,
			{
				"custom_kot_reprint": 1,
				"custom_kot_reprint_format": rows[0].custom_kot_reprint_format or print_format,
			},
			update_modified=False,
		)
		return True

	last_idx = frappe.get_all(
		PRINTER_SETTINGS,
		filters={"parenttype": parenttype, "parent": parent, "parentfield": PARENTFIELD},
		fields=["idx"],
		order_by="idx desc",
		limit=1,
	)
	# No "name": URY Printer Settings is autoincrement, so db_insert takes the next
	# sequence value.
	row = frappe.get_doc(
		{
			"doctype": PRINTER_SETTINGS,
			"parent": parent,
			"parenttype": parenttype,
			"parentfield": PARENTFIELD,
			"idx": (last_idx[0].idx if last_idx else 0) + 1,
			"printer": printer,
			"custom_kot_reprint": 1,
			"custom_kot_reprint_format": print_format,
		}
	)
	row.db_insert()
	return True
