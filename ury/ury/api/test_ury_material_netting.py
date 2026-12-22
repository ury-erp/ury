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
