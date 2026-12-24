# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

""""Add Buffer Stock On": the buffer on hand-made purchases."""

import frappe
from erpnext.stock.doctype.material_request.material_request import make_purchase_order
from frappe.utils import add_days, flt, today

from ury.ury.api.test_ury_batch_service import BatchTestCase
from ury.ury.tests import batch_fixtures as fx

SETTINGS = "URY Production Settings"
ALL = "All Purchases"
DEFAULT = "Production and Scheduled Purchases"
BOX = "ZZ Box 3"


class TestBufferOnHandMadePurchases(BatchTestCase):
	def setUp(self):
		super().setUp()
		self.store = fx.warehouse("ZZ Buffer Store")
		self.item = fx.make_item("BUFFERED").name
		frappe.db.set_value("Item", self.item, "custom_ury_buffer_stock_percent", 20)
		self.set_scope(ALL)
		self.supplier = frappe.db.exists("Supplier", "ZZ Buffer Supplier") or frappe.get_doc(
			{"doctype": "Supplier", "supplier_name": "ZZ Buffer Supplier"}
		).insert(ignore_permissions=True).name

	def set_scope(self, scope):
		frappe.db.set_single_value(SETTINGS, "add_buffer_stock_on", scope)

	def request(self, qty=10, mr_type="Purchase", **row):
		doc = frappe.get_doc(
			{
				"doctype": "Material Request",
				"material_request_type": mr_type,
				"company": fx.company(),
				"schedule_date": add_days(today(), 1),
				"items": [{"item_code": self.item, "qty": qty, "warehouse": self.store, **row}],
			}
		)
		if mr_type == "Material Transfer":
			doc.set_from_warehouse = fx.warehouse("ZZ Buffer Source")
		doc.insert(ignore_permissions=True)
		return doc

	def order(self, qty=10, rate=5):
		doc = frappe.get_doc(
			{
				"doctype": "Purchase Order",
				"supplier": self.supplier,
				"company": fx.company(),
				"schedule_date": add_days(today(), 1),
				"items": [{"item_code": self.item, "qty": qty, "rate": rate, "warehouse": self.store}],
			}
		)
		doc.insert(ignore_permissions=True)
		return doc

	def submitted(self, doc):
		doc.submit()
		doc.reload()
		row = doc.items[0]
		return flt(row.qty), flt(row.stock_qty), flt(row.custom_ury_buffer_qty)

	def test_request_gets_the_buffer_on_submit_only(self):
		doc = self.request()
		self.assertEqual(flt(doc.items[0].qty), 10)
		self.assertEqual(self.submitted(doc), (12, 12, 2))
		doc.cancel()

	def test_default_scope_leaves_hand_made_purchases_alone(self):
		self.set_scope(DEFAULT)
		self.assertEqual(self.submitted(self.request()), (10, 10, 0))
		self.assertEqual(self.submitted(self.order()), (10, 10, 0))

	def test_transfer_request_is_untouched(self):
		self.assertEqual(self.submitted(self.request(mr_type="Material Transfer")), (10, 10, 0))

	def test_item_without_percent_is_untouched(self):
		frappe.db.set_value("Item", self.item, "custom_ury_buffer_stock_percent", 0)
		self.assertEqual(self.submitted(self.request()), (10, 10, 0))

	def test_hand_made_order_gets_the_buffer_and_its_amount(self):
		doc = self.order()
		self.assertEqual(self.submitted(doc), (12, 12, 2))
		self.assertEqual((flt(doc.items[0].amount), flt(doc.total)), (60, 60))
		doc.cancel()

	def test_order_from_a_request_is_not_buffered_again(self):
		request = self.request()
		request.submit()
		order = make_purchase_order(request.name)
		order.supplier = self.supplier
		order.schedule_date = add_days(today(), 1)
		order.insert(ignore_permissions=True)
		self.assertEqual(self.submitted(order)[0], 12)

	def test_amended_request_is_not_buffered_again(self):
		doc = self.request()
		doc.submit()
		doc.cancel()
		amended = frappe.copy_doc(doc, ignore_no_copy=True)
		amended.amended_from = doc.name
		amended.docstatus = 0
		amended.insert(ignore_permissions=True)
		self.assertEqual(self.submitted(amended), (12, 12, 2))

	def test_purchase_uom_is_rounded_to_whole_units(self):
		if not frappe.db.exists("UOM", BOX):
			frappe.get_doc({"doctype": "UOM", "uom_name": BOX}).insert(ignore_permissions=True)
		item = frappe.get_doc("Item", self.item)
		item.append("uoms", {"uom": BOX, "conversion_factor": 3})
		item.purchase_uom = BOX
		item.save(ignore_permissions=True)
		doc = self.request(qty=4, uom=BOX, conversion_factor=3)
		# 4 boxes + 20% = 4.8 -> 5 boxes; the buffer is what was added, in stock units.
		self.assertEqual(self.submitted(doc), (5, 15, 3))
