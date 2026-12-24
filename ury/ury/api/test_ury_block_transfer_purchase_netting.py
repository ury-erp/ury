# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Block transfers net the day's Department Warehouse purchase.

Purchase rows of a department's blocks are linked to the first block plan
(bypass mode), so a later block's own Purchase lookup finds nothing. The
Transfer of block N must net the purchase already inbound for blocks 1..N,
minus what the earlier blocks consumed. Real records, same fixtures as
``test_ury_production_blocks_integration``.
"""

import datetime
import json
import os
from unittest import mock

import frappe
from frappe.utils import flt, getdate, today

from ury.ury.api.test_ury_production_blocks_integration import (
	MANUAL_OVERRIDE,
	PLAN,
	IntegrationCase,
)
from ury.ury.api.ury_production_blocks import refresh_block_plan
from ury.ury.api.ury_production_plan_material_request import generate_purchase_material_request_for_sales_plan
from ury.ury.api.ury_production_transfer import generate_transfer_material_request_for_production_plan
from ury.ury.api.ury_sales_plan_production_plan import create_or_get_department_production_plans
from ury.ury.tests import batch_fixtures as fx

MR = "Material Request"
MR_ITEM = "Material Request Item"
SETTINGS = "URY Production Settings"
DEPARTMENT_WAREHOUSE = "Department Warehouse"
STORE_WAREHOUSE = "Store"


def ensure_purchase_consumed_field():
	"""Create the Production Plan consumption field from the fixture when the site lacks it."""
	name = "Production Plan-custom_ury_purchase_consumed"
	if frappe.db.exists("Custom Field", name):
		return
	path = os.path.join(frappe.get_app_path("ury"), "fixtures", "custom_field.json")
	with open(path) as handle:
		entry = next(row for row in json.load(handle) if row["name"] == name)
	frappe.get_doc(entry).insert(ignore_permissions=True)
	frappe.clear_cache(doctype="Production Plan")


class DepartmentBlockCase(IntegrationCase):
	"""Block department (40% block 1, 60% block 2) with no stock on hand.

	At lock the whole day is bought (Department Warehouse, bypass mode), so the
	Purchase rows of the day sit on block 1's plan. Raw is 1:1 with item_a.
	"""

	RAW_STOCK = 0
	PURCHASE_MODE = DEPARTMENT_WAREHOUSE

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		ensure_purchase_consumed_field()

	def setUp(self):
		super().setUp()
		self.store = fx.warehouse("ZZ Netting Store")
		frappe.db.set_single_value(SETTINGS, "store_warehouse", self.store)
		frappe.db.set_single_value(SETTINGS, "purchase_request_warehouse", self.PURCHASE_MODE)
		frappe.db.set_single_value(SETTINGS, "use_store_stock_before_purchase", 0)

	def lock_day(self, submit=False):
		_, result = self.lock([self.row((self.item_a, self.bom_a), 100)], submit=submit)
		return self.plans_by_block(result)

	def mr_items(self, plan_names, mr_type, item_code=None):
		"""Material Request Item rows (with their own name) of ``mr_type`` linked to the plans."""
		filters = {"production_plan": ["in", plan_names], "parenttype": MR}
		if item_code:
			filters["item_code"] = item_code
		rows = frappe.get_all(MR_ITEM, filters=filters, fields=["name", "parent", "qty", "production_plan"])
		typed = set(
			frappe.get_all(MR, filters={"name": ["in", list({r.parent for r in rows}) or [""]],
				"material_request_type": mr_type}, pluck="name")
		)
		return [r for r in rows if r.parent in typed]

	def purchase_total(self, plan_names):
		return flt(sum(r.qty for r in self.mr_items(plan_names, "Purchase", self.raw)))

	def transfer_qty(self, plan_name):
		return flt(sum(r.qty for r in self.mr_items([plan_name], "Material Transfer", self.raw)))

	def transfer_mr_names(self, plan_name):
		return {r.parent for r in self.mr_items([plan_name], "Material Transfer", self.raw)}

	def set_purchase_qty(self, plan_name, qty):
		"""Make the day's purchase (single raw row on block 1's plan) cover only ``qty``."""
		rows = self.mr_items([plan_name], "Purchase", self.raw)
		self.assertEqual(len(rows), 1)
		frappe.db.set_value(MR_ITEM, rows[0].name, {"qty": qty, "stock_qty": qty})


class TestPurchaseCoversWholeDay(DepartmentBlockCase):
	"""Test 1: purchase covers the whole day -> block 2 transfer is none."""

	def test_block2_transfer_is_none_when_purchase_covers_day(self):
		plans = self.lock_day()
		self.assertAlmostEqual(self.purchase_total(list(plans.values())), 100, places=6)

		result = generate_transfer_material_request_for_production_plan(plans[self.block2])

		self.assertIsNone(result["material_request"])
		self.assertEqual(self.transfer_qty(plans[self.block2]), 0)


class TestPurchaseCoversPartOfDay(DepartmentBlockCase):
	"""Test 2: purchase covers part of the day -> block 2 transfer is the remainder.

	Purchase 70 of a 100 day: block 1 (need 40) is covered; 30 is left for block 2 (need 60).
	"""

	def test_block2_transfer_is_exact_remainder(self):
		plans = self.lock_day()
		self.set_purchase_qty(plans[self.block1], 70)

		result = generate_transfer_material_request_for_production_plan(plans[self.block2])

		self.assertIsNotNone(result["material_request"])
		self.assertAlmostEqual(self.transfer_qty(plans[self.block2]), 30, places=6)


class TestStoreModeUnchanged(DepartmentBlockCase):
	"""Test 3: Store mode ignores Department Warehouse purchase, as before."""

	PURCHASE_MODE = STORE_WAREHOUSE

	def test_store_mode_block2_transfer_unchanged(self):
		plans = self.lock_day()
		self.set_purchase_qty(plans[self.block1], 70)

		generate_transfer_material_request_for_production_plan(plans[self.block2])

		# Store mode nets no Department purchase: the full block 2 shortage is transferred.
		self.assertAlmostEqual(self.transfer_qty(plans[self.block2]), 60, places=6)


class TestNonBlockDepartmentUnchanged(DepartmentBlockCase):
	"""Test 4: a non-block department plan keeps the existing Department netting."""

	def test_non_block_department_transfer_unchanged(self):
		wh2 = fx.warehouse("ZZ Netting Kitchen 2")
		dept2 = fx.make_department("NET2", wh2)
		unit2 = fx.make_unit("NET2", dept2, wh2)
		raw2 = fx.make_item("NETRAW2").name
		item_n = fx.make_item("NETN").name
		bom_n = fx.make_bom(item_n, [(raw2, 1)]).name
		fx.make_config(item_n, "PRE_PRODUCED", bom_n, dept2, unit2, batch_size=0, production_cut=0, production_blocks=[])
		row_n = {
			"item_code": item_n, "qty": 50, "stock_uom": "Nos", "department": dept2,
			"production_unit": unit2, "production_policy": "PRE_PRODUCED", "bom": bom_n,
		}
		_, result = self.lock([self.row((self.item_a, self.bom_a), 100), row_n], submit=True)
		plan_n = next(r["production_plan"] for r in result["production_plans"] if r.get("department") == dept2)

		rows = self.mr_items([plan_n], "Purchase", raw2)
		self.assertEqual(len(rows), 1)
		frappe.db.set_value(MR_ITEM, rows[0].name, {"qty": 20, "stock_qty": 20})

		generate_transfer_material_request_for_production_plan(plan_n)

		# Existing formula: department shortage 50 - purchase on this plan 20.
		transfer = flt(sum(r.qty for r in self.mr_items([plan_n], "Material Transfer", raw2)))
		self.assertAlmostEqual(transfer, 30, places=6)


class TestRepeatCallCreatesNothing(DepartmentBlockCase):
	"""Test 5: a second block 2 call with an unchanged picture creates no second MR."""

	def test_repeat_block2_call_creates_no_second_mr(self):
		plans = self.lock_day()
		self.set_purchase_qty(plans[self.block1], 70)
		generate_transfer_material_request_for_production_plan(plans[self.block2])
		names = self.transfer_mr_names(plans[self.block2])
		self.assertEqual(len(names), 1)

		result = generate_transfer_material_request_for_production_plan(plans[self.block2])

		self.assertIsNone(result["material_request"])
		self.assertEqual(self.transfer_mr_names(plans[self.block2]), names)
		self.assertAlmostEqual(self.transfer_qty(plans[self.block2]), 30, places=6)


class TestBlockOneUnchanged(DepartmentBlockCase):
	"""Test 6: block 1 nets exactly its own linked purchase, as before."""

	def test_block1_transfer_unchanged(self):
		plans = self.lock_day()
		self.set_purchase_qty(plans[self.block1], 70)

		result = generate_transfer_material_request_for_production_plan(plans[self.block1])

		# Block 1 need 40 is covered by its own purchase of 70: no transfer.
		self.assertIsNone(result["material_request"])
		self.assertEqual(self.transfer_qty(plans[self.block1]), 0)


class TestCarriedBlockTopUpAndTransfer(DepartmentBlockCase):
	"""Test 7: block 2 grows by a carry and nothing more is bought or transferred.

	Block 1 is short by 7, carried into block 2 (67). The day still needs 100
	(33 kept by block 1 and 67 in block 2), which the 100 bought at lock covers.
	"""

	def test_carry_is_not_topped_up_or_transferred_again(self):
		plans = self.lock_day()
		self.submit(plans[self.block1])  # deferred: no requests on this submit
		planned = flt(self.po_row(plans[self.block1], self.item_a).planned_qty)
		self.set_produced(plans[self.block1], self.item_a, planned - 7)
		refresh_block_plan(plans[self.block2])
		self.assertAlmostEqual(flt(self.po_row(plans[self.block2], self.item_a).planned_qty), 67, places=6)

		# Real submit: the hook raises the top-up Purchase, then the Transfer.
		doc = frappe.get_doc(PLAN, plans[self.block2])
		doc.custom_ury_release_override_reason = MANUAL_OVERRIDE
		doc.submit()

		names = list(plans.values())
		self.assertAlmostEqual(self.purchase_total(names), 100, places=6)
		# Block 2 shortage 67 is within the purchase remaining (100 - block 1's 33).
		self.assertAlmostEqual(self.transfer_qty(plans[self.block2]), 0, places=6)


class TestCarriedShareNotConsumedTwice(DepartmentBlockCase):
	"""Test 8: block 2 is refreshed before block 1 produced anything, so block 2
	carries block 1's whole plan (40). Block 1 keeps none of it, so it must not
	consume purchase; the day purchase (100) covers the day need (100) and
	block 2's transfer is none.
	"""

	def test_block2_transfer_none_when_carry_is_the_whole_block1_plan(self):
		plans = self.lock_day()
		self.submit(plans[self.block1])  # deferred; block 1 produced nothing
		refresh_block_plan(plans[self.block2])
		self.assertAlmostEqual(flt(self.po_row(plans[self.block2], self.item_a).planned_qty), 100, places=6)

		result = generate_transfer_material_request_for_production_plan(plans[self.block2])

		self.assertIsNone(result["material_request"])
		self.assertEqual(self.transfer_qty(plans[self.block2]), 0)


class TestCarryPerFinishedItem(DepartmentBlockCase):
	"""Test 9: two finished items with different raws; only item A is carried.

	Block 1 plans A 40 (raw A) and C 20 (raw C). A is not produced at all, so its
	whole block-1 share (40) is carried into block 2; C is produced in full, so
	nothing of C is carried. Purchase at lock: raw A 100, raw C 50 on block 1;
	set to raw A 100 and raw C 30, so the purchase is partial for C only.

	Hand computation (exact, per raw):
	  block 1 keeps A 0 and C 20 -> consumes raw A 0, raw C min(20, 30) = 20
	  block 2 free: raw A 100 - 0 = 100, raw C 30 - 20 = 10
	  block 2 need: raw A 100 (A 60 + carry 40), raw C 30 (C 30, no carry)
	  block 2 transfer: raw A 100 - 100 = 0, raw C 30 - 10 = 20
	"""

	def test_transfer_per_raw_item_with_only_one_item_carried(self):
		raw_c = fx.make_item("NETRAWC").name
		item_c = fx.make_item("NETC").name
		bom_c = fx.make_bom(item_c, [(raw_c, 1)]).name
		fx.make_config(
			item_c, "PRE_PRODUCED", bom_c, self.dept, self.unit, batch_size=0, production_cut=0,
			production_blocks=[{"production_block": self.block1}, {"production_block": self.block2}],
		)
		_, result = self.lock([
			self.row((self.item_a, self.bom_a), 100),
			self.row((item_c, bom_c), 50),
		])
		plans = self.plans_by_block(result)
		self.assertAlmostEqual(flt(self.po_row(plans[self.block1], self.item_a).planned_qty), 40, places=6)
		self.assertAlmostEqual(flt(self.po_row(plans[self.block1], item_c).planned_qty), 20, places=6)

		self.set_purchase_qty_for(plans[self.block1], raw_c, 30)
		self.submit(plans[self.block1])
		self.set_produced(plans[self.block1], item_c, 20)  # C fully produced; A not produced
		refresh_block_plan(plans[self.block2])
		self.assertAlmostEqual(flt(self.po_row(plans[self.block2], self.item_a).planned_qty), 100, places=6)
		self.assertAlmostEqual(flt(self.po_row(plans[self.block2], item_c).planned_qty), 30, places=6)

		generate_transfer_material_request_for_production_plan(plans[self.block2])

		self.assertAlmostEqual(self.transfer_qty_for(plans[self.block2], self.raw), 0, places=6)
		self.assertAlmostEqual(self.transfer_qty_for(plans[self.block2], raw_c), 20, places=6)

	def set_purchase_qty_for(self, plan_name, item_code, qty):
		rows = self.mr_items([plan_name], "Purchase", item_code)
		self.assertEqual(len(rows), 1)
		frappe.db.set_value(MR_ITEM, rows[0].name, {"qty": qty, "stock_qty": qty})

	def transfer_qty_for(self, plan_name, item_code):
		return flt(sum(r.qty for r in self.mr_items([plan_name], "Material Transfer", item_code)))


class TestConsumptionStoredAtSubmit(DepartmentBlockCase):
	"""Block 1's use of the day purchase is fixed when it is submitted.

	Purchase 50 of a 100 day; block 1 (need 40) consumes 40 of it, leaving 10
	for block 2 (need 60). The purchase then lands and production uses 40, so
	the department holds 10. A live recompute of block 1's shortage (40 - 10 = 30)
	would read its consumption as 30 and free 20 for block 2; the stored 40
	keeps it at 10. Block 2: shortage 60 - 10 stock = 50, less free 10 = 40.
	"""

	def use_in_block1(self, plan_name, qty):
		"""Record ``qty`` of the raw as consumed by a Work Order of ``plan_name``."""
		work_order = frappe.get_doc({
			"doctype": "Work Order", "name": "ZZ-NET-WO", "production_plan": plan_name, "docstatus": 1,
		})
		work_order.db_insert()
		frappe.get_doc({
			"doctype": "Work Order Item", "name": "ZZ-NET-WOI", "parent": work_order.name,
			"parenttype": "Work Order", "parentfield": "required_items",
			"item_code": self.raw, "consumed_qty": qty, "docstatus": 1,
		}).db_insert()

	def test_block2_transfer_uses_consumption_recorded_at_block1_submit(self):
		plans = self.lock_day()
		self.set_purchase_qty(plans[self.block1], 50)
		self.submit(plans[self.block1])  # deferred: no requests on this submit
		generate_transfer_material_request_for_production_plan(plans[self.block1])  # as the submit hook does
		fx.receive(self.raw, 10, self.wh)  # 50 landed, 40 used by block 1's production
		self.use_in_block1(plans[self.block1], 40)

		generate_transfer_material_request_for_production_plan(plans[self.block2])

		self.assertAlmostEqual(self.transfer_qty(plans[self.block2]), 40, places=6)

	def test_plan_without_stored_consumption_falls_back_to_live_figure(self):
		plans = self.lock_day()
		self.set_purchase_qty(plans[self.block1], 50)
		self.submit(plans[self.block1])
		generate_transfer_material_request_for_production_plan(plans[self.block1])
		frappe.db.set_value(PLAN, plans[self.block1], "custom_ury_purchase_consumed", None)
		fx.receive(self.raw, 10, self.wh)
		self.use_in_block1(plans[self.block1], 40)

		generate_transfer_material_request_for_production_plan(plans[self.block2])

		self.assertAlmostEqual(self.transfer_qty(plans[self.block2]), 30, places=6)


class TestCarryTakenBySkippingBlock(DepartmentBlockCase):
	"""Block 2 is released before block 1 is due, so block 3 takes block 1's shortfall.

	Day 100 = 40 / 40 / 20, all purchased. Block 1 produces nothing and block 2
	everything: block 3 is
	20 + 40 = 60 and block 1 keeps none of its purchase. Free for block 3 is
	100 - 0 - 40 = 60, so it transfers nothing.
	"""

	def make_pre(self, code, blocks, batch_size):
		if blocks:
			frappe.db.set_value("URY Production Block", self.block2, "demand_share_percent", 40)
			self.block3 = self.make_block("Night", 3, "23:59:30", 20)
			blocks = [*blocks, self.block3]
		return super().make_pre(code, blocks, batch_size)

	def test_block1_keeps_nothing_of_what_block3_carried(self):
		plans = self.lock_day()
		self.submit(plans[self.block1])
		generate_transfer_material_request_for_production_plan(plans[self.block1])
		before_block1_due = datetime.datetime.combine(getdate(today()), datetime.time(0, 0))
		with mock.patch("ury.ury.api.ury_production_blocks.now_datetime", return_value=before_block1_due):
			refresh_block_plan(plans[self.block2])
			self.submit(plans[self.block2], reason=MANUAL_OVERRIDE)
		generate_transfer_material_request_for_production_plan(plans[self.block2])
		self.set_produced(plans[self.block2], self.item_a, 40)  # block 2 keeps all of its own
		refresh_block_plan(plans[self.block3])
		self.assertAlmostEqual(flt(self.po_row(plans[self.block3], self.item_a).planned_qty), 60, places=6)

		generate_transfer_material_request_for_production_plan(plans[self.block3])

		self.assertAlmostEqual(self.transfer_qty(plans[self.block3]), 0, places=6)


class TestBlockConsumptionIncludesBuffer(DepartmentBlockCase):
	"""Buffer Stock % and blocks together: block 1 uses the purchase with its buffer.

	20% buffer, purchase 60. Block 1 needs 48 (40 + 8), leaving 12; block 2 needs
	72 (60 + 12), so it transfers 60. Without the buffer in block 1's use, 20
	would read as free and block 2 would get 52.
	"""

	def run_block2(self, submit_block1):
		frappe.db.set_value("Item", self.raw, "custom_ury_buffer_stock_percent", 20)
		plans = self.lock_day()
		self.set_purchase_qty(plans[self.block1], 60)
		if submit_block1:
			self.submit(plans[self.block1])
			generate_transfer_material_request_for_production_plan(plans[self.block1])
			self.set_produced(plans[self.block1], self.item_a, 40)
		generate_transfer_material_request_for_production_plan(plans[self.block2])
		return self.transfer_qty(plans[self.block2])

	def test_stored_consumption_includes_buffer(self):
		self.assertAlmostEqual(self.run_block2(submit_block1=True), 60, places=6)

	def test_live_consumption_includes_buffer(self):
		self.assertAlmostEqual(self.run_block2(submit_block1=False), 60, places=6)


class TestArrivedPurchaseNotNettedTwice(DepartmentBlockCase):
	"""Arrived goods are in stock, so their request no longer counts as on order."""

	def arrive(self, plan_name, qty, stock):
		"""The day's purchase row (``qty``) has arrived; ``stock`` of it is left."""
		row = self.mr_items([plan_name], "Purchase", self.raw)[0]
		frappe.db.set_value(MR_ITEM, row.name, {"qty": qty, "stock_qty": qty, "received_qty": qty})
		if stock:
			fx.receive(self.raw, stock, self.wh)

	def buy(self, plans):
		generate_purchase_material_request_for_sales_plan(
			frappe.db.get_value(PLAN, plans[self.block1], "custom_ury_sales_plan")
		)
		return self.purchase_total(list(plans.values()))

	def test_shortfall_after_arrival_is_bought(self):
		# 70 asked and arrived, 100 needed: 30 more (netting 70 twice buys nothing).
		plans = self.lock_day(submit=True)
		before = self.purchase_total(list(plans.values()))
		self.arrive(plans[self.block1], 70, stock=70)
		self.assertAlmostEqual(self.buy(plans) - 70, 30, places=6, msg=f"lock bought {before}")

	def test_consumed_material_is_not_bought_again(self):
		plans = self.lock_day(submit=True)
		self.arrive(plans[self.block1], 100, stock=0)
		work_order = frappe.get_doc({
			"doctype": "Work Order", "name": "ZZ-NET-WO", "production_plan": plans[self.block1], "docstatus": 1,
		})
		work_order.db_insert()
		frappe.get_doc({
			"doctype": "Work Order Item", "name": "ZZ-NET-WOI", "parent": work_order.name,
			"parenttype": "Work Order", "parentfield": "required_items",
			"item_code": self.raw, "consumed_qty": 100, "docstatus": 1,
		}).db_insert()
		self.assertAlmostEqual(self.buy(plans), 100, places=6)

	def test_later_block_transfer_after_arrival(self):
		# 50 asked and arrived, block 1 used 40: block 2 needs 60 and holds 10.
		plans = self.lock_day()
		self.arrive(plans[self.block1], 50, stock=10)
		generate_transfer_material_request_for_production_plan(plans[self.block2])
		self.assertAlmostEqual(self.transfer_qty(plans[self.block2]), 50, places=6)
