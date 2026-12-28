from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.class_overrides.pos_invoice import (
	CustomPOSInvoice,
	ProductBundleStockValidationError,
	get_bundle_component_warehouse,
	set_packed_item_warehouses,
)

RESOLVER = "ury.ury.doctype.ury_order.ury_order._department_warehouse_for_item"
WAREHOUSES = {
	"FG-LATTE": "Bar - T",
	"FG-BROWNIE": "Pastry - T",
	"FG-TOASTIE": "Hot Kitchen - T",
}


def _resolve(item_code, branch, company):
	return WAREHOUSES.get(item_code)


class TestBundleComponentWarehouse(FrappeTestCase):
	def test_resolves_each_component_to_its_own_warehouse(self):
		with patch(RESOLVER, side_effect=_resolve):
			self.assertEqual(get_bundle_component_warehouse("FG-LATTE", "Hot Kitchen - T", "B", "C"), "Bar - T")
			self.assertEqual(
				get_bundle_component_warehouse("FG-BROWNIE", "Hot Kitchen - T", "B", "C"), "Pastry - T"
			)

	def test_falls_back_to_row_warehouse_when_unresolved(self):
		with patch(RESOLVER, side_effect=_resolve):
			self.assertEqual(
				get_bundle_component_warehouse("UNCONFIGURED", "Hot Kitchen - T", "B", "C"), "Hot Kitchen - T"
			)

	def test_falls_back_without_branch(self):
		with patch(RESOLVER, side_effect=_resolve) as resolver:
			self.assertEqual(get_bundle_component_warehouse("FG-LATTE", "Hot Kitchen - T", None, "C"), "Hot Kitchen - T")
			resolver.assert_not_called()


class TestBundleStockValidation(FrappeTestCase):
	def setUp(self):
		self.invoice = CustomPOSInvoice({"doctype": "POS Invoice", "company": "C"})
		self.row = frappe._dict(item_code="FG-BUNDLE", warehouse="Hot Kitchen - T", stock_qty=2, idx=1)
		self.components = [
			frappe._dict(item_code="FG-LATTE", qty=1),
			frappe._dict(item_code="FG-BROWNIE", qty=1),
			frappe._dict(item_code="FG-TOASTIE", qty=1),
		]

	def test_required_qty_is_keyed_by_component_warehouse(self):
		with patch(RESOLVER, side_effect=_resolve):
			required = self.invoice._get_required_stock_qty(
				[self.row], {"FG-BUNDLE": self.components}, "B"
			)
		self.assertEqual(
			dict(required),
			{
				("FG-LATTE", "Bar - T"): 2,
				("FG-BROWNIE", "Pastry - T"): 2,
				("FG-TOASTIE", "Hot Kitchen - T"): 2,
			},
		)

	def test_non_bundle_row_keeps_row_warehouse(self):
		row = frappe._dict(item_code="FG-PLAIN", warehouse="Stores - T", stock_qty=3)
		required = self.invoice._get_required_stock_qty([row], {}, "B")
		self.assertEqual(dict(required), {("FG-PLAIN", "Stores - T"): 3})

	def test_passes_when_each_component_is_stocked_in_its_own_warehouse(self):
		with patch(RESOLVER, side_effect=_resolve):
			required = self.invoice._get_required_stock_qty([self.row], {"FG-BUNDLE": self.components}, "B")
			available = {key: 10 for key in required}
			self.invoice.validate_bundle_stock(self.row, self.components, required, available, set(required), "B")

	def test_reports_only_the_short_component_with_its_warehouse(self):
		with patch(RESOLVER, side_effect=_resolve):
			required = self.invoice._get_required_stock_qty([self.row], {"FG-BUNDLE": self.components}, "B")
			available = {key: 10 for key in required}
			available[("FG-TOASTIE", "Hot Kitchen - T")] = 0

			with self.assertRaises(ProductBundleStockValidationError) as ctx:
				self.invoice.validate_bundle_stock(
					self.row, self.components, required, available, set(required), "B"
				)

		message = str(ctx.exception)
		self.assertIn("FG-TOASTIE", message)
		self.assertIn("Hot Kitchen - T", message)
		self.assertNotIn("FG-LATTE", message)
		self.assertNotIn("FG-BROWNIE", message)


class TestSetPackedItemWarehouses(FrappeTestCase):
	def _doc(self):
		return frappe._dict(
			branch="B",
			company="C",
			pos_profile=None,
			items=[frappe._dict(name="row1", item_code="FG-BUNDLE", warehouse="Hot Kitchen - T")],
			packed_items=[
				frappe._dict(parent_detail_docname="row1", item_code=code, warehouse="Hot Kitchen - T")
				for code in ("FG-LATTE", "FG-BROWNIE", "FG-TOASTIE", "UNCONFIGURED")
			],
		)

	def test_packed_items_move_to_component_warehouses(self):
		doc = self._doc()
		with patch(RESOLVER, side_effect=_resolve):
			set_packed_item_warehouses(doc)

		self.assertEqual(
			{p.item_code: p.warehouse for p in doc.packed_items},
			{
				"FG-LATTE": "Bar - T",
				"FG-BROWNIE": "Pastry - T",
				"FG-TOASTIE": "Hot Kitchen - T",
				"UNCONFIGURED": "Hot Kitchen - T",
			},
		)

	def test_noop_without_branch_or_packed_items(self):
		doc = self._doc()
		doc.branch = None
		with patch(RESOLVER, side_effect=_resolve) as resolver:
			set_packed_item_warehouses(doc)
			resolver.assert_not_called()

		doc = self._doc()
		doc.packed_items = []
		with patch(RESOLVER, side_effect=_resolve) as resolver:
			set_packed_item_warehouses(doc)
			resolver.assert_not_called()


class TestStockSoldInBundles(FrappeTestCase):
	"""5 in stock, and a bundle holding 2. Rows are inserted without validation."""

	def setUp(self):
		frappe.set_user("Administrator")
		# Unique names, so rows from another test are never counted.
		key = frappe.generate_hash(length=8)
		self.item, self.bundle = f"ITEM-{key}", f"BUNDLE-{key}"
		self.warehouse, self.branch = f"WH-{key}", f"BR-{key}"
		self.insert("Item", name=self.item, item_code=self.item, is_stock_item=1)
		self.insert("Item", name=self.bundle, item_code=self.bundle, is_stock_item=0)
		self.insert("Product Bundle", name=self.bundle, new_item_code=self.bundle)
		self.insert(
			"Product Bundle Item",
			parent=self.bundle,
			parenttype="Product Bundle",
			parentfield="items",
			item_code=self.item,
			qty=2,
		)
		self.insert("Bin", item_code=self.item, warehouse=self.warehouse, actual_qty=5)
		self.allow_negative_stock(0)

	def tearDown(self):
		frappe.db.rollback()
		frappe.clear_document_cache("Stock Settings", "Stock Settings")

	def insert(self, doctype, **values):
		doc = frappe.get_doc({"doctype": doctype, "name": frappe.generate_hash(length=12), **values})
		doc.db_insert()
		return doc.name

	def allow_negative_stock(self, value):
		frappe.db.set_single_value("Stock Settings", "allow_negative_stock", value)
		frappe.clear_document_cache("Stock Settings", "Stock Settings")

	def always_available(self, item):
		self.insert(
			"URY Item Production Configuration",
			item=item,
			branch=self.branch,
			availability_mode="Always Available",
			active=1,
		)

	def sell(self, item, qty, packed=False):
		"""Store a bill submitted earlier in the shift."""
		bill = self.insert("POS Invoice", branch=self.branch, docstatus=1)
		row = {"parent": bill, "parenttype": "POS Invoice", "warehouse": self.warehouse, "docstatus": 1}
		self.insert("POS Invoice Item", item_code=item, qty=qty, stock_qty=qty, **row)
		if packed:
			self.insert("Packed Item", item_code=self.item, qty=qty * 2, **row)

	def submit(self, item, qty, **values):
		"""Run the stock check of a bill being submitted."""
		CustomPOSInvoice(
			{
				"doctype": "POS Invoice",
				"docstatus": 1,
				"branch": self.branch,
				"items": [{"item_code": item, "warehouse": self.warehouse, "qty": qty, "stock_qty": qty, "idx": 1}],
				**values,
			}
		).validate_stock_availablility()

	def assert_refused(self, item, qty):
		with self.assertRaises(frappe.ValidationError) as ctx:
			self.submit(item, qty)
		self.assertIn(self.item, str(ctx.exception))

	def check_bundles_sold_earlier(self):
		self.submit(self.bundle, 2)
		self.assert_refused(self.bundle, 3)

		self.sell(self.bundle, 2)
		self.assert_refused(self.bundle, 1)
		self.assert_refused(self.item, 2)
		self.submit(self.item, 1)

	def test_bundles_sold_earlier_use_up_stock(self):
		self.check_bundles_sold_earlier()

	def test_bundles_sold_earlier_use_up_stock_without_batched_check(self):
		with patch("ury.ury.class_overrides.pos_invoice.HAS_BATCHED_STOCK_CHECK", False):
			self.check_bundles_sold_earlier()

	def test_items_sold_earlier_use_up_stock(self):
		self.sell(self.item, 4)
		self.assert_refused(self.item, 2)
		self.assert_refused(self.bundle, 1)
		self.submit(self.item, 1)

	def test_bundle_with_packed_items_is_counted_once(self):
		self.sell(self.bundle, 1, packed=True)
		self.submit(self.bundle, 1)
		self.submit(self.item, 3)
		self.assert_refused(self.item, 4)

	def test_returned_bundle_is_available_again(self):
		self.sell(self.bundle, 2)
		self.sell(self.bundle, -1)
		self.submit(self.item, 3)
		self.assert_refused(self.item, 4)

	def test_return_is_not_checked(self):
		self.sell(self.bundle, 2)
		self.submit(self.bundle, -2, is_return=1)

	def test_negative_stock_allowed_is_not_checked(self):
		self.sell(self.bundle, 2)
		self.allow_negative_stock(1)
		self.submit(self.bundle, 5)
		self.submit(self.item, 5)

	def test_negative_stock_allowed_on_item_is_not_checked(self):
		frappe.db.set_value("Item", self.item, "allow_negative_stock", 1)
		self.sell(self.bundle, 2)
		self.submit(self.bundle, 5)
		self.submit(self.item, 5)

	def test_always_available_item_is_not_checked(self):
		self.always_available(self.item)
		self.sell(self.bundle, 2)
		self.submit(self.bundle, 5)
		self.submit(self.item, 5)

	def test_always_available_bundle_is_not_checked_but_uses_up_stock(self):
		self.always_available(self.bundle)
		self.sell(self.bundle, 2)
		self.submit(self.bundle, 5)
		self.assert_refused(self.item, 2)
