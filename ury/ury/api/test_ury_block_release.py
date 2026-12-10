"""Block release gate and refresh (WP8).

TestReleaseRules is pure. TestBlockRelease runs on real records inside the
rolled-back BatchTestCase transaction. Plan date is today, so block 1 (due
00:01, lead 0) is open and block 2 (due 23:59, lead 0) is not.
"""

import datetime
import json
import unittest

import frappe
from frappe.utils import flt, today

from ury.ury.api.test_ury_batch_service import BatchTestCase
from ury.ury.api.ury_production_blocks import (
	check_block_release,
	compute_release_at,
	previous_block_plan,
	refresh_block_plan,
)
from ury.ury.api.ury_sales_plan_production_plan import create_or_get_department_production_plans
from ury.ury.tests import batch_fixtures as fx

PLAN = "Production Plan"
PLAN_ITEM = "Production Plan Item"
SALES_PLAN = "URY Sales Plan"
DEPARTMENT = "URY Production Department"
NON_HEAD = "zz-block-nonhead@example.com"


class TestReleaseRules(unittest.TestCase):
	def test_release_at_is_due_time_less_lead(self):
		release = compute_release_at(datetime.date(2026, 12, 10), datetime.time(17, 0), 120)
		self.assertEqual(release, datetime.datetime(2026, 12, 10, 15, 0))

	def test_zero_lead_releases_at_due_time(self):
		release = compute_release_at("2026-12-10", datetime.time(0, 1), 0)
		self.assertEqual(release, datetime.datetime(2026, 12, 10, 0, 1))

	def test_previous_block_skips_blocks_without_plan(self):
		blocks = [{"name": "B1", "sequence": 1}, {"name": "B2", "sequence": 2}, {"name": "B3", "sequence": 3}]
		plans = {"B1": {"name": "P1", "docstatus": 1}}
		self.assertEqual(previous_block_plan(blocks, 3, plans)["name"], "P1")

	def test_previous_block_is_nearest_lower_sequence(self):
		blocks = [{"name": "B1", "sequence": 1}, {"name": "B2", "sequence": 2}, {"name": "B3", "sequence": 3}]
		plans = {"B1": {"name": "P1"}, "B2": {"name": "P2"}, "B3": {"name": "P3"}}
		self.assertEqual(previous_block_plan(blocks, 3, plans)["name"], "P2")

	def test_no_earlier_plan_returns_none(self):
		blocks = [{"name": "B1", "sequence": 1}, {"name": "B2", "sequence": 2}]
		self.assertIsNone(previous_block_plan(blocks, 1, {"B2": {"name": "P2"}}))
		self.assertIsNone(previous_block_plan(blocks, 2, {"B2": {"name": "P2"}}))


class TestBlockRelease(BatchTestCase):
	def setUp(self):
		super().setUp()
		self.wh = fx.warehouse("ZZ Release Kitchen")
		self.dept = fx.make_department("REL", self.wh)
		self.unit = fx.make_unit("REL", self.dept, self.wh)
		self.raw = fx.make_item("RELRAW").name
		fx.receive(self.raw, 500, self.wh)
		frappe.db.set_value(DEPARTMENT, self.dept, "department_manager", "Administrator")

		self.block1 = self.make_block("Early", 1, "00:01:00", 40)
		self.block2 = self.make_block("Late", 2, "23:59:00", 60)
		self.item = fx.make_item("RELA").name
		self.bom = fx.make_bom(self.item, [(self.raw, 1)]).name
		fx.make_config(
			self.item,
			"PRE_PRODUCED",
			self.bom,
			self.dept,
			self.unit,
			batch_size=0,
			production_cut=0,
			production_blocks=[{"production_block": self.block1}, {"production_block": self.block2}],
		)
		self.sales_plan = self.make_sales_plan()
		result = create_or_get_department_production_plans(self.sales_plan, submit=False)
		self.plans = {
			row["production_block"]: row["production_plan"]
			for row in result["production_plans"]
			if row.get("production_block")
		}
		self.assertEqual(set(self.plans), {self.block1, self.block2})

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def make_block(self, label, sequence, due_time, share):
		return frappe.get_doc(
			{
				"doctype": "URY Production Block",
				"department": self.dept,
				"block_name": label,
				"due_time": due_time,
				"sequence": sequence,
				"demand_share_percent": share,
				"release_lead_minutes": 0,
				"enabled": 1,
			}
		).insert(ignore_permissions=True).name

	def make_sales_plan(self):
		snapshot = {
			"branch": fx.BRANCH,
			"company": fx.company(),
			"plan_date": str(today()),
			"items": [
				{
					"item_code": self.item,
					"qty": 100,
					"stock_uom": "Nos",
					"department": self.dept,
					"production_unit": self.unit,
					"production_policy": "PRE_PRODUCED",
					"bom": self.bom,
				}
			],
		}
		plan = frappe.get_doc(
			{
				"doctype": SALES_PLAN,
				"branch": fx.BRANCH,
				"company": fx.company(),
				"plan_date": snapshot["plan_date"],
				"items": [],
			}
		)
		plan.flags.ignore_validate = True
		plan.flags.ignore_mandatory = True
		plan.db_insert()
		frappe.db.set_value(
			SALES_PLAN,
			plan.name,
			{
				"approval_snapshot": json.dumps(snapshot, sort_keys=True),
				"approval_snapshot_hash": "zz-release-hash",
				"enforcement_mode": "Hard",
			},
		)
		return frappe.get_doc(SALES_PLAN, plan.name)

	def submit(self, name):
		doc = frappe.get_doc(PLAN, name)
		doc.flags.ury_defer_material_requests = True
		doc.submit()

	def test_block2_refused_before_block1_submitted(self):
		with self.assertRaises(frappe.ValidationError) as ctx:
			self.submit(self.plans[self.block2])
		self.assertIn("previous block plan", str(ctx.exception))
		self.assertEqual(frappe.db.get_value(PLAN, self.plans[self.block2], "docstatus"), 0)

	def test_block2_refused_before_release_time_without_override(self):
		self.submit(self.plans[self.block1])
		refresh_block_plan(self.plans[self.block2])
		with self.assertRaises(frappe.ValidationError) as ctx:
			self.submit(self.plans[self.block2])
		self.assertIn("override reason", str(ctx.exception))
		self.assertEqual(frappe.db.get_value(PLAN, self.plans[self.block2], "docstatus"), 0)

	def test_override_reason_allows_early_release(self):
		self.submit(self.plans[self.block1])
		refresh_block_plan(self.plans[self.block2])
		doc = frappe.get_doc(PLAN, self.plans[self.block2])
		doc.custom_ury_release_override_reason = "Dinner prep starts early"
		doc.flags.ury_defer_material_requests = True
		doc.submit()

		self.assertEqual(frappe.db.get_value(PLAN, self.plans[self.block2], "docstatus"), 1)
		comments = frappe.get_all(
			"Comment",
			filters={
				"reference_doctype": PLAN,
				"reference_name": self.plans[self.block2],
				"comment_type": "Comment",
				"content": ["like", "%Released early: Dinner prep starts early%"],
			},
			pluck="name",
		)
		self.assertEqual(len(comments), 1)

	def test_non_head_refused(self):
		if not frappe.db.exists("User", NON_HEAD):
			frappe.get_doc(
				{"doctype": "User", "email": NON_HEAD, "first_name": "Zz", "send_welcome_email": 0, "enabled": 1}
			).insert(ignore_permissions=True)
		frappe.set_user(NON_HEAD)
		with self.assertRaises(frappe.PermissionError):
			check_block_release(frappe.get_doc(PLAN, self.plans[self.block1]))
		with self.assertRaises(frappe.PermissionError):
			refresh_block_plan(self.plans[self.block1])

	def test_refresh_refused_while_previous_block_is_draft(self):
		# Block 1 is still Draft: its shortfall is unknown, so block 2 cannot be refreshed yet.
		with self.assertRaises(frappe.ValidationError) as ctx:
			refresh_block_plan(self.plans[self.block2])
		self.assertIn("before refreshing", str(ctx.exception))

	def test_unrefreshed_later_block_refused(self):
		self.submit(self.plans[self.block1])
		doc = frappe.get_doc(PLAN, self.plans[self.block2])
		doc.custom_ury_release_override_reason = "Early"
		doc.flags.ury_defer_material_requests = True
		with self.assertRaises(frappe.ValidationError) as ctx:
			doc.submit()
		self.assertIn("refresh its quantities", str(ctx.exception))

	def test_refresh_carries_shortfall(self):
		self.submit(self.plans[self.block1])
		row = frappe.get_all(
			PLAN_ITEM,
			filters={"parent": self.plans[self.block1], "parenttype": PLAN, "item_code": self.item},
			fields=["name", "planned_qty"],
		)[0]
		frappe.db.set_value(PLAN_ITEM, row.name, "produced_qty", flt(row.planned_qty) - 10)

		result = refresh_block_plan(self.plans[self.block2])

		plan = frappe.get_doc(PLAN, self.plans[self.block2])
		item_row = next(r for r in plan.po_items if r.item_code == self.item)
		self.assertAlmostEqual(flt(item_row.custom_ury_carried_shortfall), 10, places=6)
		self.assertAlmostEqual(flt(item_row.custom_ury_block_demand), 60, places=6)
		self.assertAlmostEqual(flt(item_row.planned_qty), 70, places=6)
		self.assertTrue(plan.custom_ury_block_refreshed_at)
		self.assertEqual(result["production_plan"], self.plans[self.block2])


class TestSalesRunningAhead(unittest.TestCase):
	"""Only items an earlier block planned can run ahead; Hard plans never do."""

	def run_ahead(self, mode, earlier, sold, items=("A", "B")):
		from unittest import mock

		from ury.ury.api import ury_production_blocks as blocks

		plan = frappe._dict({"custom_ury_department_warehouse": "WH"})
		sales_plan = frappe._dict({"enforcement_mode": mode, "branch": "B1", "company": "C", "plan_date": "2026-12-10"})
		snapshot = {"items": [{"item_code": code} for code in items]}
		with mock.patch.object(blocks, "_earlier_demand", return_value=earlier), mock.patch.object(
			blocks, "_pos_sold_by_item", return_value=sold
		):
			return blocks._sales_running_ahead(plan, sales_plan, snapshot, [object()])

	def test_soft_counts_only_items_planned_earlier(self):
		self.assertEqual(self.run_ahead("Soft", {"A": 40}, {"A": 55, "B": 30}), {("A", "WH"): 15})

	def test_no_earlier_plan_means_nothing_ahead(self):
		self.assertEqual(self.run_ahead("Soft", {}, {"A": 55}), {})

	def test_hard_never_runs_ahead(self):
		self.assertEqual(self.run_ahead("Hard", {"A": 40}, {"A": 55}), {})

