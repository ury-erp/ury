"""Day-state service for forecast history.

Classifies each branch date as normal, closed, modified hours, exceptional demand
or no trading recorded, from URY Branch Operating Exception, URY Sales Event and
submitted POS Invoices on the business day (URY Report Settings hours).

Not whitelisted: callers must already have checked branch access.
"""

import frappe
from frappe import _
from frappe.query_builder import CustomFunction
from frappe.utils import add_days, flt, getdate

from ury.ury.api.ury_production_settings import get_dip_downlift_percent

DAY_NORMAL = "normal"
DAY_CLOSED = "closed"
DAY_MODIFIED_HOURS = "modified_hours"
DAY_EXCEPTIONAL = "exceptional_demand"
DAY_NO_TRADING = "no_trading_recorded"

HOLIDAY_REASON_CATEGORIES = {"Public Holiday", "Festival"}
HOLIDAY_EVENT_TYPES = {"Public Holiday", "Local Holiday", "Festival"}
DIP_EVENT_TYPE = "Expected Low Sales (Dip)"
EXCLUDE_TREATMENT = "Exclude from normal-day history"

# Mirrors SALES_INVOICE_STATUSES in ury_dashboard.py.
SALES_INVOICE_STATUSES = ("Consolidated", "Paid")

_Timestamp = CustomFunction("TIMESTAMP", ["date", "time"])
_Date = CustomFunction("DATE", ["value"])
_SubTime = CustomFunction("SUBTIME", ["value", "offset"])


def _fmt_time(value):
	text = str(value or "")
	return text[:5] if len(text) >= 5 else text


def classify_day(exception, events, traded):
	"""Classify one branch date. Pure function, no DB access."""
	events = list(events or [])
	labels = []
	holiday = False

	if exception:
		# Free-text reason is kept as entered; the fixed category is translated.
		category = exception.get("reason_category")
		if exception.get("reason"):
			labels.append(exception["reason"])
		elif category:
			labels.append(_(category))
		if category in HOLIDAY_REASON_CATEGORIES:
			holiday = True

	has_hours = bool(exception and exception.get("open_time") and exception.get("close_time"))
	if exception and not exception.get("is_closed") and has_hours:
		labels.append(
			_("Opening hours {0}-{1}").format(_fmt_time(exception["open_time"]), _fmt_time(exception["close_time"]))
		)

	for event in events:
		event_type = event.get("event_type") or ""
		label = _(event_type) if event_type else ""
		if event.get("notes"):
			label = f"{label}: {event['notes']}" if label else event["notes"]
		if label:
			labels.append(label)
		if event.get("event_type") in HOLIDAY_EVENT_TYPES:
			holiday = True

	if exception and exception.get("is_closed"):
		state = DAY_CLOSED
	elif has_hours:
		state = DAY_MODIFIED_HOURS
	elif any(e.get("history_treatment") == EXCLUDE_TREATMENT for e in events):
		state = DAY_EXCEPTIONAL
	elif not traded:
		state = DAY_NO_TRADING
	else:
		state = DAY_NORMAL

	return {
		"state": state,
		"holiday": holiday,
		"dip": any(e.get("event_type") == DIP_EVENT_TYPE for e in events),
		"labels": labels,
		"exception": exception.get("name") if exception else None,
		"events": [e.get("name") for e in events],
	}


def get_business_day_hours(branch):
	"""Return the business day start hour for the branch (0 when not configured).

	Capped at 23: a business day cannot start more than 23 hours after midnight.
	The cap also keeps the one extra posting_date day in business_date_range correct.
	"""
	hours = frappe.db.get_value("URY Report Settings", {"branch": branch}, "hours")
	hours = int(hours or 0)
	return min(hours, 23) if hours > 0 else 0


def business_date_field(PInv, hours):
	"""Return a qb term for the business date of a POS Invoice row."""
	if not hours or hours <= 0:
		return PInv.posting_date
	# SUBTIME with an 'HH:00:00' string avoids pypika's INTERVAL rendering, which is not MariaDB-safe.
	return _Date(_SubTime(_Timestamp(PInv.posting_date, PInv.posting_time), f"{int(hours):02d}:00:00"))


def candidate_posting_dates(days, hours):
	"""Return the sorted POS Invoice posting dates that can hold sales of the given business days.

	With no business day offset a business date is its posting date. With an offset,
	an invoice posted after midnight belongs to the previous business day, so each
	day also needs its following posting date.
	"""
	dates = {getdate(d) for d in days or []}
	if hours and hours > 0:
		dates |= {add_days(d, 1) for d in dates}
	return sorted(dates)


def business_date_range(dates, hours):
	"""Return (from_posting_date, to_posting_date) bounding the posting dates to scan."""
	days = [getdate(d) for d in dates]
	if not days:
		return None, None
	last = max(days)
	return min(days), (add_days(last, 1) if hours and hours > 0 else last)


def _load_exceptions(branch, dates):
	if not dates:
		return {}
	rows = frappe.get_all(
		"URY Branch Operating Exception",
		filters={"branch": branch, "exception_date": ["in", [str(getdate(d)) for d in dates]]},
		fields=[
			"name", "exception_date", "is_closed", "open_time", "close_time", "reason_category", "reason",
		],
		order_by="exception_date asc, is_closed desc, name asc",
		ignore_permissions=True,
	)
	result = {}
	for row in rows:
		result.setdefault(getdate(row["exception_date"]), row)  # closed rows first, then lowest name
	return result


def _load_events(branch, dates):
	if not dates:
		return []
	days = [getdate(d) for d in dates]
	return frappe.get_all(
		"URY Sales Event",
		filters={"branch": branch, "from_date": ["<=", max(days)], "to_date": [">=", min(days)]},
		fields=[
			"name", "event_type", "from_date", "to_date", "history_treatment",
			"forecast_adjustment_percent", "notes",
		],
		order_by="from_date asc, name asc",
		ignore_permissions=True,
	)


def get_traded_business_dates(branch, dates, company=None):
	"""Return business dates (in ``dates``) with a submitted POS Invoice at the branch."""
	days = {getdate(d) for d in dates or []}
	if not days:
		return set()

	hours = get_business_day_hours(branch)
	PInv = frappe.qb.DocType("POS Invoice")
	bdate = business_date_field(PInv, hours)
	posting_days = candidate_posting_dates(days, hours)

	query = (
		frappe.qb.from_(PInv)
		.select(bdate.as_("business_date"))
		.distinct()
		.where(PInv.docstatus == 1)
		.where(PInv.status.isin(SALES_INVOICE_STATUSES))
		.where(PInv.branch == branch)
		.where(PInv.posting_date.isin(posting_days))
	)
	if company:
		query = query.where(PInv.company == company)
	rows = query.run(as_dict=True)
	return {getdate(r["business_date"]) for r in rows} & days


def _events_for_date(events, day):
	return [
		e
		for e in events
		if getdate(e["from_date"]) <= day <= getdate(e.get("to_date") or e["from_date"])
	]


def get_day_states(branch, dates, company=None):
	"""Return {date_iso: classify_day result} for the branch and dates."""
	days = sorted({getdate(d) for d in dates or []})
	if not days:
		return {}
	exceptions = _load_exceptions(branch, days)
	events = _load_events(branch, days)
	traded = get_traded_business_dates(branch, days, company)
	return {
		day.isoformat(): classify_day(exceptions.get(day), _events_for_date(events, day), day in traded)
		for day in days
	}


def get_plan_date_context(branch, plan_date):
	"""Return holiday/closure/dip context for a plan date.

	A closed plan date can also carry a dip percent, so callers must check `closed` first.
	"""
	day = getdate(plan_date)
	exception = _load_exceptions(branch, [day]).get(day)
	events = _events_for_date(_load_events(branch, [day]), day)
	info = classify_day(exception, events, True)

	dip_percent = 0.0
	for event in events:
		if event.get("event_type") != DIP_EVENT_TYPE:
			continue
		adjustment = flt(event.get("forecast_adjustment_percent"))
		value = abs(adjustment) if adjustment < 0 else flt(get_dip_downlift_percent())
		dip_percent = max(dip_percent, min(max(value, 0.0), 90.0))

	return {
		"holiday": info["holiday"],
		"closed": info["state"] == DAY_CLOSED,
		"modified_hours": info["state"] == DAY_MODIFIED_HOURS,
		"dip_percent": dip_percent,
		"labels": info["labels"],
		"exception": info["exception"],
		"events": info["events"],
	}
