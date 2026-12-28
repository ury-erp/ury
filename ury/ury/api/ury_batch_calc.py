"""Production sizing for batch production (Release 1).

Pure functions, no database access. Decimal arithmetic so that quantities such
as 7.8 kg rounded to a multiple of 0.1 do not pick up float error.

Rules (track sa-batch-production-release-1, PLAN.md section 2.1):

- net demand = max(0, demand - usable stock)
- production = net demand rounded UP to a multiple of Minimum Production Qty
  when both are positive; otherwise the exact net demand
- issue request = shortfall rounded UP to a multiple of the store issue
  multiple when both are positive; otherwise the exact shortfall

Production Blocks (Pre-Produced items only, `size_production`):

- Production Cut = rounding threshold: a remainder above it costs one more batch
- Batch Size = multiple that production rounds up to
- Minimum Production Qty = floor applied after batch rounding
"""

from decimal import ROUND_CEILING, Decimal

import frappe
from frappe import _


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


def size_production(
	demand,
	carried_shortfall,
	usable_stock,
	batch_size,
	production_cut,
	minimum_production_qty,
	whole_number=False,
) -> dict:
	"""Size a Pre-Produced item's production run from its batch rules.

	Formula:
	net = max(0, demand + carried_shortfall - usable_stock), ceiled to a whole
	number when `whole_number`. Batches = whole batches of `batch_size`, plus one
	more when the remainder is above `production_cut`. Final = batches rounded
	up to `minimum_production_qty`, or 0 when nothing is produced.

	With batch 10, cut 3, minimum 20 (net -> final):
	>>> [size_production(n, 0, 0, 10, 3, 20)["final_qty"] for n in (2, 5, 13, 14, 25)]
	[0.0, 20.0, 20.0, 20.0, 30.0]
	>>> size_production(5, 0, 0, 10, 3, 20)["minimum_applied"]
	True
	>>> size_production(0.1, 0, 0, 0.1, 0, 0)["final_qty"]
	0.1
	"""
	d_demand = _d(demand)
	d_carried = _d(carried_shortfall)
	d_stock = _d(usable_stock)
	net = max(Decimal(0), d_demand + d_carried - d_stock)
	if whole_number:
		net = net.to_integral_value(rounding=ROUND_CEILING)
	rounded = _round_to_batches(net, _d(batch_size), _d(production_cut))
	final, minimum_applied = _apply_minimum(rounded, _d(minimum_production_qty))
	return {
		"demand": float(d_demand),
		"carried_shortfall": float(d_carried),
		"usable_stock": float(d_stock),
		"net_qty": float(net),
		"rounded_qty": float(rounded),
		"minimum_applied": minimum_applied,
		"final_qty": float(final),
	}


def split_whole_number_nets(nets) -> list[float]:
	"""Round each block's net up to a whole number without inflating the day total.

	`nets` are the unrounded per-block quantities of one whole-number item, in
	block order. Each block is ceiled on its own, then the excess over the ceiled
	day total (ceiling of the sum) is taken off the last block with qty, walking
	backwards when a block would go below zero. The result sums to the day total.

	>>> split_whole_number_nets([13.8, 9.2])
	[14.0, 9.0]
	>>> split_whole_number_nets([0.5, 0.5])
	[1.0, 0.0]
	"""
	blocks = [max(Decimal(0), _d(n)) for n in nets]
	ceiled = [v.to_integral_value(rounding=ROUND_CEILING) for v in blocks]
	target = sum(blocks, Decimal(0)).to_integral_value(rounding=ROUND_CEILING)
	excess = sum(ceiled, Decimal(0)) - target
	for index in reversed(range(len(ceiled))):
		if excess <= 0:
			break
		taken = min(ceiled[index], excess)
		ceiled[index] -= taken
		excess -= taken
	return [float(v) for v in ceiled]


def validate_batch_rules(batch_size, production_cut, minimum_production_qty, whole_number=False) -> None:
	"""Raise ValidationError when the batch rule values cannot form a valid plan."""
	batch = _d(batch_size)
	cut = _d(production_cut)
	minimum = _d(minimum_production_qty)
	if min(batch, cut, minimum) < 0:
		frappe.throw(
			_("Batch Size, Production Cut and Minimum Production must not be negative."),
			frappe.ValidationError,
		)
	if cut > 0 and batch <= 0:
		frappe.throw(_("Production Cut needs a Batch Size."), frappe.ValidationError)
	if batch > 0 and cut >= batch:
		frappe.throw(_("Production Cut must be less than Batch Size."), frappe.ValidationError)
	if whole_number and not all(_is_whole(v) for v in (batch, cut, minimum)):
		frappe.throw(
			_("Batch Size, Production Cut and Minimum Production must be whole numbers for this UOM."),
			frappe.ValidationError,
		)


def _round_to_batches(net: Decimal, batch_size: Decimal, production_cut: Decimal) -> Decimal:
	# No batch size means no batch rounding: produce exactly the net quantity.
	if net == 0:
		return Decimal(0)
	if batch_size <= 0:
		return net
	full, remainder = divmod(net, batch_size)
	batches = full + (1 if remainder > production_cut else 0)
	return batches * batch_size


def _apply_minimum(rounded: Decimal, minimum: Decimal) -> tuple[Decimal, bool]:
	# Nothing produced stays 0; the minimum only applies to a real run.
	if rounded == 0:
		return Decimal(0), False
	final = max(rounded, minimum)
	return final, final > rounded


def _is_whole(value: Decimal) -> bool:
	return value == value.to_integral_value()
