import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api.ury_stock_check import get_available_stock


class TestAvailableStock(FrappeTestCase):
	"""Rows are inserted without validation: only the columns the check reads matter."""

	def setUp(self):
		# Unique names, so rows from another test are never counted.
		key = frappe.generate_hash(length=8)
		self.item, self.warehouse, self.branch = f"ITEM-{key}", f"WH-{key}", f"BR-{key}"
		self.combo = f"COMBO-{key}"
		self.bundle = self.insert("Product Bundle", new_item_code=self.combo)
		self.insert(
			"Product Bundle Item", parent=self.bundle, parenttype="Product Bundle", item_code=self.item, qty=2
		)
		self.insert("Bin", item_code=self.item, warehouse=self.warehouse, actual_qty=20)
		self.open_shift("Counter 1", "2026-09-04 09:00:00")

	def tearDown(self):
		frappe.db.rollback()

	def insert(self, doctype, created=None, **values):
		doc = frappe.get_doc({"doctype": doctype, "name": frappe.generate_hash(length=12), **values})
		doc.db_insert()
		if created:
			frappe.db.set_value(doctype, doc.name, "creation", created, update_modified=False)
		return doc.name

	def open_shift(self, pos_profile, created):
		self.insert("POS Opening Entry", created, branch=self.branch, pos_profile=pos_profile, docstatus=1)

	def sell(self, qty, item=None, warehouse=None, docstatus=1, consolidated_invoice=None, packed=False):
		"""Sell `qty` stock units at 10:00."""
		bill = self.insert(
			"POS Invoice",
			"2026-09-04 10:00:00",
			branch=self.branch,
			docstatus=docstatus,
			consolidated_invoice=consolidated_invoice,
		)
		row = {
			"parent": bill,
			"parenttype": "POS Invoice",
			"warehouse": warehouse or self.warehouse,
			"docstatus": docstatus,
		}
		self.insert("POS Invoice Item", item_code=item or self.item, qty=1, stock_qty=qty, **row)
		if packed:
			self.insert("Packed Item", item_code=self.item, qty=qty * 2, **row)

	def assert_stock(self, available, sold_directly=0, sold_in_bundles=0, branch=None):
		stock = get_available_stock(self.item, self.warehouse, branch or self.branch)
		self.assertEqual(
			(stock["available_qty"], stock["pos_reserved_qty"], stock["pos_bundle_reserved_qty"]),
			(available, sold_directly, sold_in_bundles),
		)
		self.assertEqual(stock["total_reserved_qty"], sold_directly + sold_in_bundles)

	def test_sales_stay_reserved_when_another_counter_opens(self):
		self.sell(5)
		self.sell(2, item=self.combo)
		self.assert_stock(11, sold_directly=5, sold_in_bundles=4)

		self.open_shift("Counter 2", "2026-09-04 11:00:00")
		self.assert_stock(11, sold_directly=5, sold_in_bundles=4)

	def test_sale_is_reserved_in_stock_units(self):
		self.sell(12)
		self.assert_stock(8, sold_directly=12)

	def test_consolidated_bills_are_not_reserved(self):
		self.sell(5, consolidated_invoice="SINV-1")
		self.sell(2, item=self.combo, consolidated_invoice="SINV-1")
		self.assert_stock(20)

	def test_draft_and_cancelled_bills_are_not_reserved(self):
		self.sell(5, docstatus=0)
		self.sell(2, item=self.combo, docstatus=2)
		self.assert_stock(20)

	def test_returned_stock_is_available_again(self):
		self.sell(5)
		self.sell(-2)
		self.assert_stock(17, sold_directly=3)

	def test_other_warehouse_is_not_counted(self):
		self.sell(5, warehouse="WH-OTHER")
		self.sell(2, item=self.combo, warehouse="WH-OTHER")
		self.assert_stock(20)

	def test_sales_count_without_an_open_shift(self):
		self.sell(5)
		self.assert_stock(15, sold_directly=5, branch="BR-NONE")

	def test_bundle_with_packed_items_is_counted_once(self):
		self.sell(2, item=self.combo, packed=True)
		self.assert_stock(16, sold_in_bundles=4)

	def test_disabled_bundle_is_not_counted(self):
		frappe.db.set_value("Product Bundle", self.bundle, "disabled", 1)
		self.sell(2, item=self.combo)
		self.assert_stock(20)
