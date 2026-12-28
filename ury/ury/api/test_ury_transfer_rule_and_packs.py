# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Whole purchase packs, and the "Production Stock Transfer Rule" setting.

Real records, same fixtures as ``test_ury_block_transfer_purchase_netting``:
day need 100 of raw, block 1 takes 40 and block 2 takes 60.
"""

import frappe
from frappe.utils import flt

from ury.ury.api.test_ury_block_transfer_purchase_netting import (
	SETTINGS,
	STORE_WAREHOUSE,
	DepartmentBlockCase,
)
from ury.ury.api.ury_production_transfer import (
	execute_store_to_department_transfer,
	generate_transfer_material_request_for_production_plan,
)
from ury.ury.tests import batch_fixtures as fx

PACK = "ZZ Sack 30"
WHOLE_DAY = "Whole Day with First Plan"
TRANSFER = "Material Transfer"


class PackCase(DepartmentBlockCase):
	PURCHASE_MODE = STORE_WAREHOUSE

	def set_pack(self):
		"""1 pack = 30 of raw; the pack UOM is not "Must be Whole Number"."""
		if not frappe.db.exists("UOM", PACK):
			frappe.get_doc({"doctype": "UOM", "uom_name": PACK}).insert(ignore_permissions=True)
		item = frappe.get_doc("Item", self.raw)
		if not any(row.uom == PACK for row in item.uoms):
			item.append("uoms", {"uom": PACK, "conversion_factor": 30})
		item.purchase_uom = PACK
		item.save(ignore_permissions=True)
		self.addCleanup(frappe.db.set_value, "Item", self.raw, "purchase_uom", None)

	def set_rule(self, rule="Per Block", packs=0):
		frappe.db.set_single_value(SETTINGS, "production_stock_transfer_rule", rule)
		frappe.db.set_single_value(SETTINGS, "transfer_in_purchase_uom", packs)

	def rows(self, plan_name, mr_type):
		names = [row.name for row in self.mr_items([plan_name], mr_type, self.raw)]
		return frappe.get_all(
			"Material Request Item",
			filters={"name": ["in", names or [""]]},
			fields=["qty", "uom", "stock_qty"],
		)


class TestWholePurchasePacks(PackCase):
	def test_purchase_rounds_up_to_whole_packs(self):
		self.set_pack()
		self.set_rule()
		# Neither UOM is "Must be Whole Number" (the Kg / Sack case).
		frappe.db.set_value("UOM", "Nos", "must_be_whole_number", 0)
		frappe.clear_document_cache("UOM", "Nos")
		self.addCleanup(frappe.clear_document_cache, "UOM", "Nos")
		plans = self.lock_day()
		row = self.rows(plans[self.block1], "Purchase")[0]
		self.assertEqual((flt(row.qty), row.uom, flt(row.stock_qty)), (4, PACK, 120))


class TestPackTransfers(PackCase):
	def test_option_off_transfers_in_stock_uom(self):
		self.set_pack()
		self.set_rule(packs=0)
		plans = self.lock_day()
		generate_transfer_material_request_for_production_plan(plans[self.block1])
		row = self.rows(plans[self.block1], TRANSFER)[0]
		self.assertEqual(flt(row.stock_qty), 40)
		self.assertNotEqual(row.uom, PACK)

	def test_option_on_transfers_whole_packs(self):
		self.set_pack()
		self.set_rule(packs=1)
		plans = self.lock_day()
		generate_transfer_material_request_for_production_plan(plans[self.block1])
		row = self.rows(plans[self.block1], TRANSFER)[0]
		self.assertEqual((flt(row.qty), row.uom, flt(row.stock_qty)), (2, PACK, 60))


class TestTransferRule(PackCase):
	def test_per_block_raises_no_transfer_at_creation(self):
		self.set_rule()
		plans = self.lock_day()
		self.assertEqual(self.transfer_qty(plans[self.block1]), 0)
		self.assertEqual(self.transfer_qty(plans[self.block2]), 0)

	def test_whole_day_raises_one_transfer_on_the_first_plan(self):
		self.set_rule(WHOLE_DAY)
		plans = self.lock_day()
		self.assertAlmostEqual(self.transfer_qty(plans[self.block1]), 100, places=6)
		self.assertEqual(self.transfer_qty(plans[self.block2]), 0)
		for plan in plans.values():
			result = generate_transfer_material_request_for_production_plan(plan)
			self.assertIsNone(result["material_request"])

	def test_whole_day_with_packs(self):
		self.set_pack()
		self.set_rule(WHOLE_DAY, packs=1)
		plans = self.lock_day()
		row = self.rows(plans[self.block1], TRANSFER)[0]
		self.assertEqual((flt(row.qty), row.uom, flt(row.stock_qty)), (4, PACK, 120))

	def test_later_block_prepare_moves_the_day_transfer(self):
		self.set_pack()
		self.set_rule(WHOLE_DAY, packs=1)
		plans = self.lock_day()
		fx.receive(self.raw, 200, self.store)
		frappe.db.set_value("Production Plan", plans[self.block2], "docstatus", 1)
		result = execute_store_to_department_transfer(plans[self.block2])
		self.assertEqual(len(result["stock_entries"]), 1, result["blockers"])
		moved = frappe.get_all(
			"Stock Entry Detail", filters={"parent": result["stock_entries"][0]}, fields=["transfer_qty"]
		)
		self.assertEqual(flt(sum(row.transfer_qty for row in moved)), 120)

	def test_whole_day_short_store_gives_the_shortage_message(self):
		self.set_rule(WHOLE_DAY)
		plans = self.lock_day()
		fx.receive(self.raw, 60, self.store)  # covers block 2, not the day's transfer
		frappe.db.set_value("Production Plan", plans[self.block2], "docstatus", 1)
		result = execute_store_to_department_transfer(plans[self.block2])
		self.assertEqual(result["stock_entries"], [])
		self.assertEqual(
			[b["message"] for b in result["blockers"] if b["type"] == "store_shortage"],
			[f"Insufficient Store stock for {self.raw}: short by 40 Nos."],
		)
