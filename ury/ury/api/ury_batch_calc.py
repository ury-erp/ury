"""Production sizing for batch production (Release 1).

Pure functions, no database access. Decimal arithmetic so that quantities such
as 7.8 kg rounded to a multiple of 0.1 do not pick up float error.

Rules (track sa-batch-production-release-1, PLAN.md section 2.1):

- net demand = max(0, demand - usable stock)
- production = net demand rounded UP to a multiple of Minimum Production Qty
  when both are positive; otherwise the exact net demand
- issue request = shortfall rounded UP to a multiple of the store issue
  multiple when both are positive; otherwise the exact shortfall
"""

from decimal import ROUND_CEILING, Decimal


def _d(value) -> Decimal:
	if value is None or value == "":
		return Decimal(0)
	if isinstance(value, Decimal):
		return value
	return Decimal(str(value))


def net_demand(demand, usable_stock) -> float:
	"""Demand not covered by usable stock, never below zero."""
	return float(max(Decimal(0), _d(demand) - _d(usable_stock)))


def round_up_to_multiple(qty, multiple) -> float:
	"""Round `qty` up to the next multiple of `multiple`.

	Zero or negative `qty` returns 0. Empty, zero or negative `multiple` means
	no rounding and returns `qty` unchanged.
	"""
	q = _d(qty)
	m = _d(multiple)
	if q <= 0:
		return 0.0
	if m <= 0:
		return float(q)
	steps = (q / m).to_integral_value(rounding=ROUND_CEILING)
	return float(steps * m)


def production_qty(demand, usable_stock, minimum_production_qty) -> float:
	"""Quantity to manufacture for `demand` given `usable_stock`.

	>>> production_qty(5, 0, 4)
	8.0
	>>> production_qty(3, 3, 4)
	0.0
	>>> production_qty(5, 0, 0)
	5.0
	"""
	return round_up_to_multiple(net_demand(demand, usable_stock), minimum_production_qty)


def issue_request_qty(need, usable_kitchen_stock, issue_multiple) -> float:
	"""Ingredient quantity to request from the store, rounded to the issue multiple."""
	return round_up_to_multiple(net_demand(need, usable_kitchen_stock), issue_multiple)
