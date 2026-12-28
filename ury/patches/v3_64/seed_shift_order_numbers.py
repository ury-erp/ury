"""Continue the order numbers of open shifts after the move to shift counters.

For every open, submitted POS Opening Entry, raise both of its Series counters
to the highest number its shift has already given out. Counters are never
lowered, so the patch is safe to run again. Returns are skipped: they carry
the number of their bill.
"""

import frappe
from frappe.query_builder import DocType

from ury.ury.api.ury_kot_order_number import _order_series, ensure_series

AGR_PREFIX = "AGR - "


def execute():
	for entry in frappe.get_all(
		"POS Opening Entry",
		filters={"status": "Open", "docstatus": 1},
		fields=["name", "pos_profile", "creation"],
	):
		regular, aggregator = _highest_numbers(entry)
		_raise_series(_order_series(entry.name), regular)
		_raise_series(_order_series(entry.name, aggregator=True), aggregator)


def _highest_numbers(entry):
	invoices = frappe.get_all(
		"POS Invoice",
		filters={
			"pos_profile": entry.pos_profile,
			"creation": (">=", entry.creation),
			"is_return": 0,
			"custom_ury_order_number": ("is", "set"),
		},
		pluck="custom_ury_order_number",
	)
	regular = aggregator = 0
	for number in map(str, invoices):
		if number.startswith(AGR_PREFIX):
			value = number[len(AGR_PREFIX) :]
			if value.isdecimal():
				aggregator = max(aggregator, int(value))
		elif number.isdecimal():
			regular = max(regular, int(number))
	return regular, aggregator


def _raise_series(key, value):
	ensure_series(key, value)
	series = DocType("Series")
	frappe.qb.update(series).set(series.current, value).where(
		(series.name == key) & (series.current < value)
	).run()
