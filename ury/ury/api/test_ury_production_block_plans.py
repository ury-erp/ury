"""Block departments: one Production Plan per URY Production Block at Sales Plan lock.

Real records, rolled back. Plan date is tomorrow, so with no sales history the
block split falls back to demand_share_percent (40 / 60).
"""

import json

import frappe
from frappe.utils import add_days, flt, today

from ury.ury.api.test_ury_batch_service import BatchTestCase
from ury.ury.api.ury_production_blocks import compile_plan_bucket
from ury.ury.api.ury_sales_plan_production_plan import (
	PP_BLOCK_FIELD,
	PP_BLOCK_REFRESHED_FIELD,
	PP_DEPARTMENT_FIELD,
	PP_SALES_PLAN_FIELD,
	create_or_get_department_production_plans,
)
from ury.ury.tests import batch_fixtures as fx

PLAN = "Production Plan"


class BlockPlanCase(BatchTestCase):
	def setUp(self):
		super().setUp()
		self.wh = fx.warehouse("ZZ Block Kitchen")
		self.dept = fx.make_department("BLK", self.wh)
		self.unit = fx.make_unit("BLK", self.dept, self.wh)
		self.raw = fx.make_item("BLKRAW").name
		fx.receive(self.raw, 500, self.wh)
		self.block1 = self.make_block("Lunch", 1, "11:00:00", 40)
		self.block2 = self.make_block("Dinner", 2, "17:00:00", 60)
		self.item_a, self.bom_a = self.make_pre("BLKA", [self.block1, self.block2])
		self.item_b, self.bom_b = self.make_pre("BLKB", [])

	def make_block(self, label, sequence, due_time, share):
		return frappe.get_doc(
			{
				"doctype": "URY Production Block",
				"department": self.dept,
				"block_name": label,
				"due_time": due_time,
				"sequence": sequence,
				"demand_share_percent": share,
				"enabled": 1,
			}
		).insert(ignore_permissions=True).name

	def make_pre(self, code, blocks):
		item = fx.make_item(code).name
		bom = fx.make_bom(item, [(self.raw, 1)]).name
		fx.make_config(
			item,
			"PRE_PRODUCED",
			bom,
			self.dept,
			self.unit,
			batch_size=0,
			production_cut=0,
			production_blocks=[{"production_block": block} for block in blocks],
		)
		return item, bom

	def row(self, item_bom, qty, dept=None, unit=None):
		item, bom = item_bom
		return {
			"item_code": item,
			"qty": qty,
			"stock_uom": "Nos",
			"department": dept or self.dept,
			"production_unit": unit or self.unit,
			"production_policy": "PRE_PRODUCED",
			"bom": bom,
		}

	def make_sales_plan(self, items):
		snap = {
			"branch": fx.BRANCH,
			"company": fx.company(),
			"plan_date": str(add_days(today(), 1)),
			"items": items,
		}
		plan = frappe.get_doc(
			{"doctype": "URY Sales Plan", "branch": fx.BRANCH, "company": fx.company(),
			 "plan_date": snap["plan_date"], "items": []}
		)
		plan.flags.ignore_validate = True
		plan.flags.ignore_mandatory = True
		plan.db_insert()
		frappe.db.set_value(
			"URY Sales Plan",
			plan.name,
			{"approval_snapshot": json.dumps(snap, sort_keys=True), "approval_snapshot_hash": "zz-block-hash"},
		)
		return frappe.get_doc("URY Sales Plan", plan.name)

	def lock(self, items, submit=False):
		sales_plan = self.make_sales_plan(items)
		return sales_plan, create_or_get_department_production_plans(sales_plan, submit=submit)

	def block_rows(self, result, dept=None):
		return [r for r in result["production_plans"] if r["department"] == (dept or self.dept)]

	def planned(self, plan):
		return {row.item_code: round(flt(row.planned_qty), 6) for row in plan.po_items}

	def plan_count(self, sales_plan):
		return len(frappe.get_all(PLAN, filters={PP_SALES_PLAN_FIELD: sales_plan.name, "docstatus": ["<", 2]}))


class TestBlockPlansAtLock(BlockPlanCase):
	def standard_items(self):
		return [self.row((self.item_a, self.bom_a), 100), self.row((self.item_b, self.bom_b), 50)]

	def test_lock_creates_one_draft_per_block(self):
		_, result = self.lock(self.standard_items())
		rows = self.block_rows(result)
		self.assertEqual(len(rows), 2)

		plans = {r["production_block"]: frappe.get_doc(PLAN, r["production_plan"]) for r in rows}
		for block, plan in plans.items():
			self.assertEqual(plan.docstatus, 0)
			self.assertEqual(plan.get(PP_BLOCK_FIELD), block)

		self.assertEqual(
			self.planned(plans[self.block1]), {self.item_a[0]: 40, self.item_b[0]: 50}
		)
		self.assertEqual(self.planned(plans[self.block2]), {self.item_a[0]: 60})
		self.assertTrue(plans[self.block1].get(PP_BLOCK_REFRESHED_FIELD))
		self.assertFalse(plans[self.block2].get(PP_BLOCK_REFRESHED_FIELD))

	def test_lock_is_idempotent(self):
		sales_plan, _ = self.lock(self.standard_items())
		count = self.plan_count(sales_plan)

		second = create_or_get_department_production_plans(sales_plan, submit=False)

		rows = self.block_rows(second)
		self.assertEqual(len(rows), 2)
		self.assertFalse(any(r["created"] for r in rows))
		self.assertEqual(self.plan_count(sales_plan), count)

	def test_submit_flag_never_submits_block_plans(self):
		_, result = self.lock(self.standard_items(), submit=True)
		rows = self.block_rows(result)
		self.assertEqual(len(rows), 2)
		for row in rows:
			self.assertEqual(row["docstatus"], 0)
			self.assertEqual(frappe.db.get_value(PLAN, row["production_plan"], "docstatus"), 0)

	def test_department_without_blocks_unchanged(self):
		wh = fx.warehouse("ZZ Block Plain")
		dept = fx.make_department("PLN", wh)
		unit = fx.make_unit("PLN", dept, wh)
		item = fx.make_item("BLKPLAIN").name
		bom = fx.make_bom(item, [(self.raw, 1)]).name
		fx.make_config(item, "PRE_PRODUCED", bom, dept, unit, batch_size=0, production_cut=0)

		_, result = self.lock([self.row((item, bom), 30, dept, unit)])

		rows = self.block_rows(result, dept)
		self.assertEqual(len(rows), 1)
		self.assertTrue(rows[0]["created"])
		self.assertEqual(rows[0]["docstatus"], 0)
		self.assertFalse(frappe.db.get_value(PLAN, rows[0]["production_plan"], PP_BLOCK_FIELD))
		self.assertEqual(
			frappe.db.get_value(PLAN, rows[0]["production_plan"], PP_DEPARTMENT_FIELD), dept
		)

	def test_compile_plan_bucket_only_has_block_items(self):
		sales_plan, result = self.lock(self.standard_items())
		plan2 = next(r for r in result["production_plans"] if r.get("production_block") == self.block2)

		bucket, _blockers = compile_plan_bucket(sales_plan, self.dept, plan2["production_plan"])

		targets = bucket["targets"]
		self.assertEqual([t["item_code"] for t in targets], [self.item_a[0]])
		self.assertAlmostEqual(flt(targets[0]["required_qty"]), 60, places=6)
