"""Block departments: Purchase Material Requests cover the whole day.

``_merge_buckets`` is pure. The lock test runs on real records and is rolled
back by BatchTestCase.
"""

import copy
import unittest

import frappe
from frappe.query_builder.functions import Sum
from frappe.utils import flt

from ury.ury.api.test_ury_batch_service import BatchTestCase
from ury.ury.api.test_ury_production_block_plans import BlockPlanCase
from ury.ury.api.ury_production_plan_material_request import (
	_merge_buckets,
	generate_purchase_material_request_for_sales_plan,
)
from ury.ury.tests import batch_fixtures as fx


def target(item_code, bom_no, qty, raw_rows):
	return {
		"item_code": item_code,
		"bom_no": bom_no,
		"required_qty": qty,
		"stock_uom": "Nos",
		"component_vector": [],
		"raw_material_vector": raw_rows,
	}


def raw(item_code, qty):
	return {"item_code": item_code, "required_qty": qty, "stock_uom": "Kg"}


def qty_by_item(rows):
	return {row["item_code"]: row["required_qty"] for row in rows}


class TestMergeBuckets(unittest.TestCase):
	def test_same_target_in_two_blocks_sums_and_merges_raw_materials(self):
		first = {
			"warehouse": "Kitchen",
			"targets": [target("A", "BOM-A", 40, [raw("RICE", 40), raw("SALT", 4)])],
			"external_receipt_targets": [],
		}
		second = {
			"warehouse": "Kitchen",
			"targets": [target("A", "BOM-A", 60, [raw("RICE", 60), raw("SALT", 6), raw("LEMON", 1)])],
			"external_receipt_targets": [],
		}

		merged = _merge_buckets([first, second])

		self.assertEqual(merged["warehouse"], "Kitchen")
		self.assertEqual(len(merged["targets"]), 1)
		row = merged["targets"][0]
		self.assertEqual(flt(row["required_qty"]), 100)
		self.assertEqual(
			qty_by_item(row["raw_material_vector"]), {"RICE": 100, "SALT": 10, "LEMON": 1}
		)
		self.assertEqual(row["raw_material_vector"][0]["stock_uom"], "Kg")

	def test_distinct_targets_are_kept(self):
		first = {"warehouse": "Kitchen", "targets": [target("A", "BOM-A", 40, [raw("RICE", 40)])]}
		second = {"warehouse": "Kitchen", "targets": [target("B", "BOM-B", 5, [raw("RICE", 5)])]}

		merged = _merge_buckets([first, second])

		self.assertEqual(sorted(row["item_code"] for row in merged["targets"]), ["A", "B"])
		self.assertEqual({row["item_code"]: flt(row["required_qty"]) for row in merged["targets"]}, {"A": 40, "B": 5})

	def test_external_receipts_merge_by_item_and_bom(self):
		external = lambda qty: {"item_code": "X", "bom_no": None, "required_qty": qty, "stock_uom": "Nos"}
		first = {"warehouse": "Kitchen", "targets": [], "external_receipt_targets": [external(5)]}
		second = {"warehouse": "Kitchen", "targets": [], "external_receipt_targets": [external(3)]}

		merged = _merge_buckets([first, second])

		self.assertEqual(len(merged["external_receipt_targets"]), 1)
		self.assertEqual(flt(merged["external_receipt_targets"][0]["required_qty"]), 8)

	def test_inputs_are_not_mutated(self):
		first = {"warehouse": "Kitchen", "targets": [target("A", "BOM-A", 40, [raw("RICE", 40)])]}
		second = {"warehouse": "Kitchen", "targets": [target("A", "BOM-A", 60, [raw("RICE", 60)])]}
		before = copy.deepcopy([first, second])

		_merge_buckets([first, second])

		self.assertEqual([first, second], before)

	def test_no_buckets_gives_empty_bucket(self):
		self.assertEqual(
			_merge_buckets([]),
			{"warehouse": None, "targets": [], "external_receipt_targets": []},
		)


class TestBlockPurchaseAtLock(BlockPlanCase):
	def setUp(self):
		# Not BlockPlanCase.setUp: it receives stock for its raw item, which
		# would net the requirement away. Here the raw item has no stock.
		BatchTestCase.setUp(self)
		self.store = fx.warehouse("ZZ Block Purchase Store")
		self.wh = fx.warehouse("ZZ Block Purchase Kitchen")
		self.dept = fx.make_department("BPR", self.wh)
		self.unit = fx.make_unit("BPR", self.dept, self.wh)
		self.raw = fx.make_item("BPRRAW").name
		self.block1 = self.make_block("Lunch", 1, "11:00:00", 40)
		self.block2 = self.make_block("Dinner", 2, "17:00:00", 60)
		self.item_a, self.bom_a = self.make_pre("BPRA", [self.block1, self.block2])
		frappe.db.set_single_value("URY Production Settings", "store_warehouse", self.store)

	def purchased_qty(self, plan_name, item_code):
		MaterialRequest = frappe.qb.DocType("Material Request")
		MaterialRequestItem = frappe.qb.DocType("Material Request Item")
		rows = (
			frappe.qb.from_(MaterialRequestItem)
			.inner_join(MaterialRequest)
			.on(
				(MaterialRequest.name == MaterialRequestItem.parent)
				& (MaterialRequestItem.parenttype == "Material Request")
			)
			.select(Sum(MaterialRequestItem.qty).as_("qty"))
			.where(MaterialRequestItem.production_plan == plan_name)
			.where(MaterialRequestItem.item_code == item_code)
			.where(MaterialRequest.material_request_type == "Purchase")
			.where(MaterialRequest.docstatus == 1)
		).run(as_dict=True)
		return flt(rows[0]["qty"])

	def test_purchase_at_lock_covers_all_block_drafts(self):
		sales_plan, result = self.lock([self.row((self.item_a, self.bom_a), 100)])
		plans = {row["production_block"]: row["production_plan"] for row in self.block_rows(result)}
		self.assertEqual(set(plans), {self.block1, self.block2})
		for name in plans.values():
			self.assertEqual(frappe.db.get_value("Production Plan", name, "docstatus"), 0)

		# 100% of A on two Draft blocks needs 100 raw, all on the first block's plan.
		self.assertEqual(self.purchased_qty(plans[self.block1], self.raw), 100)
		self.assertEqual(self.purchased_qty(plans[self.block2], self.raw), 0)

		again = generate_purchase_material_request_for_sales_plan(sales_plan.name)
		self.assertEqual(again["material_requests"], [])
		self.assertEqual(self.purchased_qty(plans[self.block1], self.raw), 100)
