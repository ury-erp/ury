# Copyright (c) 2026, Tridz Technologies and contributors
# For license information, please see license.txt

import datetime
import unittest
from types import SimpleNamespace

from ury.ury.report.sales_plan_vs_actual_sales.sales_plan_vs_actual_sales import (
	actual_by_key,
	block_for_minute,
	build_rows,
	group_block_demand,
	minute_of,
	planned_by_key,
	signed_qty,
	variance_of,
)

WINDOWS = [("breakfast", 0, 600), ("lunch", 600, 1440)]


class TestBlockForMinute(unittest.TestCase):
	def test_minute_maps_to_window_by_start_inclusive_end_exclusive(self):
		self.assertEqual(block_for_minute(WINDOWS, 0), "breakfast")
		self.assertEqual(block_for_minute(WINDOWS, 599), "breakfast")
		self.assertEqual(block_for_minute(WINDOWS, 600), "lunch")

	def test_no_windows_or_no_time_gives_empty_block(self):
		self.assertEqual(block_for_minute([], 100), "")
		self.assertEqual(block_for_minute(WINDOWS, None), "")

	def test_minute_of_reads_time_string(self):
		self.assertEqual(minute_of("10:30:00"), 630)
		self.assertIsNone(minute_of(None))


class TestVariance(unittest.TestCase):
	def test_variance_and_percent(self):
		self.assertEqual(variance_of(10, 12), (2.0, 20.0))
		self.assertEqual(variance_of(4, 0), (-4.0, -100.0))

	def test_percent_blank_when_nothing_planned(self):
		self.assertEqual(variance_of(0, 3), (3.0, None))


class TestSignedQty(unittest.TestCase):
	def test_returns_count_negative(self):
		self.assertEqual(signed_qty(2, 1), -2)
		self.assertEqual(signed_qty(3, 0), 3)


class TestPlannedByKey(unittest.TestCase):
	def setUp(self):
		self.lines = [
			SimpleNamespace(sales_plan="SP-1", plan_date=datetime.date(2026, 12, 10), item_code="ITEM-A", qty=10),
			SimpleNamespace(sales_plan="SP-1", plan_date=datetime.date(2026, 12, 10), item_code="ITEM-A", qty=0),
		]

	def test_item_without_block_demand_stays_on_empty_block(self):
		planned = planned_by_key(self.lines, {})
		self.assertEqual(planned, {("2026-12-10", "ITEM-A", ""): 10.0})

	def test_block_demand_splits_planned_qty_without_double_counting(self):
		demand = group_block_demand([
			SimpleNamespace(sales_plan="SP-1", item_code="ITEM-A", block="b1", demand=6),
			SimpleNamespace(sales_plan="SP-1", item_code="ITEM-A", block="b2", demand=4),
		])
		planned = planned_by_key(self.lines, demand)
		self.assertEqual(planned, {
			("2026-12-10", "ITEM-A", "b1"): 6.0,
			("2026-12-10", "ITEM-A", "b2"): 4.0,
		})


class TestActualByKey(unittest.TestCase):
	def test_sold_lines_bucket_into_department_windows(self):
		sold = [
			SimpleNamespace(posting_date=datetime.date(2026, 12, 10), posting_time="09:00:00", is_return=0, item_code="ITEM-A", qty=2),
			SimpleNamespace(posting_date=datetime.date(2026, 12, 10), posting_time="13:00:00", is_return=0, item_code="ITEM-A", qty=3),
			SimpleNamespace(posting_date=datetime.date(2026, 12, 10), posting_time="13:30:00", is_return=1, item_code="ITEM-A", qty=1),
		]
		actual = actual_by_key(sold, {"ITEM-A": "KITCHEN"}, {"KITCHEN": WINDOWS})
		self.assertEqual(actual, {
			("2026-12-10", "ITEM-A", "breakfast"): 2.0,
			("2026-12-10", "ITEM-A", "lunch"): 2.0,
		})

	def test_unmapped_item_has_empty_block(self):
		sold = [SimpleNamespace(posting_date=datetime.date(2026, 12, 10), posting_time=None, is_return=0, item_code="ITEM-B", qty=5)]
		self.assertEqual(actual_by_key(sold, {}, {}), {("2026-12-10", "ITEM-B", ""): 5.0})


class TestBuildRows(unittest.TestCase):
	def test_merges_planned_and_actual_and_filters_department(self):
		planned = {("2026-12-10", "ITEM-A", ""): 10.0, ("2026-12-10", "ITEM-C", ""): 4.0}
		actual = {("2026-12-10", "ITEM-A", ""): 12.0, ("2026-12-10", "ITEM-B", ""): 1.0}
		departments = {"ITEM-A": "KITCHEN", "ITEM-B": "BAR", "ITEM-C": "KITCHEN"}

		rows = build_rows(planned, actual, departments, {}, department="KITCHEN")

		self.assertEqual([row["item_code"] for row in rows], ["ITEM-A", "ITEM-C"])
		self.assertEqual(rows[0]["variance"], 2.0)
		self.assertEqual(rows[0]["variance_pct"], 20.0)
		self.assertEqual(rows[1]["actual_qty"], 0.0)
		self.assertEqual(rows[1]["variance_pct"], -100.0)


if __name__ == "__main__":
	unittest.main()
