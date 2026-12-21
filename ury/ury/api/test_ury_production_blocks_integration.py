"""End-to-end: Sales Plan lock -> block drafts -> release gate -> refresh -> Work Order.

Real records, rolled back by BatchTestCase after each test. The plan date is
today, so block 1 (due 00:01, lead 0) is open and block 2 (due 23:59, lead 0)
needs an override reason. Block plans are never submitted by the lock itself.
"""

import json
from unittest import mock

import frappe
from erpnext.manufacturing.doctype.work_order.work_order import OverProductionError
from frappe.utils import flt, today

from ury.ury.api.test_ury_batch_service import BatchTestCase
from ury.ury.api.ury_batch_calc import size_production
from ury.ury.api.ury_production_blocks import refresh_block_plan
from ury.ury.api.ury_sales_plan_production_plan import create_or_get_department_production_plans
from ury.ury.tests import batch_fixtures as fx

PLAN = "Production Plan"
PLAN_ITEM = "Production Plan Item"
MR_ITEM = "Material Request Item"
SALES_PLAN = "URY Sales Plan"
MANUAL_OVERRIDE = "Dinner prep starts early"
ITEM_FIELDS = [
	"name",
	"item_code",
	"planned_qty",
	"produced_qty",
	"custom_ury_block_demand",
	"custom_ury_carried_shortfall",
	"custom_ury_usable_stock",
]


class IntegrationCase(BatchTestCase):
	RAW_STOCK = 500
	BATCH_SIZE = 0
	ENFORCEMENT = "Hard"

	def setUp(self):
		super().setUp()
		self.wh = fx.warehouse("ZZ Integ Kitchen")
		self.dept = fx.make_department("INT", self.wh)
		self.unit = fx.make_unit("INT", self.dept, self.wh)
		self.raw = fx.make_item("INTRAW").name
		if self.RAW_STOCK:
			fx.receive(self.raw, self.RAW_STOCK, self.wh)
		self.block1 = self.make_block("Early", 1, "00:01:00", 40)
		self.block2 = self.make_block("Late", 2, "23:59:00", 60)
		self.item_a, self.bom_a = self.make_pre("INTA", [self.block1, self.block2], self.BATCH_SIZE)
		self.item_b, self.bom_b = self.make_pre("INTB", [], 0)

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

	def make_pre(self, code, blocks, batch_size):
		item = fx.make_item(code).name
		bom = fx.make_bom(item, [(self.raw, 1)]).name
		fx.make_config(
			item,
			"PRE_PRODUCED",
			bom,
			self.dept,
			self.unit,
			batch_size=batch_size,
			production_cut=0,
			production_blocks=[{"production_block": block} for block in blocks],
		)
		return item, bom

	def row(self, item_bom, qty, policy="PRE_PRODUCED"):
		item, bom = item_bom
		return {
			"item_code": item,
			"qty": qty,
			"stock_uom": "Nos",
			"department": self.dept,
			"production_unit": self.unit,
			"production_policy": policy,
			"bom": bom,
		}

	def make_sales_plan(self, items):
		snapshot = {
			"branch": fx.BRANCH,
			"company": fx.company(),
			"plan_date": str(today()),
			"items": items,
		}
		plan = frappe.get_doc(
			{"doctype": SALES_PLAN, "branch": fx.BRANCH, "company": fx.company(),
			 "plan_date": snapshot["plan_date"], "items": []}
		)
		plan.flags.ignore_validate = True
		plan.flags.ignore_mandatory = True
		plan.db_insert()
		frappe.db.set_value(
			SALES_PLAN,
			plan.name,
			{
				"approval_snapshot": json.dumps(snapshot, sort_keys=True),
				"approval_snapshot_hash": "zz-integ-hash",
				"enforcement_mode": self.ENFORCEMENT,
			},
		)
		return frappe.get_doc(SALES_PLAN, plan.name)

	def lock(self, items, submit=False):
		sales_plan = self.make_sales_plan(items)
		return sales_plan, create_or_get_department_production_plans(sales_plan, submit=submit)

	def default_items(self):
		return [self.row((self.item_a, self.bom_a), 100), self.row((self.item_b, self.bom_b), 50)]

	def plans_by_block(self, result):
		return {r["production_block"]: r["production_plan"] for r in result["production_plans"] if r.get("production_block")}

	def plan_count(self, sales_plan):
		return len(frappe.get_all(PLAN, filters={"custom_ury_sales_plan": sales_plan.name, "docstatus": ["<", 2]}))

	def po_rows(self, plan_name):
		return frappe.get_all(PLAN_ITEM, filters={"parent": plan_name, "parenttype": PLAN}, fields=ITEM_FIELDS)

	def po_row(self, plan_name, item_code):
		return next(r for r in self.po_rows(plan_name) if r.item_code == item_code)

	def item_codes(self, plan_name):
		return {r.item_code for r in self.po_rows(plan_name)}

	def submit(self, plan_name, reason=None):
		doc = frappe.get_doc(PLAN, plan_name)
		if reason:
			doc.custom_ury_release_override_reason = reason
		doc.flags.ury_defer_material_requests = True
		doc.submit()

	def set_produced(self, plan_name, item_code, qty):
		frappe.db.set_value(PLAN_ITEM, self.po_row(plan_name, item_code).name, "produced_qty", qty)

	def material_request_rows(self, plan_names, material_type, item_code=None):
		"""Material Request Item rows of the given plans whose request has the given type."""
		filters = {"production_plan": ["in", plan_names], "parenttype": "Material Request"}
		if item_code:
			filters["item_code"] = item_code
		rows = frappe.get_all(MR_ITEM, filters=filters, fields=["parent", "qty", "production_plan"])
		types = frappe.get_all(
			"Material Request",
			filters={"name": ["in", list({r.parent for r in rows}) or [""]], "material_request_type": material_type},
			pluck="name",
		)
		return [r for r in rows if r.parent in types]

	def make_work_order(self, plan_name, plan_row):
		wo = frappe.get_doc(
			{
				"doctype": "Work Order",
				"production_item": self.item_a,
				"bom_no": self.bom_a,
				"qty": flt(plan_row.planned_qty),
				"company": fx.company(),
				"production_plan": plan_name,
				"production_plan_item": plan_row.name,
				"skip_transfer": 1,
				"source_warehouse": self.wh,
				"wip_warehouse": self.wh,
				"fg_warehouse": self.wh,
			}
		)
		wo.insert(ignore_permissions=True)
		wo.submit()
		return wo


class TestPurchaseAtLock(IntegrationCase):
	"""Scenario 1: raw without stock; the whole day is bought at lock."""

	RAW_STOCK = 0

	def setUp(self):
		super().setUp()
		self.store = fx.warehouse("ZZ Integ Store")
		frappe.db.set_single_value("URY Production Settings", "store_warehouse", self.store)

	def test_lock_drafts_and_daily_purchase(self):
		_, result = self.lock([self.row((self.item_a, self.bom_a), 100)])
		plans = self.plans_by_block(result)
		self.assertEqual(set(plans), {self.block1, self.block2})
		for name in plans.values():
			self.assertEqual(frappe.db.get_value(PLAN, name, "docstatus"), 0)

		names = list(plans.values())
		purchase = self.material_request_rows(names, "Purchase", self.raw)
		self.assertEqual(flt(sum(r.qty for r in purchase)), 100)
		self.assertEqual(flt(sum(r.qty for r in purchase if r.production_plan == plans[self.block1])), 100)

		# Drafts never raise Transfer requests; only submitted rows do.
		self.assertEqual(self.material_request_rows(names, "Material Transfer"), [])


class TestBlockOrderingAndIdempotency(IntegrationCase):
	"""Scenarios 2, 3 and 4."""

	def test_no_block_item_only_in_first_block(self):
		_, result = self.lock(self.default_items())
		plans = self.plans_by_block(result)
		self.assertIn(self.item_b, self.item_codes(plans[self.block1]))
		self.assertNotIn(self.item_b, self.item_codes(plans[self.block2]))

	def test_regenerate_creates_no_duplicates(self):
		sales_plan, first = self.lock(self.default_items())
		count = self.plan_count(sales_plan)
		names = self.plans_by_block(first)

		again = create_or_get_department_production_plans(sales_plan, submit=False)

		block_rows = [r for r in again["production_plans"] if r.get("production_block")]
		self.assertEqual(len(block_rows), 2)
		self.assertFalse(any(r["created"] for r in block_rows))
		self.assertEqual({r["production_block"]: r["production_plan"] for r in block_rows}, names)
		self.assertEqual(self.plan_count(sales_plan), count)

	def test_order_and_time_gate(self):
		_, result = self.lock(self.default_items())
		plans = self.plans_by_block(result)

		with self.assertRaises(frappe.ValidationError) as ctx:
			self.submit(plans[self.block2])
		self.assertIn("previous block plan", str(ctx.exception))

		self.submit(plans[self.block1])
		refresh_block_plan(plans[self.block2])

		with self.assertRaises(frappe.ValidationError) as ctx:
			self.submit(plans[self.block2])
		self.assertIn("override reason", str(ctx.exception))
		self.assertEqual(frappe.db.get_value(PLAN, plans[self.block2], "docstatus"), 0)

		self.submit(plans[self.block2], MANUAL_OVERRIDE)
		self.assertEqual(frappe.db.get_value(PLAN, plans[self.block2], "docstatus"), 1)


class TestUnderproductionCarry(IntegrationCase):
	"""Scenario 5: a shortfall in block 1 is added to block 2's demand."""

	BATCH_SIZE = 10

	def test_underproduction_carries_into_next_block(self):
		_, result = self.lock([self.row((self.item_a, self.bom_a), 100)])
		plans = self.plans_by_block(result)
		self.submit(plans[self.block1])
		planned = flt(self.po_row(plans[self.block1], self.item_a).planned_qty)
		self.set_produced(plans[self.block1], self.item_a, planned - 7)

		refresh_block_plan(plans[self.block2])

		row = self.po_row(plans[self.block2], self.item_a)
		demand = flt(row.custom_ury_block_demand)
		self.assertAlmostEqual(flt(row.custom_ury_carried_shortfall), 7, places=6)
		self.assertAlmostEqual(demand, 60, places=6)
		self.assertAlmostEqual(flt(row.custom_ury_usable_stock), 0, places=6)
		expected = size_production(demand, 7, 0, 10, 0, 0)["final_qty"]
		self.assertAlmostEqual(flt(row.planned_qty), expected, places=6)


class TestOverproductionThroughStock(IntegrationCase):
	"""Scenario 6: finished stock in the department warehouse reduces block 2."""

	BATCH_SIZE = 10

	def test_overproduction_reduces_next_block_through_stock(self):
		_, result = self.lock([self.row((self.item_a, self.bom_a), 100)])
		plans = self.plans_by_block(result)
		self.submit(plans[self.block1])
		planned = flt(self.po_row(plans[self.block1], self.item_a).planned_qty)
		self.set_produced(plans[self.block1], self.item_a, planned)

		# Non-batch finished item: usable stock is the Bin balance at the department warehouse.
		fx.receive(self.item_a, 25, self.wh)
		refresh_block_plan(plans[self.block2])

		row = self.po_row(plans[self.block2], self.item_a)
		self.assertAlmostEqual(flt(row.custom_ury_usable_stock), 25, places=6)
		expected = size_production(60, 0, 25, 10, 0, 0)["final_qty"]
		self.assertAlmostEqual(flt(row.planned_qty), expected, places=6)
		self.assertLess(flt(row.planned_qty), 60)


class TestSalesRunningAheadSoft(IntegrationCase):
	"""Scenario 7: Soft Sales Plan lets block 2 grow, and its Work Order is accepted."""

	ENFORCEMENT = "Soft"

	def test_sales_running_ahead_soft_mode(self):
		_, result = self.lock([self.row((self.item_a, self.bom_a), 100)])
		plans = self.plans_by_block(result)
		self.submit(plans[self.block1])
		planned = flt(self.po_row(plans[self.block1], self.item_a).planned_qty)
		self.set_produced(plans[self.block1], self.item_a, planned)

		with mock.patch(
			"ury.ury.api.ury_production_blocks._pos_sold_by_item", return_value={self.item_a: 55}
		):
			refresh_block_plan(plans[self.block2])

		row = self.po_row(plans[self.block2], self.item_a)
		self.assertAlmostEqual(flt(row.custom_ury_carried_shortfall), 15, places=6)
		self.assertAlmostEqual(flt(row.planned_qty), 75, places=6)

		self.submit(plans[self.block2], MANUAL_OVERRIDE)
		try:
			self.make_work_order(plans[self.block2], self.po_row(plans[self.block2], self.item_a))
		except OverProductionError as exc:
			self.fail(f"Work Order for block 2 refused as over-production: {exc}")


class TestMtoNotInLaterBlocks(IntegrationCase):
	"""Scenario 8: a MADE_TO_ORDER item of the department is planned in block 1 only."""

	def test_mto_not_in_later_blocks(self):
		mto = fx.make_item("INTMTO").name
		mto_bom = fx.make_bom(mto, [(self.raw, 1)]).name
		fx.make_config(mto, "MADE_TO_ORDER", mto_bom, self.dept, self.unit, minimum=0)

		_, result = self.lock(
			[self.row((self.item_a, self.bom_a), 100), self.row((mto, mto_bom), 20, policy="MADE_TO_ORDER")]
		)
		plans = self.plans_by_block(result)

		self.assertIn(mto, self.item_codes(plans[self.block1]))
		self.assertNotIn(mto, self.item_codes(plans[self.block2]))


class TestWholeNumberSplitKeepsDayTotal(IntegrationCase):
	"""A whole-number item split over blocks keeps the day total (23 -> 14 + 9)."""

	def test_split_23_over_60_40_gives_14_and_9(self):
		frappe.db.set_value("URY Production Block", self.block1, "demand_share_percent", 60)
		frappe.db.set_value("URY Production Block", self.block2, "demand_share_percent", 40)
		self.assertEqual(frappe.db.get_value("UOM", "Nos", "must_be_whole_number"), 1)

		_, result = self.lock([self.row((self.item_a, self.bom_a), 23)])
		plans = self.plans_by_block(result)

		first = flt(self.po_row(plans[self.block1], self.item_a).planned_qty)
		second = flt(self.po_row(plans[self.block2], self.item_a).planned_qty)
		self.assertEqual((first, second), (14, 9))
		self.assertEqual(first + second, 23)
