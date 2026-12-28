"""Block plans split the Pre-Produced components of a Product Bundle by their own blocks.

Real records, rolled back. Plan date is tomorrow; without sales history the split
falls back to demand_share_percent (40 / 60).
"""

import frappe
from frappe.utils import add_days, today

from ury.ury.api.test_ury_production_block_plans import PLAN, BlockPlanCase
from ury.ury.api.ury_production_blocks import (
	_pos_sold_by_item,
	compile_plan_bucket,
	hourly_sales_profile,
)
from ury.ury.tests import batch_fixtures as fx


class TestBlockBundleComponents(BlockPlanCase):
	def make_bundle(self, code, components):
		parent = fx.make_item(code).name
		frappe.db.set_value("Item", parent, "is_stock_item", 0)
		bundle = frappe.get_doc(
			{
				"doctype": "Product Bundle",
				"new_item_code": parent,
				"items": [{"item_code": item, "qty": qty} for item, qty in components],
			}
		).insert(ignore_permissions=True)
		fx.make_config(parent, "BUNDLE", None, self.dept, self.unit, product_bundle=bundle.name)
		return parent

	def bundle_row(self, item, qty):
		return dict(self.row((item, None), qty), production_policy="BUNDLE")

	def test_components_split_by_their_own_blocks(self):
		full = self.make_bundle("BLKFULL", [(self.item_a, 1), (self.item_b, 1)])
		double = self.make_bundle("BLKDOUBLE", [(self.item_a, 2)])

		sales_plan, result = self.lock([self.bundle_row(full, 100), self.bundle_row(double, 50)])

		plans = {r["production_block"]: r["production_plan"] for r in self.block_rows(result)}
		self.assertEqual(set(plans), {self.block1, self.block2})
		self.assertEqual(
			self.planned(frappe.get_doc(PLAN, plans[self.block1])), {self.item_a: 80, self.item_b: 100}
		)
		self.assertEqual(self.planned(frappe.get_doc(PLAN, plans[self.block2])), {self.item_a: 120})

		# Preparing the plan needs the same rows back from the snapshot.
		bucket, _ = compile_plan_bucket(sales_plan, self.dept, plans[self.block2])
		self.assertEqual([t["item_code"] for t in bucket["targets"]], [self.item_a])

	def test_bundle_sales_count_for_the_component(self):
		full = self.make_bundle("BLKSOLD", [(self.item_a, 2)])
		plan_date = add_days(today(), 1)
		self.sell(full, 8, add_days(plan_date, -7), "18:00:00")
		self.sell(self.item_a, 1, add_days(plan_date, -7), "12:00:00")
		self.sell(full, 6, plan_date, "09:00:00")

		profile = hourly_sales_profile(fx.BRANCH, fx.company(), plan_date, [self.item_a])
		self.assertEqual(profile, {self.item_a: {18: 16, 12: 1}})
		self.assertEqual(
			_pos_sold_by_item(fx.BRANCH, fx.company(), plan_date, [self.item_a]), {self.item_a: 12}
		)

	def sell(self, item, qty, posting_date, posting_time):
		invoice = frappe.get_doc(
			{
				"doctype": "POS Invoice",
				"branch": fx.BRANCH,
				"company": fx.company(),
				"posting_date": posting_date,
				"posting_time": posting_time,
				"status": "Paid",
				"docstatus": 1,
			}
		)
		invoice.name = frappe.generate_hash(length=12)
		invoice.db_insert()
		line = frappe.get_doc(
			{
				"doctype": "POS Invoice Item",
				"parent": invoice.name,
				"parenttype": "POS Invoice",
				"parentfield": "items",
				"item_code": item,
				"qty": qty,
			}
		)
		line.name = frappe.generate_hash(length=12)
		line.db_insert()
