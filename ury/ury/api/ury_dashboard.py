import frappe

from frappe import _
from frappe.query_builder import Case
from frappe.query_builder.functions import Abs, Sum
from frappe.utils import add_days, flt, get_datetime, datetime, add_to_date, getdate, today

from ury.ury.api.ury_business_day import (
	DAY_NORMAL,
	DAY_NO_TRADING,
	business_date_field,
	candidate_posting_dates,
	get_business_day_hours,
	get_day_states,
	get_plan_date_context,
)
from ury.ury.api.ury_production_settings import get_sales_forecast_weeks
from ury.ury.utils.branch_access import check_branch_access, get_branch_scope

SALES_INVOICE_STATUSES = ("Consolidated", "Paid")

# Extra older same weekdays searched when a configured slot is skipped.
MAX_SUBSTITUTE_WEEKS = 4


def _row_value(row, field, default=None):
	if row is None:
		return default
	if hasattr(row, "get"):
		return row.get(field, default)
	return getattr(row, field, default)


def _validate_comparable_history_access(branch, company):
	check_branch_access(branch)

	branch_company = frappe.db.get_value("Branch", branch, "company")
	if not branch_company:
		frappe.throw(_("Branch company is required for comparable history"), frappe.PermissionError)

	if branch_company != company:
		frappe.throw(_("Not permitted to read history for this branch and company"), frappe.PermissionError)


@frappe.whitelist(methods=["GET"])
def get_comparable_weekday_history(plan_date, branch, company=None, items=None):
	"""Return a weighted sales forecast per item from the configured forecast weeks.

	For each (weeks_ago, weight) pair in URY Production Settings the target date
	is plan_date minus 7 * weeks_ago days. An item's forecast is the weighted
	average of its net fulfilled qty on those dates. Weights are renormalised
	over the usable dates. Only normal business days are usable: closed,
	modified-hours, exceptional-demand and untraded days are skipped and the slot
	takes the next older same weekday (up to MAX_SUBSTITUTE_WEEKS extra weeks),
	keeping its weight. A normal day with no sale of the item counts as zero.
	A low-sales-day plan date lowers the suggestion by its dip percent.

	company is server-derived from branch when the caller omits it (the
	frontend branch context has no company field to send); a client-supplied
	company is still validated against the branch, matching the fail-closed
	server-derives-scope pattern used elsewhere in the V3 codebase.
	"""
	if not plan_date or not branch:
		frappe.throw("plan_date and branch are required", frappe.ValidationError)

	if not company:
		company = frappe.db.get_value("Branch", branch, "company")

	if not company:
		frappe.throw("Branch company is required for comparable history", frappe.PermissionError)

	_validate_comparable_history_access(branch, company)

	plan_date = getdate(plan_date)
	weeks = get_sales_forecast_weeks()
	week_dates = [(weeks_ago, weight, add_days(plan_date, -7 * weeks_ago)) for weeks_ago, weight in weeks]
	max_weeks_ago = max((weeks_ago for weeks_ago, _weight in weeks), default=0)
	pool_dates = (
		[add_days(plan_date, -7 * (max_weeks_ago + extra)) for extra in range(1, MAX_SUBSTITUTE_WEEKS + 1)]
		if weeks
		else []
	)
	candidate_dates = [day for _weeks_ago, _weight, day in week_dates] + pool_dates

	# One call classifies every candidate date; only normal days feed the forecast.
	day_states = get_day_states(branch, candidate_dates, company)
	slots = assign_forecast_slots(week_dates, pool_dates, day_states)

	item_codes = frappe.parse_json(items) if isinstance(items, str) else (items or [])
	rows = _fetch_item_day_rows(branch, company, candidate_dates, item_codes)
	forecast = _forecast_from_slots(rows, slots)

	ctx = get_plan_date_context(branch, plan_date)
	closed = bool(ctx.get("closed"))
	dip_percent = 0 if closed else flt(ctx.get("dip_percent"))
	if dip_percent > 0:
		for entry in forecast["items"]:
			entry["base_forecast_qty"] = entry["forecast_qty"]
			entry["forecast_qty"] = flt(entry["forecast_qty"] * (1 - dip_percent / 100))

	plan_date_exception = {
		"closed": closed,
		"holiday": bool(ctx.get("holiday")),
		"modified_hours": bool(ctx.get("modified_hours")),
		"dip_percent": dip_percent,
		"labels": list(ctx.get("labels") or []),
	}

	return _wrap_comparable_weekday_history(
		plan_date, branch, company, forecast, plan_date_exception=plan_date_exception
	)


def _apply_sales_invoice_scope(query, PInv, branch, company, dates):
	"""Apply the shared POS Invoice filters: submitted, sales statuses, branch, company and dates."""
	return (
		query.where(PInv.docstatus == 1)
		.where(PInv.status.isin(SALES_INVOICE_STATUSES))
		.where(PInv.branch == branch)
		.where(PInv.company == company)
		.where(PInv.posting_date.isin(dates))
	)


def _fetch_item_day_rows(branch, company, dates, item_codes=None):
	"""Return net fulfilled qty per (item_code, business date) for the given dates.

	The business date follows the branch's business day start hour; it is
	returned under the key ``posting_date``.

	Returns are subtracted by absolute quantity. Only submitted POS Invoices with
	status Consolidated or Paid are counted. item_codes, when given, limits the
	result to those items.
	"""
	if not dates:
		return []

	hours = get_business_day_hours(branch)
	days = {getdate(day) for day in dates}
	posting_days = candidate_posting_dates(days, hours)

	PInv = frappe.qb.DocType("POS Invoice")
	PItem = frappe.qb.DocType("POS Invoice Item")
	bdate = business_date_field(PInv, hours)
	net_qty = Sum(Case().when(PInv.is_return == 1, -Abs(PItem.qty)).else_(PItem.qty)).as_("net_qty")

	query = (
		frappe.qb.from_(PItem)
		.inner_join(PInv)
		.on(PInv.name == PItem.parent)
		.select(PItem.item_code, bdate.as_("posting_date"), net_qty)
		.where(PInv.docstatus == 1)
		.where(PInv.status.isin(SALES_INVOICE_STATUSES))
		.where(PInv.branch == branch)
		.where(PInv.company == company)
		.where(PInv.posting_date.isin(posting_days))
		.groupby(PItem.item_code, bdate)
		.orderby(bdate)
		.orderby(PItem.item_code)
	)
	if item_codes:
		query = query.where(PItem.item_code.isin(item_codes))

	rows = query.run(as_dict=True)
	return [row for row in rows if getdate(_row_value(row, "posting_date")) in days]


def _fetch_traded_dates(branch, company, dates):
	"""Return the set of dates in ``dates`` with at least one qualifying POS Invoice at the branch.

	Uses the same invoice filters as _fetch_item_day_rows, without the item join,
	so a traded day with no sale of a given item is still detected.
	"""
	if not dates:
		return set()

	PInv = frappe.qb.DocType("POS Invoice")
	query = frappe.qb.from_(PInv).select(PInv.posting_date).distinct()
	rows = _apply_sales_invoice_scope(query, PInv, branch, company, dates).run(as_dict=True)
	return {getdate(_row_value(row, "posting_date")) for row in rows}


def _day_state_info(day_states, day):
	info = (day_states or {}).get(getdate(day).isoformat())
	if isinstance(info, str):
		return {"state": info, "holiday": False, "dip": False, "labels": []}
	return info or {"state": DAY_NO_TRADING, "holiday": False, "dip": False, "labels": []}


def assign_forecast_slots(week_dates, pool_dates, day_states, max_extra=MAX_SUBSTITUTE_WEEKS):
	"""Assign a usable date to each configured slot. Pure, no DB calls.

	Args:
		week_dates: (weeks_ago, weight, slot_date) triples in ascending weeks_ago.
		pool_dates: Older same weekdays, nearest first, offered as substitutes
			(at most ``max_extra`` are considered).
		day_states: {date_iso: classify_day result}. A date missing from it is
			treated as untraded. Only DAY_NORMAL dates are usable.

	A skipped slot takes, in slot order, the next unused usable pool date and
	keeps its own weight. When the pool runs out the slot stays unused.

	Returns:
		List of dicts: weeks_ago, weight, slot_date, slot_state, slot_holiday,
		slot_dip, slot_labels, date (date used or None), substituted, used, date_state.
	"""
	pool = [getdate(day) for day in (pool_dates or [])][: max(max_extra, 0)]
	pool_iter = iter(day for day in pool if _day_state_info(day_states, day)["state"] == DAY_NORMAL)

	slots = []
	for weeks_ago, weight, slot_date in week_dates:
		slot_date = getdate(slot_date)
		info = _day_state_info(day_states, slot_date)
		used_date = None
		substituted = False
		if info["state"] == DAY_NORMAL:
			used_date = slot_date
		else:
			used_date = next(pool_iter, None)
			substituted = used_date is not None

		slots.append({
			"weeks_ago": weeks_ago,
			"weight": weight,
			"slot_date": slot_date,
			"slot_state": info["state"],
			"slot_holiday": bool(info.get("holiday")),
			"slot_dip": bool(info.get("dip")),
			"slot_labels": list(info.get("labels") or []),
			"date": used_date,
			"substituted": substituted,
			"used": used_date is not None,
			"date_state": _day_state_info(day_states, used_date)["state"] if used_date else None,
		})
	return slots


def _forecast_from_slots(rows, slots):
	"""Compute the weighted per-item forecast from assigned slots. No DB calls."""
	used_weight_total = sum(slot["weight"] for slot in slots if slot["used"])
	used_dates = {slot["date"] for slot in slots if slot["used"]}

	qty_by_item_date = {}
	item_codes = []
	for row in rows or []:
		posting_date = getdate(_row_value(row, "posting_date"))
		if posting_date not in used_dates:
			continue

		item_code = _row_value(row, "item_code")
		if item_code not in qty_by_item_date:
			qty_by_item_date[item_code] = {}
			item_codes.append(item_code)

		day_qty = qty_by_item_date[item_code]
		day_qty[posting_date] = day_qty.get(posting_date, 0) + flt(_row_value(row, "net_qty"))

	def slot_fields(slot):
		return {
			"weeks_ago": slot["weeks_ago"],
			"weight": slot["weight"],
			"slot_date": str(slot["slot_date"]),
			"date": str(slot["date"] or slot["slot_date"]),
			"substituted": slot["substituted"],
			"used": slot["used"],
			"state": slot["slot_state"],
			"holiday": slot["slot_holiday"],
			"dip": slot["slot_dip"],
			"labels": list(slot["slot_labels"]),
		}

	items = []
	for item_code in item_codes:
		day_qty = qty_by_item_date[item_code]
		history = []
		forecast_qty = 0
		total_qty = 0
		sample_days = 0

		for slot in slots:
			# An unused slot reads as 0.
			qty = day_qty.get(slot["date"], 0) if slot["used"] else 0
			history.append({**slot_fields(slot), "qty": qty})
			if not slot["used"]:
				continue

			forecast_qty += (slot["weight"] / used_weight_total) * qty
			total_qty += qty
			if qty:
				sample_days += 1

		items.append({
			"item_code": item_code,
			"forecast_qty": flt(forecast_qty),
			"total_qty": total_qty,
			"sample_days": sample_days,
			"history": history,
		})

	return {
		"weeks": [
			{
				**slot_fields(slot),
				"effective_weight": slot["weight"] / used_weight_total * 100 if slot["used"] else 0,
			}
			for slot in slots
		],
		"sample_dates": sorted(str(day) for day in used_dates),
		"items": items,
	}


def compute_weighted_forecast(rows, week_dates, traded_dates):
	"""Compute a weighted per-item forecast from item-day net quantities.

	Phase 1 entry point: a date in ``traded_dates`` is normal, any other is
	untraded, and there are no substitutes. See assign_forecast_slots and
	_forecast_from_slots for the full path.

	Args:
		rows: Iterable of dicts or objects with item_code, posting_date and net_qty.
		week_dates: Sorted (weeks_ago, weight, day) triples; weights are percentages
			summing to 100 and ``day`` is the target date, plan_date minus 7 * weeks_ago.
		traded_dates: Dates with qualifying sales at the branch.

	Returns:
		Dict with ``weeks``, ``sample_dates`` (used dates, ascending) and ``items``
		(item_code, forecast_qty, total_qty, sample_days, history). Items are limited
		to those with a row on a used date, in order of first appearance.
	"""
	traded = {getdate(day) for day in (traded_dates or [])}
	day_states = {
		getdate(day).isoformat(): {
			"state": DAY_NORMAL if getdate(day) in traded else DAY_NO_TRADING,
			"holiday": False,
			"dip": False,
			"labels": [],
		}
		for _weeks_ago, _weight, day in week_dates
	}
	slots = assign_forecast_slots(week_dates, [], day_states)
	return _forecast_from_slots(rows, slots)


def _wrap_comparable_weekday_history(plan_date, branch, company, forecast, plan_date_exception=None):
	"""Enrich a compute_weighted_forecast result with item and production metadata.

	Returns the payload the frontend's ``normalizeHistoryResponse`` expects:
	``{plan_date, branch, company, sample_dates, forecast_weeks, items}``. Each item
	carries ``forecast_qty`` plus ``average_qty`` (equal to ``forecast_qty``, kept
	for backward compatibility), ``sample_days``, ``total_qty`` and ``history``,
	plus ``base_forecast_qty`` when a plan-date reduction was applied. The payload
	also carries ``plan_date_exception`` when given.
	"""
	forecast_items = forecast["items"]
	item_codes = [entry["item_code"] for entry in forecast_items]

	# Sales Plan takes sellable items only: drop history for items that are not
	# on an enabled menu of this branch (no-op when
	# require_active_menu_for_planning is off). Same rule as
	# search_branch_items and the approval gate.
	from ury.ury.api.ury_sales_plan import get_off_menu_items

	off_menu = get_off_menu_items(branch, item_codes)
	forecast_items = [entry for entry in forecast_items if entry["item_code"] not in off_menu]
	item_codes = [entry["item_code"] for entry in forecast_items]

	item_meta = {}
	if item_codes:
		for meta in frappe.db.get_all(
			"Item",
			filters={"item_code": ["in", item_codes]},
			fields=["item_code", "item_name", "stock_uom"],
		):
			item_meta[meta["item_code"]] = meta

	# Each item's department/production_unit come from ``URY Item Production
	# Configuration`` (see ury/ury/dev_seed/operations.py's seeding of this
	# doctype) rather than being hardcoded — the frontend's
	# normalizeHistoryResponse (frontend/src/services/salesPlan.ts) falls
	# back to "Unassigned" whenever this comes back empty, which is exactly
	# the "Needs Attention" signal on the Sales Plan page.
	production_config_map = {}
	if item_codes:
		for cfg in frappe.db.get_all(
			"URY Item Production Configuration",
			filters={"item": ["in", item_codes], "branch": branch},
			fields=["item", "department", "production_unit", "production_policy", "bom"],
		):
			item_key = _row_value(cfg, "item") or _row_value(cfg, "item_code")
			production_config_map[item_key] = cfg

	from ury.ury.api.ury_sales_plan_rate import resolve_item_rates

	rates = resolve_item_rates(item_codes, branch)

	items = []
	for entry in forecast_items:
		item_code = entry["item_code"]
		meta = item_meta.get(item_code, {})
		config = production_config_map.get(item_code, {})
		item = {
			"item_code": item_code,
			"item_name": meta.get("item_name") or item_code,
			"stock_uom": meta.get("stock_uom") or "Nos",
			"department": config.get("department"),
			"production_unit": config.get("production_unit"),
			"production_policy": config.get("production_policy"),
			"bom": config.get("bom"),
			"rate": rates.get(item_code, 0),
			"forecast_qty": entry["forecast_qty"],
			"average_qty": entry["forecast_qty"],
			"sample_days": entry["sample_days"],
			"total_qty": entry["total_qty"],
			"history": entry["history"],
		}
		if "base_forecast_qty" in entry:
			item["base_forecast_qty"] = entry["base_forecast_qty"]
		items.append(item)

	payload = {
		"plan_date": str(plan_date),
		"branch": branch,
		"company": company,
		"sample_dates": forecast["sample_dates"],
		"forecast_weeks": forecast["weeks"],
		"items": items,
	}
	if plan_date_exception is not None:
		payload["plan_date_exception"] = plan_date_exception
	return payload


@frappe.whitelist(methods=["GET"])
def search_branch_items(branch, company=None, query="", limit=25):
	"""Search for items available in a branch via a whitelisted catalog lookup.

	This endpoint enables adding items to a Sales Plan that have no comparable
	history (e.g., a newly launched item or a brand-new branch). Unlike the
	sales-history endpoints that require Item read permission, this method
	validates access scoped to the branch and performs the catalog lookup
	internally with ignore_permissions=True, so ordinary POS/restaurant-staff
	roles can add items without requiring broad Item read access.

	Args:
		branch: Branch name (required).
		company: Company name (defaults to the branch's company; client-supplied
			company is still validated against the branch, matching the
			fail-closed server-derives-scope pattern).
		query: Optional search string; if provided, matches item_code or item_name
			via LIKE (case-insensitive). If empty, returns results ordered by
			item_name only.
		limit: Number of results to return (default 25, capped at 100 to prevent
			abuse).

	Returns:
		List of dicts with keys: item_code, item_name, stock_uom, department,
		production_unit (where department and production_unit come from
		URY Item Production Configuration for the branch, falling back to None
		when not configured).
	"""
	if not branch:
		frappe.throw("branch is required", frappe.ValidationError)

	if not company:
		company = frappe.db.get_value("Branch", branch, "company")

	if not company:
		frappe.throw("Branch company is required", frappe.PermissionError)

	_validate_comparable_history_access(branch, company)

	# Cap limit server-side to prevent abuse; fall back to the default on
	# non-numeric input and clamp negatives so a bad value can't slip through.
	try:
		limit = max(1, min(int(limit or 25), 100))
	except (TypeError, ValueError):
		limit = 25
	query = (query or "").strip()

	# Scope the item set to this branch via URY Item Production Configuration
	# *before* touching the Item master, so the ignore_permissions=True query
	# below can never leak the site-wide catalog (other companies/branches,
	# raw materials, packaging, etc.) to a caller who only has branch-scoped
	# access. Items with no config yet for this branch are simply not
	# searchable here (they still appear once configured).
	production_config_map = {}
	for cfg in frappe.db.get_all(
		"URY Item Production Configuration",
		filters={"branch": branch},
		fields=["item", "department", "production_unit", "production_policy", "bom"],
	):
		item_key = _row_value(cfg, "item") or _row_value(cfg, "item_code")
		if item_key:
			production_config_map[item_key] = cfg

	branch_item_codes = list(production_config_map.keys())

	# Sales Plan takes sellable items only, and (setting, default on) only items
	# on an enabled menu of this branch -- same rule validate_items_on_active_menu
	# enforces on save, applied here so ineligible items are never offered.
	from ury.ury.api.ury_production_settings import require_active_menu_for_planning

	if require_active_menu_for_planning() and branch_item_codes:
		menus = frappe.get_all("URY Menu", filters={"branch": branch, "enabled": 1}, pluck="name")
		on_menu = set(
			frappe.get_all(
				"URY Menu Item",
				filters={"item": ["in", branch_item_codes], "disabled": 0, "parent": ["in", menus or [""]]},
				pluck="item",
			)
		)
		branch_item_codes = [code for code in branch_item_codes if code in on_menu]

	if not branch_item_codes:
		return []

	# Query items with ignore_permissions=True (see class docstring).
	# Filter: disabled = 0, item_code restricted to this branch's configured
	# items, and optionally query-match via or_filters (dict filter keys must
	# be real fieldnames — "|item_code|item_name" is not valid Frappe filter
	# syntax and 500s; or_filters is the correct OR mechanism, matching the
	# pattern used in ury/ury_pos/api.py and ury_order.py).
	filters = {"disabled": 0, "is_sales_item": 1, "item_code": ["in", branch_item_codes]}
	or_filters = None
	if query:
		or_filters = {
			"item_code": ["like", f"%{query}%"],
			"item_name": ["like", f"%{query}%"],
		}

	get_all_kwargs = dict(
		filters=filters,
		fields=["item_code", "item_name", "stock_uom"],
		order_by="item_name asc",
		limit_page_length=limit,
		ignore_permissions=True,
	)
	if or_filters:
		get_all_kwargs["or_filters"] = or_filters

	items = frappe.db.get_all("Item", **get_all_kwargs)

	if not items:
		return []

	from ury.ury.api.ury_sales_plan_rate import resolve_item_rates

	rates = resolve_item_rates([item["item_code"] for item in items], branch)

	# Reshape results to include production config (already fetched above,
	# scoped to this branch).
	result = []
	for item in items:
		item_code = item["item_code"]
		config = production_config_map.get(item_code, {})
		result.append({
			"item_code": item_code,
			"item_name": item.get("item_name", item_code),
			"stock_uom": item.get("stock_uom") or "Nos",
			"department": config.get("department"),
			"production_unit": config.get("production_unit"),
			"production_policy": config.get("production_policy"),
			"bom": config.get("bom"),
			"rate": rates.get(item_code, 0),
		})

	return result


def resolve_scope_currency(branch=None, company=None):
	"""Currency of a dashboard scope, or None when the scope spans several.

	A branch belongs to a company through Branch.company, so a branch-only
	scope (e.g. "All companies" + one branch) still has a single currency.
	"""
	if not company and branch:
		company = frappe.db.get_value("Branch", branch, "company")
	if company:
		return frappe.get_cached_value("Company", company, "default_currency")

	currencies = {
		c for c in frappe.get_all("Company", filters={"is_group": 0}, pluck="default_currency") if c
	}
	return currencies.pop() if len(currencies) == 1 else None


def _sales_masked_for_user(branch=None):
	"""True when the session user holds a role listed in `role_masked_for_amounts`.

	Mirrors the frontend `shouldMaskAmounts` rule (any configured role masks, none is
	exempt). Scope is the POS Profiles of `branch`, or every active profile when no
	branch is given. Fails open (False) when no profile configures any role.
	"""
	profile_filters = {"disabled": 0}
	if branch:
		profile_filters["branch"] = branch
	profiles = frappe.get_all("POS Profile", filters=profile_filters, pluck="name")
	if not profiles:
		return False
	masked_roles = frappe.get_all(
		"Role Permitted",
		filters={
			"parent": ["in", profiles],
			"parenttype": "POS Profile",
			"parentfield": "role_masked_for_amounts",
		},
		pluck="role",
		parent_doctype="POS Profile",
	)
	return bool(set(masked_roles) & set(frappe.get_roles()))


def _mask_sales(result, fields, branch=None, breakdown_field=None):
	"""Return a copy of `result` with sales figures nulled for masked users.

	Results are cached per branch, not per user, so the cached dict is never mutated.
	"""
	if not _sales_masked_for_user(branch):
		return result
	out = {**result, "sales_masked": True}
	for field in fields:
		if field in out:
			out[field] = None
	if breakdown_field and out.get(breakdown_field):
		out[breakdown_field] = [{**row, "sales": None} for row in out[breakdown_field]]
	return out


@frappe.whitelist(methods=["GET"])
def get_dashboard_stats(branch=None, company=None):
	branches = get_branch_scope(branch)
	cache_key = f"ury_dashboard_stats:{branches}:{company}"
	cached = frappe.cache().get_value(cache_key)
	if cached:
		return _mask_sales(cached, ("todays_sales",), branch, "currency_breakdown")

	filters_dict = {}
	where_clause = ""
	if branches:
		where_clause += " AND b.`branch` IN %(branches)s"
		filters_dict["branches"] = branches
	if company:
		where_clause += " AND b.`company` = %(company)s"
		filters_dict["company"] = company

	# Grouped by invoice currency: an "all companies" scope can span AED and
	# OMR, and summing those into one number would be meaningless.
	if True:
		rows = frappe.db.sql(
			f"""
			SELECT
				b.`currency` AS currency,
				COUNT(b.`name`) AS total_invoices,
				ROUND(SUM(b.`grand_total`), 2) AS grand_total
			FROM `tabPOS Invoice` b
			LEFT JOIN `tabURY Report Settings` rs ON (rs.`branch` = b.`branch`)
			WHERE
				b.`docstatus` = 1
				{where_clause}
				AND b.`status` IN ("Consolidated", "Paid")
				AND (
					((rs.`hours` IS NULL OR rs.`hours` = 0) AND b.`posting_date` = curdate())
					OR (rs.`hours` > 0 AND TIMESTAMP(b.`posting_date`, b.`posting_time`) <= TIMESTAMP(DATE_ADD(curdate(), INTERVAL 1 DAY), CONCAT(LPAD(rs.`hours`, 2, '0'), ':00:00')) AND TIMESTAMP(b.`posting_date`, b.`posting_time`) >= TIMESTAMP(curdate(), CONCAT(LPAD(rs.`hours`, 2, '0'), ':00:00')))
					OR (rs.`branch` IS NULL AND b.`posting_date` = curdate())
				)
			GROUP BY b.`currency`
			""",
			filters_dict,
			as_dict=True,
		)

	breakdown = []
	for row in rows:
		orders = row.get("total_invoices") or 0
		if not orders:
			continue
		sales = row.get("grand_total") or 0
		breakdown.append({
			"currency": row.get("currency"),
			"sales": sales,
			"orders": orders,
			"avg_order_value": round(sales / orders, 2),
		})

	total_invoices = sum(r["orders"] for r in breakdown)
	if len(breakdown) > 1:
		# Mixed currencies: no single total exists; callers render the breakdown.
		currency = None
		grand_total = None
		avg_order_value = None
	elif breakdown:
		currency = breakdown[0]["currency"] or resolve_scope_currency(branch, company)
		grand_total = breakdown[0]["sales"]
		avg_order_value = breakdown[0]["avg_order_value"]
	else:
		currency = resolve_scope_currency(branch, company)
		grand_total = 0
		avg_order_value = 0

	table_filters = {}
	if branches:
		table_filters["branch"] = ["in", branches]
	if company:
		branch_filters = {"company": company}
		if branches:
			branch_filters["name"] = ["in", branches]
		# Tables belong to a company through their branch; they have no company field.
		table_filters["branch"] = ["in", frappe.get_all("Branch", filters=branch_filters, pluck="name")]

	occupied_count = frappe.db.count("URY Table", {**table_filters, "occupied": 1})
	total_count = frappe.db.count("URY Table", table_filters)

	result_dict = {
		"todays_sales": grand_total,
		"orders_today": total_invoices,
		"avg_order_value": avg_order_value,
		"active_tables": occupied_count,
		"total_tables": total_count,
		"currency": currency,
		"currency_breakdown": breakdown if len(breakdown) > 1 else [],
	}

	frappe.cache().set_value(cache_key, result_dict, expires_in_sec=30)
	return _mask_sales(result_dict, ("todays_sales",), branch, "currency_breakdown")


@frappe.whitelist(methods=["GET"])
def get_cancelled_invoices_count(branch=None):
	"""Lightweight count of today's cancelled POS Invoices (docstatus=2).

	Backs a Service Board warning badge only -- not the full cancelled
	invoices audit list (that stays in report_api.sales.get_cancelled_invoices,
	manager-gated). This is a plain today-only count, same access level as
	the rest of ury_dashboard.py's stats.
	"""
	check_branch_access(branch)
	cache_key = f"ury_dashboard_cancelled_invoices_count:{branch}"
	cached = frappe.cache().get_value(cache_key)
	if cached is not None:
		return cached

	filters = {"docstatus": 2, "posting_date": today()}
	if branch:
		filters["branch"] = branch

	count = frappe.db.count("POS Invoice", filters)

	frappe.cache().set_value(cache_key, count, expires_in_sec=30)
	return count


@frappe.whitelist(methods=["GET"])
def get_needs_attention(branch=None):
	check_branch_access(branch)
	return find_needs_attention(branch)


def find_needs_attention(branch=None):
	cache_key = f"ury_dashboard_needs_attention:{branch}"
	cached = frappe.cache().get_value(cache_key)
	if cached:
		return cached

	items = []
	branch_filter = {"branch": branch} if branch else {}

	threshold = add_to_date(get_datetime(), minutes=-15)
	shift_start, shift_end = _business_day_bounds(branch)
	pending = frappe.db.sql(
		"""SELECT name, creation FROM `tabPOS Invoice`
		   WHERE docstatus = 0 AND creation < %(threshold)s
		   AND creation >= %(shift_start)s AND creation < %(shift_end)s""" +
		(" AND branch = %(branch)s" if branch else ""),
		{"threshold": threshold, "shift_start": shift_start, "shift_end": shift_end, "branch": branch},
		as_dict=True,
	)
	if pending:
		items.append({
			"type": "pending_payment",
			"message": _("{0} order(s) pending payment for over 15 minutes").format(len(pending)),
			"severity": "high",
			"reference": {
				"doctype": "POS Invoice",
				"names": [row["name"] for row in pending],
			},
		})

	tables = frappe.get_all(
		"URY Table",
		filters={"occupied": 1, "latest_invoice_time": ["<", add_to_date(get_datetime(), minutes=-60)], **branch_filter},
		fields=["name"],
	)
	if tables:
		items.append({
			"type": "table_occupied_long",
			"message": _("{0} table(s) occupied for over 60 minutes").format(len(tables)),
			"severity": "medium",
			"reference": {
				"doctype": "URY Table",
				"names": [row["name"] for row in tables],
			},
		})

	kot_errors = frappe.get_all(
		"URY KOT Error Log",
		filters={"creation": [">", add_to_date(get_datetime(), minutes=-60)], **branch_filter},
		fields=["name"],
	)
	if kot_errors:
		items.append({
			"type": "kot_errors",
			"message": _("{0} KOT generation issue(s) in the last hour").format(len(kot_errors)),
			"severity": "high",
			"reference": {
				"doctype": "URY KOT Error Log",
				"names": [row["name"] for row in kot_errors],
			},
		})

	stale_sessions = frappe.get_all(
		"POS Opening Entry",
		filters={"status": "Open", "docstatus": 1, "posting_date": ["<", today()], **branch_filter},
		fields=["name"],
	)
	if stale_sessions:
		items.append({
			"type": "unclosed_pos_session",
			"message": _("{0} POS session(s) left open from a previous day").format(len(stale_sessions)),
			"severity": "high",
			"reference": {
				"doctype": "POS Opening Entry",
				"names": [row["name"] for row in stale_sessions],
			},
		})

	frappe.cache().set_value(cache_key, items, expires_in_sec=30)
	return items


def _business_day_bounds(branch):
	rs_hours = frappe.db.get_value("URY Report Settings", {"branch": branch}, "hours") if branch else None
	now = get_datetime()
	if rs_hours:
		cutoff_today = get_datetime(f"{today()} {str(rs_hours).zfill(2)}:00:00")
		if now < cutoff_today:
			start = add_to_date(cutoff_today, days=-1)
			end = cutoff_today
		else:
			start = cutoff_today
			end = add_to_date(cutoff_today, days=1)
	else:
		start = get_datetime(f"{today()} 00:00:00")
		end = add_to_date(start, days=1)
	return start, end


# Longest plausible ticket when a KOT is served after midnight.
MAX_TICKET_SECONDS = 6 * 60 * 60


@frappe.whitelist(methods=["GET"])
def get_shift_metrics(branch=None):
	check_branch_access(branch)
	cache_key = f"ury_dashboard_shift_metrics:{branch}"
	cached = frappe.cache().get_value(cache_key)
	if cached:
		return _mask_sales(cached, ("sales",), branch)

	start, end = _business_day_bounds(branch)

	conditions = "b.`docstatus` = 1 AND b.`status` IN ('Consolidated', 'Paid') AND TIMESTAMP(b.`posting_date`, b.`posting_time`) BETWEEN %(start)s AND %(end)s"
	params = {"start": start, "end": end}
	if branch:
		conditions += " AND b.`branch` = %(branch)s"
		params["branch"] = branch

	row = frappe.db.sql(
		f"""
		SELECT
			COUNT(b.`name`) AS invoice_count,
			ROUND(SUM(b.`grand_total`), 2) AS sales,
			SUM(b.`no_of_pax`) AS covers
		FROM `tabPOS Invoice` b
		WHERE {conditions}
		""",
		params,
		as_dict=True,
	)[0]

	sales = row.sales or 0
	covers = row.covers or 0
	avg_per_cover = round(sales / covers, 2) if covers else 0

	kot_conditions = "k.`start_time_prep` IS NOT NULL AND k.`start_time_serv` IS NOT NULL AND k.`creation` BETWEEN %(start)s AND %(end)s"
	kot_params = {"start": start, "end": end}
	if branch:
		kot_conditions += " AND k.`branch` = %(branch)s"
		kot_params["branch"] = branch

	# Both start_time_prep and start_time_serv are Time fields; compare time-of-day
	# seconds. serv < prep is treated as a midnight crossing only when the wrapped
	# duration is plausible (<= MAX_TICKET_SECONDS); anything else is bad data and
	# is excluded rather than counted as a ~24h ticket. NULL rows are excluded.
	ticket_row = frappe.db.sql(
		f"""
		SELECT AVG(t.secs) / 60 AS avg_ticket_minutes
		FROM (
			SELECT CASE
				WHEN d.diff >= 0 THEN d.diff
				WHEN d.diff + 86400 <= %(max_ticket_seconds)s THEN d.diff + 86400
			END AS secs
			FROM (
				SELECT TIME_TO_SEC(k.`start_time_serv`) - TIME_TO_SEC(k.`start_time_prep`) AS diff
				FROM `tabURY KOT` k
				WHERE {kot_conditions}
			) d
		) t
		WHERE t.secs IS NOT NULL
		""",
		{**kot_params, "max_ticket_seconds": MAX_TICKET_SECONDS},
		as_dict=True,
	)[0]

	result = {
		"sales": sales,
		"covers": covers,
		"avg_per_cover": avg_per_cover,
		"avg_ticket_minutes": round(ticket_row.avg_ticket_minutes, 1) if ticket_row.avg_ticket_minutes else None,
	}

	frappe.cache().set_value(cache_key, result, expires_in_sec=60)
	return _mask_sales(result, ("sales",), branch)


@frappe.whitelist(methods=["GET"])
def get_department_activity(branch=None, company=None):
	"""Per-department OPERATIONAL activity for the current business day --
	the counterpart to `ury_department_profitability.get_department_profitability`,
	which reports revenue/cost attribution. That endpoint can only ever cover
	items that are on an approved Sales Plan; this one reports what actually
	happened on the floor, from the doctypes that record it directly:

	- KOT tickets fired/served: `URY KOT Execution`, one row per KOT per
	  production unit, joined to its department via
	  `URY Production Unit.department`. `state = 'SERVED'` counts as served;
	  every other state (QUEUED/IN_PREPARATION/READY/CANCELLED_*) counts
	  toward "fired" but not "served".
	- Units completed: `Work Order`, joined to a department via
	  `URY Item Production Configuration` (item + branch -> department).
	  Work Order itself has no `branch` field (same limitation already
	  documented on `ury.ury.report_api.operations.get_completed_work_orders`),
	  so branch scoping happens through the item configuration instead. If
	  `branch` is omitted, an item configured differently across branches can
	  be double-counted under more than one department -- acceptable for a
	  single-branch dashboard tile, called out here for anyone reusing this
	  for a company-wide view.

	Quantities across departments can mix stock UOMs when summed (same
	precedent as `get_completed_work_orders`'s `total_qty_produced`).
	"""
	check_branch_access(branch)
	cache_key = f"ury_dashboard_department_activity:{branch}:{company}"
	cached = frappe.cache().get_value(cache_key)
	if cached:
		return cached

	start, end = _business_day_bounds(branch)

	kot_conditions = "pu.`department` IS NOT NULL AND k.`creation` BETWEEN %(start)s AND %(end)s"
	kot_params = {"start": start, "end": end}
	if branch:
		kot_conditions += " AND k.`branch` = %(branch)s"
		kot_params["branch"] = branch

	kot_rows = frappe.db.sql(
		f"""
		SELECT
			pu.`department` AS department,
			COUNT(k.`name`) AS tickets_fired,
			SUM(CASE WHEN k.`state` = 'SERVED' THEN 1 ELSE 0 END) AS tickets_served
		FROM `tabURY KOT Execution` k
		INNER JOIN `tabURY Production Unit` pu ON pu.`name` = k.`production_unit`
		WHERE {kot_conditions}
		GROUP BY pu.`department`
		""",
		kot_params,
		as_dict=True,
	)

	wo_conditions = (
		"ipc.`department` IS NOT NULL AND ipc.`active` = 1 AND wo.`status` = 'Completed'"
		" AND wo.`docstatus` = 1"
		" AND COALESCE(wo.`actual_end_date`, wo.`planned_end_date`) BETWEEN %(start)s AND %(end)s"
	)
	wo_params = {"start": start, "end": end}
	if branch:
		wo_conditions += " AND ipc.`branch` = %(branch)s"
		wo_params["branch"] = branch
	if company:
		wo_conditions += " AND wo.`company` = %(company)s"
		wo_params["company"] = company

	wo_rows = frappe.db.sql(
		f"""
		SELECT
			ipc.`department` AS department,
			COUNT(DISTINCT wo.`name`) AS work_orders_completed,
			SUM(wo.`produced_qty`) AS qty_produced
		FROM `tabWork Order` wo
		INNER JOIN `tabURY Item Production Configuration` ipc ON ipc.`item` = wo.`production_item`
		WHERE {wo_conditions}
		GROUP BY ipc.`department`
		""",
		wo_params,
		as_dict=True,
	)

	by_department = {}
	for row in kot_rows:
		entry = by_department.setdefault(row["department"], {})
		entry["tickets_fired"] = int(row["tickets_fired"] or 0)
		entry["tickets_served"] = int(row["tickets_served"] or 0)
	for row in wo_rows:
		entry = by_department.setdefault(row["department"], {})
		entry["work_orders_completed"] = row["work_orders_completed"] or 0
		entry["qty_produced"] = float(row["qty_produced"] or 0)

	rows = [
		{
			"department": department,
			"tickets_fired": values.get("tickets_fired", 0),
			"tickets_served": values.get("tickets_served", 0),
			"work_orders_completed": values.get("work_orders_completed", 0),
			"qty_produced": round(values.get("qty_produced", 0), 2),
		}
		for department, values in by_department.items()
	]
	rows.sort(key=lambda row: row["department"] or "")

	result = {"branch": branch, "as_of": frappe.utils.now(), "rows": rows}

	frappe.cache().set_value(cache_key, result, expires_in_sec=60)
	return result


@frappe.whitelist(methods=["GET"])
def get_baseline(branch=None, weeks=6):
	check_branch_access(branch)
	weekday = get_datetime().weekday()
	hour = get_datetime().hour
	cache_key = f"ury_dashboard_baseline:{branch}:{weekday}:{hour}"
	cached = frappe.cache().get_value(cache_key)
	if cached:
		return _mask_sales(cached, ("median_sales",), branch)

	conditions = """
		b.`docstatus` = 1
		AND b.`status` IN ('Consolidated', 'Paid')
		AND WEEKDAY(b.`posting_date`) = %(weekday)s
		AND HOUR(b.`posting_time`) BETWEEN %(hour_low)s AND %(hour_high)s
		AND b.`posting_date` >= DATE_SUB(CURDATE(), INTERVAL %(weeks)s WEEK)
		AND b.`posting_date` < CURDATE()
	"""
	params = {
		"weekday": weekday,
		"hour_low": max(hour - 1, 0),
		"hour_high": min(hour + 1, 23),
		"weeks": weeks,
	}
	if branch:
		conditions += " AND b.`branch` = %(branch)s"
		params["branch"] = branch

	rows = frappe.db.sql(
		f"""
		SELECT b.`posting_date` AS d, SUM(b.`grand_total`) AS sales, COUNT(b.`name`) AS covers
		FROM `tabPOS Invoice` b
		WHERE {conditions}
		GROUP BY b.`posting_date`
		ORDER BY b.`posting_date`
		""",
		params,
		as_dict=True,
	)

	sales_values = sorted([r.sales or 0 for r in rows])
	covers_values = sorted([r.covers or 0 for r in rows])

	def median(values):
		n = len(values)
		if not n:
			return 0
		mid = n // 2
		if n % 2:
			return values[mid]
		return round((values[mid - 1] + values[mid]) / 2, 2)

	result = {
		"sample_days": len(rows),
		"median_sales": median(sales_values),
		"median_covers": median(covers_values),
	}

	frappe.cache().set_value(cache_key, result, expires_in_sec=300)
	return _mask_sales(result, ("median_sales",), branch)


@frappe.whitelist(methods=["GET"])
def get_baseline_comparison(branch=None, window="today", weeks=6):
	"""Compare the current business-day-so-far sales/covers against a 6-week
	rolling baseline for the same weekday and time-of-day window (the
	"tonight vs a normal Tuesday" dashboard strip). `window` is currently
	informational (always compares business-day-start through now); accepted
	as a param so the frontend contract doesn't need to change if narrower
	windows are added later.
	"""
	weeks = int(weeks)
	check_branch_access(branch)
	cache_key = f"ury_dashboard_baseline_comparison:{branch}:{window}:{weeks}"
	cached = frappe.cache().get_value(cache_key)
	if cached:
		return cached

	start, end = _business_day_bounds(branch)
	now = get_datetime()
	elapsed_end = min(now, end)

	conditions = "b.`docstatus` = 1 AND b.`status` IN ('Consolidated', 'Paid') AND TIMESTAMP(b.`posting_date`, b.`posting_time`) BETWEEN %(start)s AND %(end)s"
	params = {"start": start, "end": elapsed_end}
	if branch:
		conditions += " AND b.`branch` = %(branch)s"
		params["branch"] = branch

	current_row = frappe.db.sql(
		f"""
		SELECT ROUND(SUM(b.`grand_total`), 2) AS sales, SUM(b.`no_of_pax`) AS covers
		FROM `tabPOS Invoice` b
		WHERE {conditions}
		""",
		params,
		as_dict=True,
	)[0]

	current_sales = current_row.sales or 0
	current_covers = current_row.covers or 0

	# The comparison must be business-day aligned, not calendar-date aligned:
	# with extended hours the business day starts at e.g. 06:00, so a single
	# trading night spans two `posting_date` values and "now" can be 01:30 on
	# the following calendar date. Shifting every invoice timestamp back by
	# the business-day start offset gives (a) the business date it belongs to
	# and (b) how many seconds into the shift it happened — both of which are
	# then directly comparable to today's elapsed window. Grouping on raw
	# posting_date instead would split each historical night in two and drop
	# the after-midnight half entirely (its calendar weekday differs).
	business_date = start.date()
	weekday = start.weekday()
	offset_seconds = start.hour * 3600 + start.minute * 60 + start.second
	elapsed_seconds = max(int((elapsed_end - start).total_seconds()), 0)

	shifted = "(TIMESTAMP(b.`posting_date`, b.`posting_time`) - INTERVAL %(offset_seconds)s SECOND)"

	baseline_conditions = f"""
		b.`docstatus` = 1
		AND b.`status` IN ('Consolidated', 'Paid')
		AND WEEKDAY(DATE({shifted})) = %(weekday)s
		AND DATE({shifted}) >= DATE_SUB(%(business_date)s, INTERVAL %(weeks)s WEEK)
		AND DATE({shifted}) < %(business_date)s
		AND TIME_TO_SEC(TIME({shifted})) <= %(elapsed_seconds)s
	"""
	baseline_params = {
		"weekday": weekday,
		"business_date": business_date,
		"weeks": weeks,
		"offset_seconds": offset_seconds,
		"elapsed_seconds": elapsed_seconds,
	}
	if branch:
		baseline_conditions += " AND b.`branch` = %(branch)s"
		baseline_params["branch"] = branch

	rows = frappe.db.sql(
		f"""
		SELECT DATE({shifted}) AS d, SUM(b.`grand_total`) AS sales, SUM(b.`no_of_pax`) AS covers
		FROM `tabPOS Invoice` b
		WHERE {baseline_conditions}
		GROUP BY d
		ORDER BY d DESC
		LIMIT %(weeks)s
		""",
		baseline_params,
		as_dict=True,
	)

	sample_days = len(rows)
	avg_sales = round(sum(r.sales or 0 for r in rows) / sample_days, 2) if sample_days else 0
	avg_covers = round(sum(r.covers or 0 for r in rows) / sample_days, 1) if sample_days else 0

	def pct_delta(current, baseline):
		if not baseline:
			return None
		return round((current - baseline) / baseline * 100, 1)

	result = {
		"window": window,
		"sample_days": sample_days,
		"current": {"sales": current_sales, "covers": current_covers},
		"baseline": {"sales": avg_sales, "covers": avg_covers},
		"delta": {
			"sales": round(current_sales - avg_sales, 2),
			"covers": round(current_covers - avg_covers, 1),
			"sales_pct": pct_delta(current_sales, avg_sales),
			"covers_pct": pct_delta(current_covers, avg_covers),
		},
	}

	frappe.cache().set_value(cache_key, result, expires_in_sec=300)
	return result


@frappe.whitelist(methods=["GET"])
def get_floor_load(branch=None):
	check_branch_access(branch)
	cache_key = f"ury_dashboard_floor_load:{branch}"
	cached = frappe.cache().get_value(cache_key)
	if cached:
		return cached

	conditions = "t.`occupied` = 1 AND i.`waiter` IS NOT NULL AND i.`waiter` != ''"
	params = {}
	if branch:
		conditions += " AND t.`branch` = %(branch)s"
		params["branch"] = branch

	rows = frappe.db.sql(
		f"""
		SELECT i.`waiter` AS waiter, COUNT(DISTINCT t.`name`) AS table_count
		FROM `tabURY Table` t
		JOIN `tabPOS Invoice` i ON (
			i.`restaurant_table` = t.`name`
			AND i.`docstatus` = 0
			AND i.`creation` = (
				SELECT MAX(i2.`creation`) FROM `tabPOS Invoice` i2
				WHERE i2.`restaurant_table` = t.`name` AND i2.`docstatus` = 0
			)
		)
		WHERE {conditions}
		GROUP BY i.`waiter`
		ORDER BY table_count DESC
		""",
		params,
		as_dict=True,
	)

	frappe.cache().set_value(cache_key, rows, expires_in_sec=30)
	return rows
