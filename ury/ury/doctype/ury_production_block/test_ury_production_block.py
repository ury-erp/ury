# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# See license.txt

import frappe
from frappe.utils import flt

from ury.patches.v3_52 import split_minimum_production_qty as patch_module
from ury.ury.api.test_ury_batch_service import BatchTestCase
from ury.ury.tests import batch_fixtures as fx

IPC = "URY Item Production Configuration"


class TestURYProductionBlock(BatchTestCase):
	"""Real records, rolled back (BatchTestCase avoids ERPNext's test bootstrap)."""

	def setUp(self):
		super().setUp()
		wh = fx.warehouse("ZZ-BLOCK-TEST")
		self.department = fx.make_department("BLOCKS", wh)
		self.other_department = fx.make_department("BLOCKS-OTHER", wh)

	def _make_block(self, sequence, due_time, share=0, department=None, block_name=None, enabled=1):
		return frappe.get_doc(
			{
				"doctype": "URY Production Block",
				"department": department or self.department,
				"block_name": block_name or f"Block {sequence}",
				"due_time": due_time,
				"sequence": sequence,
				"demand_share_percent": share,
				"enabled": enabled,
			}
		).insert(ignore_permissions=True)

	def test_due_time_must_increase_with_sequence(self):
		self._make_block(1, "12:00:00", block_name="Lunch")
		with self.assertRaises(frappe.ValidationError):
			self._make_block(2, "11:00:00", block_name="Early")

		self._make_block(2, "17:00:00", block_name="Evening")

	def test_duplicate_sequence_rejected(self):
		self._make_block(1, "12:00:00", block_name="Lunch")
		with self.assertRaises(frappe.ValidationError):
			self._make_block(1, "17:00:00", block_name="Evening")

	def test_share_total_capped_at_100(self):
		self._make_block(1, "12:00:00", share=60, block_name="Lunch")
		with self.assertRaises(frappe.ValidationError):
			self._make_block(2, "17:00:00", share=50, block_name="Evening")

		self._make_block(2, "17:00:00", share=40, block_name="Evening")

	def test_ipc_rejects_block_of_other_department(self):
		block = self._make_block(1, "12:00:00", block_name="Lunch", department=self.other_department)
		item = fx.make_item("BLOCK-IPC-OTHER")
		with self.assertRaises(frappe.ValidationError):
			fx.make_config(
				item.name,
				"PRE_PRODUCED",
				department=self.department,
				production_blocks=[{"production_block": block.name}],
			)

	def test_ipc_removes_duplicate_block_rows(self):
		block = self._make_block(1, "12:00:00", block_name="Lunch")
		item = fx.make_item("BLOCK-IPC-DUP")
		config = fx.make_config(
			item.name,
			"PRE_PRODUCED",
			department=self.department,
			production_blocks=[{"production_block": block.name}, {"production_block": block.name}],
		)
		self.assertEqual([row.production_block for row in config.production_blocks], [block.name])

	def test_patch_moves_minimum_to_batch_size(self):
		legacy_item = fx.make_item("BLOCK-PATCH-LEGACY")
		legacy = fx.make_config(legacy_item.name, "PRE_PRODUCED", department=self.department)
		frappe.db.set_value(IPC, legacy.name, {"minimum_production_qty": 4, "batch_size": 0})

		set_item = fx.make_item("BLOCK-PATCH-SET")
		already_set = fx.make_config(set_item.name, "PRE_PRODUCED", department=self.department)
		frappe.db.set_value(IPC, already_set.name, {"minimum_production_qty": 4, "batch_size": 6})

		patch_module.execute()

		legacy.reload()
		self.assertEqual(flt(legacy.batch_size), 4)
		self.assertEqual(flt(legacy.minimum_production_qty), 0)

		already_set.reload()
		self.assertEqual(flt(already_set.batch_size), 6)
		self.assertEqual(flt(already_set.minimum_production_qty), 4)

		patch_module.execute()
		legacy.reload()
		self.assertEqual(flt(legacy.batch_size), 4)
