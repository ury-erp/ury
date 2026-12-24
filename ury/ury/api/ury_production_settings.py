import frappe
from frappe.utils import cint, flt

DEFAULT_FORECAST_WEEKS = ((1, 50.0), (2, 30.0), (3, 20.0))
MAX_FORECAST_WEEKS_AGO = 12
DEFAULT_DIP_DOWNLIFT_PERCENT = 20.0
MAX_DIP_DOWNLIFT_PERCENT = 90.0


def get_store_warehouse(company=None):
	"""Returns the Store warehouse, or None if not set.

	The setting is a site-wide Single, but a Store must belong to the same
	company as the plan it serves (ERPNext rejects cross-company transfers and
	Material Requests). When ``company`` is given and the configured Store
	belongs to another company, fall back to that company's own
	``Stores - <abbr>`` -- the same warehouse department Production Plans use
	as ``for_warehouse``.
	"""
	store = frappe.db.get_single_value("URY Production Settings", "store_warehouse")
	if not company:
		return store
	if store and frappe.db.get_value("Warehouse", store, "company") == company:
		return store
	abbr = frappe.get_cached_value("Company", company, "abbr")
	company_store = f"Stores - {abbr}" if abbr else None
	if company_store and frappe.db.exists("Warehouse", {"name": company_store, "company": company}):
		return company_store
	return store


def auto_production_plan_enabled():
	return bool(frappe.db.get_single_value("URY Production Settings", "enable_auto_production_plan"))


def sales_plan_backward_guard_mode():
	"""'Block' (default) or 'Warn' -- see URY Production Settings."""
	return frappe.db.get_single_value("URY Production Settings", "sales_plan_backward_guard") or "Block"


def require_active_menu_for_planning():
	"""Default on: sellable items must be on an enabled branch menu to be planned."""
	value = frappe.db.get_single_value("URY Production Settings", "require_active_menu_for_planning")
	return True if value is None else bool(int(value))


def get_sales_forecast_weeks():
	"""Configured (weeks_ago, weight) pairs for the Sales Plan forecast, sorted by weeks_ago.

	Read server-side with frappe.get_all so roles without access to the settings still get it.
	Falls back to DEFAULT_FORECAST_WEEKS when the table is empty.

	When ``sales_forecast_week_count`` (Number of Weeks) is set, only the first N pairs
	(lowest weeks_ago) are kept. Weights are then scaled so they total 100.
	A blank or 0 count uses all rows.
	"""
	rows = frappe.get_all(
		"URY Sales Forecast Week",
		filters={
			"parent": "URY Production Settings",
			"parenttype": "URY Production Settings",
			"parentfield": "sales_forecast_weeks",
		},
		fields=["weeks_ago", "weight"],
		order_by="weeks_ago asc",
	)
	weeks = []
	for row in rows:
		weeks_ago = cint(row.get("weeks_ago"))
		weight = flt(row.get("weight"))
		if weeks_ago < 1 or weight <= 0:
			continue
		weeks.append((weeks_ago, weight))
	weeks.sort(key=lambda pair: pair[0])
	weeks = weeks or list(DEFAULT_FORECAST_WEEKS)

	count = cint(frappe.db.get_single_value("URY Production Settings", "sales_forecast_week_count"))
	if count > 0:
		weeks = weeks[:count]

	total = sum(weight for _weeks_ago, weight in weeks)
	return [(weeks_ago, weight * 100.0 / total) for weeks_ago, weight in weeks]


def _stored_dip_downlift_percent():
	"""Raw stored value, or None when the field was never saved (get_single_value would return 0.0)."""
	value = frappe.db.get_singles_dict("URY Production Settings").get("dip_downlift_percent")
	return None if value is None or value == "" else value


def get_dip_downlift_percent():
	"""Default percent cut for a plan date marked as a dip day (0 to 90)."""
	value = _stored_dip_downlift_percent()
	if value is None:
		return DEFAULT_DIP_DOWNLIFT_PERCENT
	return min(max(flt(value), 0.0), MAX_DIP_DOWNLIFT_PERCENT)


def transfer_whole_day():
	"""True when one Store transfer covers all blocks, raised with the first plan."""
	value = frappe.db.get_single_value("URY Production Settings", "production_stock_transfer_rule")
	return value == "Whole Day with First Plan"


def transfer_in_purchase_uom():
	"""Store transfers move whole units of the Item's purchase UOM."""
	return bool(frappe.db.get_single_value("URY Production Settings", "transfer_in_purchase_uom"))


def buffer_all_purchases():
	"""Item Buffer Stock % is also added to hand-made purchases."""
	value = frappe.db.get_single_value("URY Production Settings", "add_buffer_stock_on")
	return value == "All Purchases"


def production_job_stale_minutes():
	"""Heartbeat staleness threshold (D17), not a total-runtime limit.

	A department Production Plan's execution attempt is recoverable only when
	its heartbeat has been stale for longer than this many minutes AND its
	recorded job is confirmed no longer running in the queue.
	"""
	value = frappe.db.get_single_value("URY Production Settings", "production_job_stale_minutes")
	return int(value) if value else 30


def get_max_buffer_stock_percent():
	"""Upper limit for Item Buffer Stock %; 100 when unset.

	Frappe returns 0.0 (not None) for a Percent single that was never saved, so
	a falsy value means "not configured", as for the other numeric settings here.
	"""
	value = frappe.db.get_single_value("URY Production Settings", "max_buffer_stock_percent")
	return float(value) if value else 100.0


def get_manufacture_trigger_time():
	"""Returns the configured manufacture trigger time:
	'On KOT Serve' (default), 'On KOT Create', or 'On Bill Print'.
	"""
	try:
		value = frappe.db.get_single_value("URY Production Settings", "manufacture_trigger_time")
	except Exception:
		value = None
	if not value:
		return "On KOT Serve"
	normalized = str(value).strip().lower()
	if normalized in ("on kot create", "kot create", "create"):
		return "On KOT Create"
	if normalized in ("on bill print", "bill print", "print"):
		return "On Bill Print"
	return "On KOT Serve"



PURCHASE_WAREHOUSE_STORE = "Store"
PURCHASE_WAREHOUSE_DEPARTMENT = "Department"


def purchase_request_warehouse_mode():
	"""'Store' (default) or 'Department': where Purchase Material Requests
	receive goods -- see URY Production Settings."""
	value = frappe.db.get_single_value("URY Production Settings", "purchase_request_warehouse")
	if value == "Department Warehouse":
		return PURCHASE_WAREHOUSE_DEPARTMENT
	return PURCHASE_WAREHOUSE_STORE


def use_store_stock_before_purchase():
	"""Department mode only. Default on: Store stock is transferred first and
	only the remainder is purchased into the department warehouse."""
	# get_single_value casts an unsaved Check to 0, which would read as "off"
	# on sites migrated before the field existed; read the raw Singles row so
	# "never saved" keeps the documented default of on.
	singles = frappe.qb.DocType("Singles")
	rows = (
		frappe.qb.from_(singles)
		.select(singles.value)
		.where(
			(singles.doctype == "URY Production Settings")
			& (singles.field == "use_store_stock_before_purchase")
		)
	).run()
	value = rows[0][0] if rows else None
	return True if value in (None, "") else bool(int(value))


def auto_supplier_wise_purchase_order_enabled():
	return bool(frappe.db.get_single_value("URY Production Settings", "enable_auto_supplier_wise_purchase_order"))
