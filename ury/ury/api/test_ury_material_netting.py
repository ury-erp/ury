# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Material quantity netting of Purchase and Transfer requests.

Real records, same fixtures as ``test_ury_block_transfer_purchase_netting``.
"""

import datetime
from unittest import mock

import frappe
from frappe.utils import flt, getdate, today

from ury.ury.api.test_ury_block_transfer_purchase_netting import (
	STORE_WAREHOUSE,
	DepartmentBlockCase,
)
from ury.ury.api.test_ury_production_blocks_integration import MANUAL_OVERRIDE, PLAN
from ury.ury.api.ury_production_blocks import refresh_block_plan
from ury.ury.api.ury_production_plan_material_request import generate_purchase_material_request_for_sales_plan
from ury.ury.api.ury_production_transfer import (
	_transfer_supply_by_item,
	execute_store_to_department_transfer,
	generate_transfer_material_request_for_production_plan,
)
from ury.ury.tests import batch_fixtures as fx

MR_ITEM = "Material Request Item"


class NettingCase(DepartmentBlockCase):
	PURCHASE_MODE = STORE_WAREHOUSE

	def set_shares(self, share1, share2):
		frappe.db.set_value("URY Production Block", self.block1, "demand_share_percent", share1)
		frappe.db.set_value("URY Production Block", self.block2, "demand_share_percent", share2)

	def buy(self, plan_name):
		generate_purchase_material_request_for_sales_plan(
			frappe.db.get_value(PLAN, plan_name, "custom_ury_sales_plan")
		)

	def consume(self, plan_name, qty, warehouse):
		"""A submitted Work Order of the plan consumed ``qty`` of the raw from ``warehouse``."""
		work_order = frappe.get_doc({
			"doctype": "Work Order", "name": f"ZZ-QTY-WO-{plan_name}", "production_plan": plan_name, "docstatus": 1,
		})
		work_order.db_insert()
		frappe.get_doc({
			"doctype": "Work Order Item", "name": f"ZZ-QTY-WOI-{plan_name}", "parent": work_order.name,
			"parenttype": "Work Order", "parentfield": "required_items",
			"item_code": self.raw, "consumed_qty": qty, "docstatus": 1,
		}).db_insert()
		fx.stock_entry("Material Issue", [{"item_code": self.raw, "qty": qty, "s_warehouse": warehouse}])

	def submit_block2_early(self, plans):
		"""Release block 2 before block 1 is due, so nothing of block 1 is carried."""
		before_block1_due = datetime.datetime.combine(getdate(today()), datetime.time(0, 0))
		with mock.patch("ury.ury.api.ury_production_blocks.now_datetime", return_value=before_block1_due):
			refresh_block_plan(plans[self.block2])
			self.submit(plans[self.block2], reason=MANUAL_OVERRIDE)

	def set_multiple(self, multiple):
		frappe.db.set_value("Item", self.raw, "custom_ury_issue_multiple", multiple)
		frappe.clear_document_cache("Item", self.raw)


class TestCarryNotBoughtTwice(NettingCase):
	PURCHASE_MODE = "Department Warehouse"

	def test_refreshed_block_carry_is_not_bought_again(self):
		self.set_shares(60, 40)
		plans = self.lock_day()
		row = self.mr_items(list(plans.values()), "Purchase", self.raw)[0]
		self.assertAlmostEqual(self.purchase_total(list(plans.values())), 100, places=6)
		frappe.db.set_value(MR_ITEM, row.name, "received_qty", 100)
		fx.receive(self.raw, 100, self.wh)
		self.submit(plans[self.block1])  # nothing produced
		refresh_block_plan(plans[self.block2])
		self.assertAlmostEqual(flt(self.po_row(plans[self.block2], self.item_a).planned_qty), 100, places=6)
		self.submit(plans[self.block2], reason=MANUAL_OVERRIDE)

		self.buy(plans[self.block1])

		self.assertAlmostEqual(self.purchase_total(list(plans.values())), 100, places=6)


class TestConsumptionWithoutRequest(NettingCase):
	def lock_half_consumed(self):
		"""Blocks need 10 and 10, the department holds 20, block 1 uses its 10."""
		self.set_shares(50, 50)
		fx.receive(self.raw, 20, self.wh)
		_, result = self.lock([self.row((self.item_a, self.bom_a), 20)])
		plans = self.plans_by_block(result)
		self.submit(plans[self.block1])
		self.consume(plans[self.block1], 10, self.wh)
		self.set_produced(plans[self.block1], self.item_a, 10)
		return plans

	def test_consumed_material_is_not_bought_again(self):
		plans = self.lock_half_consumed()
		refresh_block_plan(plans[self.block2])
		self.submit(plans[self.block2], reason=MANUAL_OVERRIDE)

		self.buy(plans[self.block1])

		self.assertAlmostEqual(self.purchase_total(list(plans.values())), 0, places=6)

	def test_transfer_supply_counts_consumption_up_to_the_shortage(self):
		plans = self.lock_half_consumed()
		row = {"item_code": self.raw, "required_qty": 10, "department_available": 6, "department_shortage": 4}

		supply = _transfer_supply_by_item([plans[self.block1]], self.wh, [row])

		self.assertEqual(supply, {self.raw: 4})


class TestConsumptionCreditPerDepartment(NettingCase):
	def make_dept(self, code, stock):
		warehouse = fx.warehouse(f"ZZ Netting {code}")
		department = fx.make_department(code, warehouse)
		unit = fx.make_unit(code, department, warehouse)
		item = fx.make_item(f"NET{code}").name
		bom = fx.make_bom(item, [(self.raw, 1)]).name
		fx.make_config(item, "PRE_PRODUCED", bom, department, unit, batch_size=0, production_cut=0, production_blocks=[])
		if stock:
			fx.receive(self.raw, stock, warehouse)
		return warehouse, {
			"item_code": item, "stock_uom": "Nos", "department": department,
			"production_unit": unit, "production_policy": "PRE_PRODUCED", "bom": bom,
		}

	def test_covered_departments_consumption_does_not_net_another(self):
		wh_a, row_a = self.make_dept("QA", 100)
		_, row_c = self.make_dept("QC", 0)
		_, row_b = self.make_dept("QB", 0)
		sales_plan, result = self.lock([dict(row_a, qty=10), dict(row_c, qty=5), dict(row_b, qty=20)])
		plans = {r["department"]: r["production_plan"] for r in result["production_plans"]}
		self.submit(plans[row_a["department"]])
		self.submit(plans[row_c["department"]])
		generate_purchase_material_request_for_sales_plan(sales_plan.name)
		self.assertAlmostEqual(self.purchase_total(list(plans.values())), 5, places=6)
		self.consume(plans[row_a["department"]], 10, wh_a)
		self.submit(plans[row_b["department"]])

		generate_purchase_material_request_for_sales_plan(sales_plan.name)

		self.assertAlmostEqual(self.purchase_total(list(plans.values())), 25, places=6)


class TestEarlierBlockStockIsReserved(NettingCase):
	def test_block2_does_not_reuse_block1_unconsumed_stock(self):
		self.set_shares(50, 50)
		fx.receive(self.raw, 20, self.store)
		plans = self.lock_day_qty(20)
		self.submit(plans[self.block1])
		generate_transfer_material_request_for_production_plan(plans[self.block1])
		self.assertTrue(execute_store_to_department_transfer(plans[self.block1])["stock_entries"])
		self.submit_block2_early(plans)

		generate_transfer_material_request_for_production_plan(plans[self.block2])

		self.assertAlmostEqual(self.transfer_qty(plans[self.block2]), 10, places=6)
		self.assertTrue(execute_store_to_department_transfer(plans[self.block2])["stock_entries"])

	def lock_day_qty(self, qty):
		_, result = self.lock([self.row((self.item_a, self.bom_a), qty)])
		return self.plans_by_block(result)


class TestEarlierBlockStockIsReservedDepartmentMode(TestEarlierBlockStockIsReserved):
	PURCHASE_MODE = "Department Warehouse"

	def setUp(self):
		super().setUp()
		frappe.db.set_single_value("URY Production Settings", "use_store_stock_before_purchase", 1)


class TestPurchaseUsesIssueMultiple(NettingCase):
	def lock_three(self):
		_, result = self.lock([self.row((self.item_b, self.bom_b), 3)])
		return self.plans_by_block(result)

	def test_purchase_is_rounded_up_to_the_issue_multiple(self):
		self.set_multiple(10)

		plans = self.lock_three()

		self.assertAlmostEqual(self.purchase_total(list(plans.values())), 10, places=6)
		self.buy(plans[self.block1])
		self.assertAlmostEqual(self.purchase_total(list(plans.values())), 10, places=6)

	def test_execute_reports_a_blocker_when_store_lacks_the_multiple(self):
		self.set_multiple(10)
		fx.receive(self.raw, 5, self.store)
		plans = self.lock_three()
		self.submit(plans[self.block1])
		generate_transfer_material_request_for_production_plan(plans[self.block1])
		self.assertAlmostEqual(self.transfer_qty(plans[self.block1]), 10, places=6)

		result = execute_store_to_department_transfer(plans[self.block1])

		self.assertEqual(result["stock_entries"], [])
		self.assertEqual([b["type"] for b in result["blockers"]], ["store_shortage"])
