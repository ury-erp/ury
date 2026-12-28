"""Carry timing of a block refresh, and the stale-plan refusal on Desk submit.

Block 1 is due 11:00 with a 120 minute lead, so it releases at 09:00. Block 2 is
due 23:59. Time is patched through ``now_datetime`` so the carry rule can be
checked before and after block 1's due time. Runs on real records inside the
rolled-back BatchTestCase transaction.
"""

import datetime
import json
from unittest import mock

import frappe
from frappe.utils import flt, getdate, today

from ury.ury.api.test_ury_batch_service import BatchTestCase
from ury.ury.api.ury_production_blocks import refresh_block_plan
from ury.ury.api.ury_sales_plan_production_plan import create_or_get_department_production_plans
from ury.ury.tests import batch_fixtures as fx

PLAN = "Production Plan"
PLAN_ITEM = "Production Plan Item"
SALES_PLAN = "URY Sales Plan"
DEPARTMENT = "URY Production Department"
NOW_PATH = "ury.ury.api.ury_production_blocks.now_datetime"


def at(hour, minute=0):
	"""A patch that makes the release logic see ``hour:minute`` on the plan date."""
	moment = datetime.datetime.combine(getdate(today()), datetime.time(hour, minute))
	return mock.patch(NOW_PATH, return_value=moment)


class BlockCarryCase(BatchTestCase):
	# (label, sequence, due_time, share, release lead minutes)
	BLOCK_SPECS = [("Early", 1, "11:00:00", 40, 120), ("Late", 2, "23:59:00", 60, 0)]

	def setUp(self):
		super().setUp()
		self.wh = fx.warehouse("ZZ Carry Kitchen")
		self.dept = fx.make_department("CRY", self.wh)
		self.unit = fx.make_unit("CRY", self.dept, self.wh)
		self.raw = fx.make_item("CRYRAW").name
		fx.receive(self.raw, 500, self.wh)
		frappe.db.set_value(DEPARTMENT, self.dept, "department_manager", "Administrator")

		self.blocks = [
			self.make_block(label, sequence, due, share, lead)
			for label, sequence, due, share, lead in self.BLOCK_SPECS
		]
		self.block1, self.block2 = self.blocks[:2]
		self.item = fx.make_item("CRYA").name
		self.bom = fx.make_bom(self.item, [(self.raw, 1)]).name
		fx.make_config(
			self.item,
			"PRE_PRODUCED",
			self.bom,
			self.dept,
			self.unit,
			batch_size=0,
			production_cut=0,
			production_blocks=[{"production_block": block} for block in self.blocks],
		)
		self.sales_plan = self.make_sales_plan()
		result = create_or_get_department_production_plans(self.sales_plan, submit=False)
		self.plans = {
			row["production_block"]: row["production_plan"]
			for row in result["production_plans"]
			if row.get("production_block")
		}
		self.assertEqual(set(self.plans), set(self.blocks))

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def make_block(self, label, sequence, due_time, share, lead):
		return frappe.get_doc(
			{
				"doctype": "URY Production Block",
				"department": self.dept,
				"block_name": label,
				"due_time": due_time,
				"sequence": sequence,
				"demand_share_percent": share,
				"release_lead_minutes": lead,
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
				"approval_snapshot_hash": "zz-carry-hash",
				"enforcement_mode": "Hard",
			},
		)
		return frappe.get_doc(SALES_PLAN, plan.name)

	def submit_block1_short_by(self, shortfall):
		"""Submit block 1 at 09:30 (released, not yet due), then record a shortfall."""
		with at(9, 30):
			doc = frappe.get_doc(PLAN, self.plans[self.block1])
			doc.flags.ury_defer_material_requests = True
			doc.submit()
		row = frappe.get_all(
			PLAN_ITEM,
			filters={"parent": self.plans[self.block1], "parenttype": PLAN, "item_code": self.item},
			fields=["name", "planned_qty"],
		)[0]
		frappe.db.set_value(PLAN_ITEM, row.name, "produced_qty", flt(row.planned_qty) - shortfall)

	def block2_item_row(self):
		plan = frappe.get_doc(PLAN, self.plans[self.block2])
		return next(r for r in plan.po_items if r.item_code == self.item)


class TestBlockCarryTiming(BlockCarryCase):
	def test_refresh_before_previous_due_carries_zero(self):
		self.submit_block1_short_by(10)

		with at(9, 45):
			refresh_block_plan(self.plans[self.block2])

		row = self.block2_item_row()
		self.assertAlmostEqual(flt(row.custom_ury_carried_shortfall), 0, places=6)
		self.assertAlmostEqual(flt(row.planned_qty), 60, places=6)

	def test_refresh_after_previous_due_carries_planned_minus_produced(self):
		self.submit_block1_short_by(10)

		with at(11, 30):
			refresh_block_plan(self.plans[self.block2])

		row = self.block2_item_row()
		self.assertAlmostEqual(flt(row.custom_ury_carried_shortfall), 10, places=6)
		self.assertAlmostEqual(flt(row.planned_qty), 70, places=6)

	def test_refresh_at_due_time_carries(self):
		self.submit_block1_short_by(10)

		with at(11, 0):
			refresh_block_plan(self.plans[self.block2])

		row = self.block2_item_row()
		self.assertAlmostEqual(flt(row.custom_ury_carried_shortfall), 10, places=6)

	def test_refresh_made_before_due_is_refused_at_release(self):
		# A refresh before block 1 is due carried nothing, so block 2 needs another refresh.
		self.submit_block1_short_by(10)
		with at(9, 45):
			refresh_block_plan(self.plans[self.block2])

		doc = frappe.get_doc(PLAN, self.plans[self.block2])
		doc.custom_ury_release_override_reason = "Early"
		doc.flags.ury_defer_material_requests = True
		with at(11, 30), self.assertRaises(frappe.ValidationError) as ctx:
			doc.submit()
		self.assertIn("refresh its quantities", str(ctx.exception))
		self.assertEqual(frappe.db.get_value(PLAN, self.plans[self.block2], "docstatus"), 0)

	def test_early_override_before_due_submits_with_zero_carry(self):
		# Refresh and early release both before block 1 is due: no carry opened, so the refresh is current.
		self.submit_block1_short_by(10)
		with at(9, 30):
			refresh_block_plan(self.plans[self.block2])
		with at(9, 40):
			doc = frappe.get_doc(PLAN, self.plans[self.block2])
			doc.custom_ury_release_override_reason = "Dinner prep starts early"
			doc.flags.ury_defer_material_requests = True
			doc.submit()

		self.assertEqual(frappe.db.get_value(PLAN, self.plans[self.block2], "docstatus"), 1)
		row = next(r for r in frappe.get_doc(PLAN, self.plans[self.block2]).po_items if r.item_code == self.item)
		self.assertAlmostEqual(flt(row.custom_ury_carried_shortfall), 0, places=6)

	def test_refresh_before_due_then_submit_after_due_is_refused(self):
		self.submit_block1_short_by(10)
		with at(9, 30):
			refresh_block_plan(self.plans[self.block2])
		doc = frappe.get_doc(PLAN, self.plans[self.block2])
		doc.custom_ury_release_override_reason = "Early"
		doc.flags.ury_defer_material_requests = True
		with at(11, 30), self.assertRaises(frappe.ValidationError) as ctx:
			doc.submit()
		self.assertIn("refresh its quantities", str(ctx.exception))
		self.assertEqual(frappe.db.get_value(PLAN, self.plans[self.block2], "docstatus"), 0)

	def test_refresh_after_due_then_submit_is_allowed_with_carry(self):
		self.submit_block1_short_by(10)
		with at(11, 30):
			refresh_block_plan(self.plans[self.block2])
			row = self.block2_item_row()
			self.assertAlmostEqual(flt(row.custom_ury_carried_shortfall), 10, places=6)
			doc = frappe.get_doc(PLAN, self.plans[self.block2])
			doc.custom_ury_release_override_reason = "Early"
			doc.flags.ury_defer_material_requests = True
			doc.submit()

		self.assertEqual(frappe.db.get_value(PLAN, self.plans[self.block2], "docstatus"), 1)

	def test_refresh_after_due_passes_release_gate(self):
		self.submit_block1_short_by(10)
		with at(11, 30):
			refresh_block_plan(self.plans[self.block2])
			doc = frappe.get_doc(PLAN, self.plans[self.block2])
			doc.custom_ury_release_override_reason = "Early"
			doc.flags.ury_defer_material_requests = True
			doc.submit()

		self.assertEqual(frappe.db.get_value(PLAN, self.plans[self.block2], "docstatus"), 1)

	def test_stale_block_plan_refused_on_desk_submit(self):
		# Re-locking the Sales Plan changes its live hash; the Draft block 1 plan is now stale.
		frappe.db.set_value(SALES_PLAN, self.sales_plan.name, "approval_snapshot_hash", "zz-relocked")

		doc = frappe.get_doc(PLAN, self.plans[self.block1])
		doc.flags.ury_defer_material_requests = True
		with at(11, 30), self.assertRaises(frappe.ValidationError) as ctx:
			doc.submit()
		self.assertIn("out of date", str(ctx.exception))
		self.assertEqual(frappe.db.get_value(PLAN, self.plans[self.block1], "docstatus"), 0)

	def test_live_block_plan_submits_on_desk(self):
		with at(11, 30):
			doc = frappe.get_doc(PLAN, self.plans[self.block1])
			doc.flags.ury_defer_material_requests = True
			doc.submit()

		self.assertEqual(frappe.db.get_value(PLAN, self.plans[self.block1], "docstatus"), 1)


class TestLostCarryThreeBlocks(BlockCarryCase):
	"""B1 (20) is due 11:00, B2 (30) is due 14:00 and releases at 10:00, B3 (50) is due 23:59."""

	BLOCK_SPECS = [
		("One", 1, "11:00:00", 20, 120),
		("Two", 2, "14:00:00", 30, 240),
		("Three", 3, "23:59:00", 50, 0),
	]

	def row_of(self, block):
		return next(r for r in frappe.get_doc(PLAN, self.plans[block]).po_items if r.item_code == self.item)

	def set_produced(self, block, qty):
		frappe.db.set_value(PLAN_ITEM, self.row_of(block).name, "produced_qty", qty)

	def test_shortfall_skipped_by_early_block_reaches_next_open_block(self):
		self.block3 = self.blocks[2]
		with at(9, 30):
			doc = frappe.get_doc(PLAN, self.plans[self.block1])
			doc.flags.ury_defer_material_requests = True
			doc.submit()
		self.assertAlmostEqual(flt(self.row_of(self.block1).planned_qty), 20, places=6)
		self.set_produced(self.block1, 12)
		# B2 is released early, before B1 is due: carry 0.
		with at(10, 0):
			refresh_block_plan(self.plans[self.block2])
			doc = frappe.get_doc(PLAN, self.plans[self.block2])
			doc.custom_ury_release_override_reason = "Early"
			doc.flags.ury_defer_material_requests = True
			doc.submit()
		self.assertAlmostEqual(flt(self.row_of(self.block2).custom_ury_carried_shortfall), 0, places=6)
		self.set_produced(self.block2, flt(self.row_of(self.block2).planned_qty) - 5)

		with at(15, 0):
			refresh_block_plan(self.plans[self.block3])

		# B1's 8 plus B2's own gap of 5.
		self.assertAlmostEqual(flt(self.row_of(self.block3).custom_ury_carried_shortfall), 13, places=6)

	def test_sales_ahead_on_early_block_does_not_use_up_the_older_shortfall(self):
		# B2 is released early with 5 extra for sales running ahead; the field also
		# records that 5, but B1's shortfall of 8 had not opened, so B3 gets all 8.
		block3 = self.blocks[2]
		with at(9, 30):
			doc = frappe.get_doc(PLAN, self.plans[self.block1])
			doc.flags.ury_defer_material_requests = True
			doc.submit()
		self.set_produced(self.block1, 12)
		with at(10, 0):
			with mock.patch(
				"ury.ury.api.ury_production_blocks._sales_running_ahead",
				return_value={(self.item, self.wh): 5},
			):
				refresh_block_plan(self.plans[self.block2])
			doc = frappe.get_doc(PLAN, self.plans[self.block2])
			doc.custom_ury_release_override_reason = "Early"
			doc.flags.ury_defer_material_requests = True
			doc.submit()
		self.assertAlmostEqual(flt(self.row_of(self.block2).custom_ury_carried_shortfall), 5, places=6)
		self.set_produced(self.block2, flt(self.row_of(self.block2).planned_qty))

		with at(15, 0):
			refresh_block_plan(self.plans[block3])

		self.assertAlmostEqual(flt(self.row_of(block3).custom_ury_carried_shortfall), 8, places=6)
