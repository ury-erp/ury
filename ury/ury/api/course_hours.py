"""Optional serving hours on URY Menu Course."""

from datetime import timedelta

import frappe
from frappe.utils import now_datetime

from ury.ury.utils.branch_settings import get_branch_menu


def _time_of_day(value):
	"""A Time field value as a timedelta since midnight, or None when blank."""
	if value is None or value == "":
		return None
	# Midnight is timedelta(0), which is falsy but set.
	if isinstance(value, timedelta):
		return value
	hours, minutes, seconds = (str(value).split(":") + ["0"])[:3]
	return timedelta(hours=int(hours), minutes=int(minutes), seconds=float(seconds))


def is_within_hours(available_from, available_to, now):
	"""Whether `now` (a timedelta since midnight) is inside the window.

	The start is included and the end is not. A blank side is open ended, and a
	start later than the end crosses midnight.
	"""
	start = _time_of_day(available_from)
	end = _time_of_day(available_to)
	if start == end:
		return True
	if start is None:
		return now < end
	if end is None:
		return now >= start
	if start < end:
		return start <= now < end
	return now >= start or now < end


def get_closed_courses(courses):
	"""The names in `courses` that are outside their serving hours right now."""
	names = list({course for course in courses if course})
	if not names:
		return set()

	timed = [
		row
		for row in frappe.get_all(
			"URY Menu Course",
			filters={"name": ["in", names]},
			fields=["name", "available_from", "available_to"],
		)
		if _time_of_day(row.get("available_from")) is not None
		or _time_of_day(row.get("available_to")) is not None
	]
	if not timed:
		return set()

	current = now_datetime()
	now = timedelta(hours=current.hour, minutes=current.minute, seconds=current.second)
	return {
		row.get("name")
		for row in timed
		if not is_within_hours(row.get("available_from"), row.get("available_to"), now)
	}


def get_closed_items(branch, items):
	"""The `items` not served now, for price lists that carry no course themselves.

	An aggregator sells from its own price list, so the course comes from the
	branch's default menu. An item that is not on that menu has no hours.
	"""
	menu = get_branch_menu(branch) if items else None
	if not menu:
		return set()
	rows = frappe.get_all(
		"URY Menu Item",
		filters={"parent": menu, "item": ["in", list(items)]},
		fields=["item", "course"],
	)
	closed = get_closed_courses(row.course for row in rows)
	return {row.item for row in rows if row.course in closed}
