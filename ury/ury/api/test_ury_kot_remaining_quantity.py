# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# See license.txt
"""A partial cancellation must only take off what was cancelled."""

from datetime import datetime, timedelta
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api.ury_kot_remaining_quantity import (
	allocate_cancellations,
	get_fully_cancelled_kots,
	get_quantity_left,
	get_reduced_quantities,
	get_resolved_cancel_kots,
)

MODULE = "ury.ury.api.ury_kot_remaining_quantity"
START = datetime(2026, 1, 1, 12, 0, 0)


def _kot(name, minute, type="New Order", production="Kitchen", invoice="INV-1", served_after=None):
	return frappe._dict(
		name=name,
		type=type,
		production=production,
		invoice=invoice,
		creation=START + timedelta(minutes=minute),
		order_status="Served" if served_after is not None else "Ready For Prepare",
		production_time=str(served_after) if served_after is not None else None,
	)


def _cancel(name, minute, **kwargs):
	return _kot(name, minute, type="Partially cancelled", **kwargs)


def _row(name, parent, quantity=0, cancelled_qty=0, item="Biryani", key=None):
	return frappe._dict(
		name=name,
		parent=parent,
		item=item,
		quantity=quantity,
		cancelled_qty=cancelled_qty,
		reservation_line_key=key,
	)


class TestAllocateCancellations(FrappeTestCase):
	def test_reduces_only_the_cancelled_item(self):
		kots = [_kot("K1", 0), _cancel("C1", 5)]
		rows = [_row("A", "K1", 3), _row("B", "K1", 2, item="Naan"), _row("X", "C1", 3, 1)]

		self.assertEqual(allocate_cancellations(kots, rows), {"A": 2})

	def test_reduces_a_fallback_ticket(self):
		kots = [_kot("K1", 0, type="Duplicate"), _cancel("C1", 5)]
		rows = [_row("A", "K1", 3), _row("X", "C1", 3, 1)]

		self.assertEqual(allocate_cancellations(kots, rows), {"A": 2})

	def test_cancelling_everything_leaves_zero(self):
		kots = [_kot("K1", 0), _cancel("C1", 5)]
		rows = [_row("A", "K1", 3), _row("X", "C1", 3, 3)]

		self.assertEqual(allocate_cancellations(kots, rows), {"A": 0})

	def test_quantity_is_taken_once_across_two_tickets(self):
		# 3 sent, 1 more sent, then cut to 2.
		kots = [_kot("K1", 0), _kot("K2", 3, type="Order Modified"), _cancel("C1", 5)]
		rows = [_row("A", "K1", 3), _row("B", "K2", 1), _row("X", "C1", 4, 2)]

		self.assertEqual(allocate_cancellations(kots, rows), {"B": 0, "A": 2})

	def test_food_ordered_after_the_cancel_is_not_reduced(self):
		# 3 sent, cut to 2, then 1 added.
		kots = [_kot("K1", 0), _cancel("C1", 5), _kot("K2", 8, type="Order Modified")]
		rows = [_row("A", "K1", 3), _row("X", "C1", 3, 1), _row("B", "K2", 1)]

		self.assertEqual(allocate_cancellations(kots, rows), {"A": 2})

	def test_two_cancels_add_up(self):
		kots = [_kot("K1", 0), _cancel("C1", 5), _cancel("C2", 6)]
		rows = [_row("A", "K1", 3), _row("X", "C1", 3, 1), _row("Y", "C2", 2, 1)]

		self.assertEqual(allocate_cancellations(kots, rows), {"A": 1})

	def test_each_production_unit_is_reduced_once(self):
		kots = [
			_kot("K1", 0),
			_kot("B1", 0, production="Bar"),
			_cancel("C1", 5),
			_cancel("C2", 5, production="Bar"),
		]
		rows = [_row("A", "K1", 3), _row("B", "B1", 3), _row("X", "C1", 3, 1), _row("Y", "C2", 3, 1)]

		self.assertEqual(allocate_cancellations(kots, rows), {"A": 2, "B": 2})

	def test_other_invoices_are_not_touched(self):
		kots = [_kot("K1", 0, invoice="INV-2"), _cancel("C1", 5)]
		rows = [_row("A", "K1", 3), _row("X", "C1", 3, 1)]

		self.assertEqual(allocate_cancellations(kots, rows), {})

	def test_line_key_picks_the_right_line_of_the_same_item(self):
		kots = [_kot("K1", 0), _cancel("C1", 5)]
		rows = [_row("A", "K1", 2, key="line-1"), _row("B", "K1", 2, key="line-2"), _row("X", "C1", 2, 1, key="line-2")]

		self.assertEqual(allocate_cancellations(kots, rows), {"B": 1})

	def test_unknown_or_missing_line_key_falls_back_to_the_item(self):
		for key in (None, "ref:other"):
			with self.subTest(key=key):
				kots = [_kot("K1", 0), _cancel("C1", 5)]
				rows = [_row("A", "K1", 3, key="pos:BIRYANI:1"), _row("X", "C1", 3, 1, key=key)]

				self.assertEqual(allocate_cancellations(kots, rows), {"A": 2})

	def test_unserved_food_is_reduced_before_served_food(self):
		kots = [_kot("K1", 0), _kot("K2", 1, type="Order Modified", served_after=2), _cancel("C1", 5)]
		rows = [_row("A", "K1", 3), _row("B", "K2", 2), _row("X", "C1", 5, 1)]

		self.assertEqual(allocate_cancellations(kots, rows), {"A": 2})

	def test_serving_a_ticket_later_does_not_move_the_reduction(self):
		rows = [_row("A", "K1", 3), _row("B", "K2", 2), _row("X", "C1", 5, 1)]
		waiting = [_kot("K1", 0), _kot("K2", 1, type="Order Modified"), _cancel("C1", 5)]
		served = [_kot("K1", 0), _kot("K2", 1, type="Order Modified", served_after=10), _cancel("C1", 5)]

		self.assertEqual(allocate_cancellations(waiting, rows), {"B": 1})
		self.assertEqual(allocate_cancellations(served, rows), {"B": 1})

	def test_decimal_quantities_leave_no_residue(self):
		kots = [_kot("K1", 0), _cancel("C1", 5)]
		rows = [_row("A", "K1", 0.3), _row("X", "C1", 0.3, 0.1)]

		self.assertEqual(allocate_cancellations(kots, rows), {"A": 0.2})


class TestQueries(FrappeTestCase):
	def test_no_invoices_runs_no_query(self):
		with patch(f"{MODULE}.frappe.get_all") as get_all:
			self.assertEqual(get_reduced_quantities([None]), {})
		get_all.assert_not_called()

	def test_orders_without_a_cancel_skip_the_item_query(self):
		with patch(f"{MODULE}.frappe.get_all", return_value=[_kot("K1", 0)]) as get_all:
			self.assertEqual(get_reduced_quantities(["INV-1"]), {})
		get_all.assert_called_once()

	def test_only_tickets_with_nothing_left_are_fully_cancelled(self):
		rows = [_row("A", "K1"), _row("B", "K1"), _row("C", "K2")]
		with patch(f"{MODULE}.frappe.get_all", return_value=rows):
			result = get_fully_cancelled_kots(["K1", "K2"], {"A": 0, "C": 0})

		self.assertEqual(result, {"K2"})

	def test_only_resolved_cancel_tickets_are_returned(self):
		rows = [
			frappe._dict(parent="CNCL-1", cancelled_qty=1, disposition="Wasted"),
			frappe._dict(parent="CNCL-2", cancelled_qty=1, disposition="Wasted"),
			frappe._dict(parent="CNCL-2", cancelled_qty=1, disposition="Pending"),
			frappe._dict(parent="CNCL-3", cancelled_qty=0, disposition="Wasted"),
		]
		with patch(f"{MODULE}.frappe.get_all", return_value=rows):
			self.assertEqual(get_resolved_cancel_kots(["CNCL-1", "CNCL-2", "CNCL-3"]), {"CNCL-1"})

	def test_quantity_left_is_the_reduced_or_the_full_quantity(self):
		with patch(f"{MODULE}.frappe.db.get_value", return_value="INV-1"), patch(
			f"{MODULE}.get_reduced_quantities", return_value={"A": 2, "B": 0}
		):
			self.assertEqual(get_quantity_left("K1", "A", 3), 2)
			self.assertEqual(get_quantity_left("K1", "B", 1), 0)
			self.assertEqual(get_quantity_left("K1", "C", 5), 5)
