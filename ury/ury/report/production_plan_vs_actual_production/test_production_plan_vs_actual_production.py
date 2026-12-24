# Copyright (c) 2026, Tridz Technologies and contributors
# For license information, please see license.txt

import datetime
import unittest
from types import SimpleNamespace

from ury.ury.report.production_plan_vs_actual_production.production_plan_vs_actual_production import (
	build_row,
	execution_gap,
	fill_made_to_order,
	get_order_production,
	planner_override,
	sort_rows,
	with_total_row,
)


def make_line(**overrides):
	values = {
		"production_plan": "PP-0001",
		"plan_docstatus": 1,
		"plan_status": "Submitted",
		"plan_department": "KITCHEN",
		"block": "KITCHEN-LUNCH",
		"item_code": "ITEM-A",
		"planned_start_date": "2026-12-10 08:00:00",
		"planned_qty": 12,
		"produced_qty": 10,
		"suggested_qty": 10,
		"item_department": None,
	}
	values.update(overrides)
	return SimpleNamespace(**values)


class TestVarianceHelpers(unittest.TestCase):
	def test_planner_override_is_approved_minus_suggested(self):
		self.assertEqual(planner_override(12, 10), 2.0)

	def test_override_blank_without_suggestion(self):
		self.assertIsNone(planner_override(2, 0))

	def test_override_and_gap_blank_before_submit(self):
		self.assertIsNone(planner_override(None, 10))
		self.assertIsNone(execution_gap(8, None))

	def test_execution_gap_is_produced_minus_approved(self):
		self.assertEqual(execution_gap(10, 12), -2.0)


class TestMadeToOrder(unittest.TestCase):
	def test_produced_comes_from_the_order_work_orders_once(self):
		lines = [
			make_line(custom_ury_no_work_order=1, produced_qty=0, block=block)
			for block in ("KITCHEN-LUNCH", "KITCHEN-DINNER")
		]
		fill_made_to_order(lines, {(datetime.date(2026, 12, 10), "ITEM-A"): 7.0})
		self.assertEqual([line.produced_qty for line in lines], [7.0, 0.0])

	def test_planned_rows_keep_their_own_produced_qty(self):
		lines = [make_line(custom_ury_no_work_order=0)]
		fill_made_to_order(lines, {(datetime.date(2026, 12, 10), "ITEM-A"): 7.0})
		self.assertEqual(lines[0].produced_qty, 10)

	def test_order_production_query_runs(self):
		filters = SimpleNamespace(company="_none", branch="_none", from_date="2026-12-01", to_date="2026-12-31")
		self.assertEqual(get_order_production(filters), {})


class TestBuildRow(unittest.TestCase):
	def test_submitted_plan_has_approved_and_gap(self):
		row = build_row(make_line(), {"KITCHEN-LUNCH": 2})
		self.assertEqual(row["approved_qty"], 12.0)
		self.assertEqual(row["planner_override"], 2.0)
		self.assertEqual(row["execution_gap"], -2.0)
		self.assertEqual(row["block_sequence"], 2)
		self.assertEqual(str(row["date"]), "2026-12-10")

	def test_draft_plan_has_no_approved_qty(self):
		row = build_row(make_line(plan_docstatus=0, plan_status="Draft"), {})
		self.assertIsNone(row["approved_qty"])
		self.assertIsNone(row["execution_gap"])

	def test_item_department_wins_over_plan_department(self):
		row = build_row(make_line(item_department="BAR"), {})
		self.assertEqual(row["department"], "BAR")
		row = build_row(make_line(item_department=None), {})
		self.assertEqual(row["department"], "KITCHEN")


class TestSortRows(unittest.TestCase):
	def test_sorts_by_date_department_block_sequence_item(self):
		rows = [
			{"date": datetime.date(2026, 12, 11), "department": "BAR", "block_sequence": 1, "item_code": "A"},
			{"date": datetime.date(2026, 12, 10), "department": "KITCHEN", "block_sequence": 2, "item_code": "A"},
			{"date": datetime.date(2026, 12, 10), "department": "KITCHEN", "block_sequence": 1, "item_code": "B"},
			{"date": datetime.date(2026, 12, 10), "department": "KITCHEN", "block_sequence": 1, "item_code": "A"},
		]
		ordered = [(str(row["date"]), row["item_code"]) for row in sort_rows(rows)]
		self.assertEqual(ordered, [
			("2026-12-10", "A"),
			("2026-12-10", "B"),
			("2026-12-10", "A"),
			("2026-12-11", "A"),
		])


class TestTotalRow(unittest.TestCase):
	def setUp(self):
		self.rows = [
			{"suggested_qty": 10.0, "approved_qty": 12.0, "produced_qty": 10.0,
			 "planner_override": 2.0, "execution_gap": -2.0, "status": "Submitted"},
			{"suggested_qty": 5.0, "approved_qty": None, "produced_qty": 3.0,
			 "planner_override": None, "execution_gap": None, "status": "Draft"},
		]

	def test_total_sums_quantities_over_submitted_rows_for_blank_columns(self):
		total = with_total_row(self.rows)[-1]
		self.assertEqual(total["suggested_qty"], 15.0)
		self.assertEqual(total["produced_qty"], 13.0)
		# Draft rows have no approved qty, so they add nothing to these columns.
		self.assertEqual(total["approved_qty"], 12.0)
		self.assertEqual(total["planner_override"], 2.0)
		self.assertEqual(total["execution_gap"], -2.0)

	def test_total_blank_when_no_row_is_submitted(self):
		drafts = [dict(self.rows[1])]
		total = with_total_row(drafts)[-1]
		self.assertIsNone(total["approved_qty"])
		self.assertIsNone(total["execution_gap"])

	def test_total_leaves_text_columns_blank(self):
		total = with_total_row(self.rows)[-1]
		self.assertEqual(total["status"], "Total")
		self.assertNotIn("item_code", total)

	def test_no_total_row_for_empty_report(self):
		self.assertEqual(with_total_row([]), [])


if __name__ == "__main__":
	unittest.main()
