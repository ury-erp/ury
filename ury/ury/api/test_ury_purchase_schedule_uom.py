# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Purchase schedule row UOM and fallback quantity, on real records."""

import frappe
from frappe.utils import flt, today

from ury.ury.api.test_ury_batch_service import BatchTestCase
from ury.ury.api.ury_purchase_projection import build_projection
from ury.ury.tests import batch_fixtures as fx

BOX = "ZZ Box 3"
CRATE = "ZZ Crate 12"


class TestPurchaseScheduleUom(BatchTestCase):
	def setUp(self):
		super().setUp()
		self.store = fx.warehouse("ZZ Schedule Store")
		for uom in (BOX, CRATE):
			if not frappe.db.exists("UOM", uom):
				frappe.get_doc({"doctype": "UOM", "uom_name": uom}).insert(ignore_permissions=True)
		item = fx.make_item("SCHEDULED")
		item.append("uoms", {"uom": BOX, "conversion_factor": 3})
		item.append("uoms", {"uom": CRATE, "conversion_factor": 12})
		item.purchase_uom = BOX
		item.save(ignore_permissions=True)
		self.item = item.name

	def schedule(self, **row):
		return frappe.get_doc(
			{
				"doctype": "URY Purchase Schedule",
				"schedule_name": "ZZ UOM Schedule",
				"company": fx.company(),
				"branch": fx.BRANCH,
				"warehouse": self.store,
				"schedule_type": "Fixed Days",
				"interval_days": 7,
				"items": [{"item_code": self.item, **row}],
			}
		).insert(ignore_permissions=True)

	def projected(self, **row):
		return build_projection(self.schedule(**row), today())[0]

	def test_blank_uom_takes_the_item_purchase_uom(self):
		self.assertEqual(self.schedule().items[0].uom, BOX)

	def test_blank_uom_takes_stock_uom_without_a_purchase_uom(self):
		frappe.db.set_value("Item", self.item, "purchase_uom", None)
		frappe.clear_document_cache("Item", self.item)
		self.assertEqual(self.schedule().items[0].uom, "Nos")

	def test_row_uom_wins_and_is_bought_whole(self):
		# Fallback 2 Crates = 24 Nos.
		row = self.projected(uom=CRATE, fallback_qty=2)
		self.assertEqual(
			(row["purchase_uom"], flt(row["suggested_qty"]), flt(row["stock_qty_after_rounding"])),
			(CRATE, 2, 24),
		)

	def test_stock_uom_can_be_chosen(self):
		row = self.projected(uom="Nos", fallback_qty=5)
		self.assertEqual((row["purchase_uom"], flt(row["suggested_qty"])), ("Nos", 5))

	def test_uom_without_a_conversion_is_refused(self):
		if not frappe.db.exists("UOM", "ZZ Loose"):
			frappe.get_doc({"doctype": "UOM", "uom_name": "ZZ Loose"}).insert(ignore_permissions=True)
		with self.assertRaisesRegex(frappe.ValidationError, "no conversion"):
			self.schedule(uom="ZZ Loose")

	def test_fallback_is_buffered(self):
		frappe.db.set_value("Item", self.item, "custom_ury_buffer_stock_percent", 20)
		row = self.projected(fallback_qty=10)  # 30 Nos + 6 = 36 Nos = 12 Boxes
		self.assertEqual(flt(row["suggested_qty"]), 12)
