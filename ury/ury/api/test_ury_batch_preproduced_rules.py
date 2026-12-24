"""Pre-Produced batch rules: Batch Size, Production Cut and Minimum Production.

Sizing happens in the target compiler (``ury_batch_calc.size_production``).
Real records, rolled back, same fixtures as test_ury_batch_preproduced_stock.
"""

import frappe
from frappe.utils import add_days, today

from ury.ury.api.test_ury_batch_service import BatchTestCase
from ury.ury.api.ury_production_target_compiler import compile_production_targets
from ury.ury.api.ury_sales_plan_production_plan import _target_to_production_plan_item
from ury.ury.tests import batch_fixtures as fx


class BatchRulesCase(BatchTestCase):
	def setUp(self):
		super().setUp()
		self.wh = fx.warehouse("ZZ Batch Rules Kitchen")
		self.dept = fx.make_department("BRL", self.wh)
		self.unit = fx.make_unit("BRL", self.dept, self.wh)
		self.raw = fx.make_item("BRLRAW").name
		fx.receive(self.raw, 500, self.wh)

	def product(self, code, batch_size=0, cut=0, minimum=0, bom_items=None):
		item = fx.make_item(code).name
		bom = fx.make_bom(item, bom_items or [(self.raw, 1)]).name
		fx.make_config(
			item,
			"PRE_PRODUCED",
			bom,
			self.dept,
			self.unit,
			batch_size=batch_size,
			production_cut=cut,
			minimum=minimum,
		)
		return item, bom

	def snapshot(self, item, bom, qty):
		return {
			"branch": fx.BRANCH, "company": fx.company(), "plan_date": str(add_days(today(), 1)),
			"items": [{"item_code": item, "qty": qty, "stock_uom": "Nos", "department": self.dept,
					   "production_unit": self.unit, "production_policy": "PRE_PRODUCED", "bom": bom}],
		}

	def target(self, departments, item):
		for bucket in departments.values():
			for target in bucket.get("targets") or []:
				if target["item_code"] == item:
					return target
		return None

	def required(self, departments, item):
		target = self.target(departments, item)
		return target["required_qty"] if target else 0


class TestBatchRules(BatchRulesCase):
	def test_batch_size_cut_and_minimum(self):
		# Batch 10, cut 3, minimum 20: 2 is dropped (remainder within cut),
		# 5 is one batch lifted to the minimum, 13 keeps one batch (remainder 3 <= cut),
		# 25 is two batches plus one more (remainder 5 > cut).
		item, bom = self.product("CUTMIN", batch_size=10, cut=3, minimum=20)
		for qty, expected in ((2, 0), (5, 20), (13, 20), (25, 30)):
			departments, _blockers = compile_production_targets(self.snapshot(item, bom, qty), fx.BRANCH, fx.company())
			self.assertEqual(self.required(departments, item), expected, f"demand {qty}")

		departments, _blockers = compile_production_targets(self.snapshot(item, bom, 5), fx.BRANCH, fx.company())
		sizing = self.target(departments, item)["sizing"]
		self.assertTrue(sizing["minimum_applied"])
		self.assertEqual(sizing["rounded_qty"], 10)
		self.assertEqual(sizing["final_qty"], 20)

	def test_usable_stock_and_carried_shortfall(self):
		# net = 10 + 4 carried - 6 usable = 8, one batch of 5 rounds to 10.
		item, bom = self.product("CARRY", batch_size=5)
		key = (item, self.wh)
		departments, _blockers = compile_production_targets(
			self.snapshot(item, bom, 10),
			fx.BRANCH,
			fx.company(),
			stock_offsets={key: 6},
			carried_shortfalls={key: 4},
		)
		self.assertEqual(self.required(departments, item), 10)
		sizing = self.target(departments, item)["sizing"]
		self.assertEqual(sizing["net_qty"], 8)
		self.assertEqual(sizing["rounded_qty"], 10)

	def test_nested_part_follows_final_qty(self):
		# Parent batch 10 rounds 13 up to 20; its nested part is 1 per unit, so 20.
		nested, _nested_bom = self.product("NESTED")
		parent = fx.make_item("PARENT").name
		parent_bom = fx.make_bom(parent, [(nested, 1), (self.raw, 1)]).name
		fx.make_config(parent, "PRE_PRODUCED", parent_bom, self.dept, self.unit, batch_size=10, production_cut=0)
		departments, _blockers = compile_production_targets(
			self.snapshot(parent, parent_bom, 13), fx.BRANCH, fx.company()
		)
		self.assertEqual(self.required(departments, parent), 20)
		self.assertEqual(self.required(departments, nested), 20)

	def test_production_plan_item_breakdown_fields(self):
		item, bom = self.product("BREAK", batch_size=10, cut=3, minimum=20)
		departments, _blockers = compile_production_targets(self.snapshot(item, bom, 5), fx.BRANCH, fx.company())
		row = _target_to_production_plan_item(self.target(departments, item), str(add_days(today(), 1)))
		self.assertEqual(row["planned_qty"], 20)
		self.assertEqual(row["custom_ury_suggested_qty"], 20)
		self.assertEqual(row["custom_ury_block_demand"], 5)
		self.assertEqual(row["custom_ury_carried_shortfall"], 0)
		self.assertEqual(row["custom_ury_usable_stock"], 0)
		self.assertEqual(row["custom_ury_net_qty"], 5)
		self.assertEqual(row["custom_ury_rounded_qty"], 10)
		self.assertEqual(row["custom_ury_minimum_applied"], 1)

	def test_ipc_rejects_cut_not_below_batch(self):
		item = fx.make_item("BADCUT").name
		bom = fx.make_bom(item, [(self.raw, 1)]).name
		with self.assertRaises(frappe.ValidationError):
			fx.make_config(item, "PRE_PRODUCED", bom, self.dept, self.unit, batch_size=10, production_cut=10)
