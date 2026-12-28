# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt
"""What the kitchen still has to cook once cancel KOTs are taken into account.

Saved KOTs are never edited when an order is reduced; the reduction lives on a
separate cancel KOT. These helpers combine the two for display and posting.
"""

from datetime import timedelta

import frappe
from frappe.utils import flt, get_datetime

# "Duplicate" is the scheduler's fallback KOT for a bill that never reached the kitchen.
ORDER_KOT_TYPES = ("New Order", "Order Modified", "Duplicate")
CANCEL_KOT_TYPES = ("Cancelled", "Partially cancelled")


def get_reduced_quantities(invoices):
	"""Map `URY KOT Items` row name -> quantity left, for reduced rows only."""
	invoices = sorted({invoice for invoice in invoices if invoice})
	if not invoices:
		return {}

	kots = frappe.get_all(
		"URY KOT",
		filters={
			"invoice": ["in", invoices],
			"docstatus": 1,
			"type": ["in", ORDER_KOT_TYPES + CANCEL_KOT_TYPES],
		},
		fields=["name", "invoice", "production", "type", "creation", "order_status", "production_time"],
		order_by="creation asc",
	)
	if not any(kot.type in CANCEL_KOT_TYPES for kot in kots):
		return {}

	rows = frappe.get_all(
		"URY KOT Items",
		filters={"parent": ["in", [kot.name for kot in kots]], "parenttype": "URY KOT"},
		fields=["name", "parent", "item", "quantity", "cancelled_qty", "reservation_line_key"],
		order_by="idx asc",
	)
	return allocate_cancellations(kots, rows)


def get_quantity_left(kot, kot_item, quantity):
	"""Quantity still to be made for one `URY KOT Items` row of `quantity`."""
	if not kot:
		return quantity
	invoice = frappe.db.get_value("URY KOT", kot, "invoice")
	return get_reduced_quantities([invoice]).get(kot_item, quantity)


def allocate_cancellations(kots, rows):
	"""Take each cancelled quantity off the order rows it belongs to.

	`kots` must be sorted by creation. A cancel KOT only affects rows of the same
	invoice and production unit that were sent before it, so food ordered after
	the cancellation is never reduced.
	"""
	rows_by_kot = {}
	for row in rows:
		rows_by_kot.setdefault(row.parent, []).append(row)

	remaining = {}
	reduced = set()
	for cancel_kot in (kot for kot in kots if kot.type in CANCEL_KOT_TYPES):
		earlier_kots = [kot for kot in kots if _is_order_before(kot, cancel_kot)]
		for cancel_row in rows_by_kot.get(cancel_kot.name, []):
			to_cancel = abs(flt(cancel_row.cancelled_qty))
			for row in _matching_rows(cancel_row, cancel_kot, earlier_kots, rows_by_kot):
				available = remaining.setdefault(row.name, flt(row.quantity))
				taken = min(available, to_cancel)
				if taken <= 0:
					continue
				remaining[row.name] = flt(available - taken, 9)
				to_cancel = flt(to_cancel - taken, 9)
				reduced.add(row.name)

	return {name: remaining[name] for name in reduced}


def get_fully_cancelled_kots(kot_names, reduced):
	"""Names of the KOTs that have no row left to cook."""
	if not kot_names or not reduced:
		return set()

	rows = frappe.get_all(
		"URY KOT Items",
		filters={"parent": ["in", list(kot_names)], "parenttype": "URY KOT"},
		fields=["name", "parent"],
	)
	open_kots = {row.parent for row in rows if reduced.get(row.name, 1) > 0}
	return {row.parent for row in rows} - open_kots


def is_cancellation_resolved(rows):
	"""True when every cancelled row was returned to stock or marked as wasted."""
	cancelled = [row for row in rows if flt(row.get("cancelled_qty"))]
	return bool(cancelled) and all(
		(row.get("disposition") or "Pending") != "Pending" for row in cancelled
	)


def get_resolved_cancel_kots(kot_names):
	"""Names of the cancel KOTs that need nothing more from the kitchen."""
	if not kot_names:
		return set()

	rows_by_kot = {}
	for row in frappe.get_all(
		"URY KOT Items",
		filters={"parent": ["in", list(kot_names)], "parenttype": "URY KOT"},
		fields=["parent", "cancelled_qty", "disposition"],
	):
		rows_by_kot.setdefault(row.parent, []).append(row)
	return {name for name, rows in rows_by_kot.items() if is_cancellation_resolved(rows)}


def _is_order_before(kot, cancel_kot):
	return (
		kot.type in ORDER_KOT_TYPES
		and kot.invoice == cancel_kot.invoice
		and kot.production == cancel_kot.production
		and get_datetime(kot.creation) < get_datetime(cancel_kot.creation)
	)


def _matching_rows(cancel_row, cancel_kot, earlier_kots, rows_by_kot):
	"""Rows of the cancelled item, in the order the cancellation should use them.

	The exact order line comes first (some cancel paths carry no line key, or one
	that never matched), then food not yet served, then the latest KOT.
	"""
	candidates = []
	for position, kot in enumerate(earlier_kots):
		served = _was_served_before(kot, cancel_kot)
		for row in rows_by_kot.get(kot.name, []):
			if row.item != cancel_row.item:
				continue
			same_line = bool(
				cancel_row.reservation_line_key
				and row.reservation_line_key == cancel_row.reservation_line_key
			)
			candidates.append(((not same_line, served, -position), row))
	return [row for _, row in sorted(candidates, key=lambda candidate: candidate[0])]


def _was_served_before(kot, cancel_kot):
	# Compare with the time of the cancellation: a KOT served later must keep
	# the same share, or quantities would jump between tickets.
	if kot.order_status != "Served":
		return False
	served_at = get_datetime(kot.creation) + timedelta(minutes=flt(kot.production_time))
	return served_at <= get_datetime(cancel_kot.creation)
