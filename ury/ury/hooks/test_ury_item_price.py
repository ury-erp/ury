import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, nowdate

from ury.ury.doctype.ury_order.ury_order import price_items_for_invoice
from ury.ury.tests.factories import make_branch, make_item
from ury.ury.utils.menu_price import get_menu_rates


class TestMenuPriceSingleSource(FrappeTestCase):
	def setUp(self):
		self.branch = make_branch().name
		self.item = make_item(standard_rate=0).item_code
		self.menu = self._make_menu(100)
		self.price_list = self.menu.price_list

	def tearDown(self):
		frappe.db.rollback()

	def _make_menu(self, rate):
		return frappe.get_doc(
			{
				"doctype": "URY Menu",
				"name": f"TEST-MENU-{frappe.generate_hash(length=8)}",
				"branch": self.branch,
				"enabled": 1,
				"items": [{"item": self.item, "item_name": self.item, "rate": rate}],
			}
		).insert(ignore_permissions=True)

	def _item_price(self, item=None):
		return frappe.get_doc("Item Price", {"item_code": item or self.item, "price_list": self.price_list})

	def _add_item_price(self, price_list, rate, item=None, **values):
		return frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item or self.item,
				"price_list": price_list,
				"price_list_rate": rate,
				**values,
			}
		).insert(ignore_permissions=True)

	def _other_price_list(self):
		return (
			frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": f"TEST-PL-{frappe.generate_hash(length=8)}",
					"selling": 1,
					"enabled": 1,
					"currency": "INR",
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def _billed(self, price_list=None, item=None):
		item = item or self.item
		lines = price_items_for_invoice(
			[{"item": item, "item_name": item, "qty": 1}],
			price_list or self.price_list,
			None,
			self.branch,
			self.menu.name,
		)
		return lines[0]["rate"]

	def test_bill_uses_the_menu_rate_when_the_item_price_differs(self):
		# ERPNext's "Update existing Price List Rate" writes like this, without validation.
		frappe.db.set_value("Item Price", self._item_price().name, "price_list_rate", 120)
		self.assertEqual(self._billed(), 100)

	def test_bill_uses_the_menu_rate_when_the_item_price_is_missing(self):
		frappe.db.delete("Item Price", {"price_list": self.price_list})
		self.assertEqual(self._billed(), 100)

	def test_price_list_without_a_menu_keeps_its_own_price(self):
		aggregator = self._other_price_list()
		self._add_item_price(aggregator, 140)
		self.assertEqual(self._billed(aggregator), 140)
		self.assertEqual(get_menu_rates([self.item], aggregator), {})

	def test_item_not_on_the_menu_uses_its_item_price(self):
		other = make_item(standard_rate=0).item_code
		self._add_item_price(self.price_list, 35, other)
		self.assertEqual(self._billed(item=other), 35)

	def test_item_not_on_the_menu_is_not_billed_at_a_box_or_future_price(self):
		other = make_item(standard_rate=0, uoms=[{"uom": "Box", "conversion_factor": 10}]).item_code
		self._add_item_price(self.price_list, 90, other, uom="Box")
		self._add_item_price(self.price_list, 80, other, valid_from=add_days(nowdate(), 5))
		with self.assertRaisesRegex(frappe.ValidationError, "No item price found"):
			self._billed(item=other)

	def test_price_list_without_a_menu_prefers_the_general_price(self):
		other = make_item(standard_rate=0, uoms=[{"uom": "Box", "conversion_factor": 10}]).item_code
		aggregator = self._other_price_list()
		self._add_item_price(aggregator, 90, other, uom="Box")
		self.assertEqual(self._billed(aggregator, other), 90)
		self._add_item_price(aggregator, 12, other, valid_from=add_days(nowdate(), -1))
		self.assertEqual(self._billed(aggregator, other), 12)

	def test_editing_the_price_of_a_menu_item_is_refused(self):
		item_price = self._item_price()
		item_price.price_list_rate = 120
		with self.assertRaisesRegex(frappe.ValidationError, self.menu.name):
			item_price.save(ignore_permissions=True)

	def test_edits_that_keep_or_restore_the_menu_rate_are_allowed(self):
		item_price = self._item_price()
		item_price.note = "Reviewed"
		item_price.save(ignore_permissions=True)

		item_price.db_set("price_list_rate", 120)
		item_price.price_list_rate = 100
		item_price.save(ignore_permissions=True)
		self.assertEqual(self._item_price().price_list_rate, 100)

	def test_prices_outside_the_menu_stay_editable(self):
		for item_price in (
			self._add_item_price(self._other_price_list(), 140),
			self._add_item_price(self.price_list, 35, make_item(standard_rate=0).item_code),
		):
			item_price.price_list_rate = 50
			item_price.save(ignore_permissions=True)
			self.assertEqual(item_price.price_list_rate, 50)

	def test_adding_a_missing_price_is_allowed(self):
		# ERPNext does this while an order is saved.
		frappe.db.delete("Item Price", {"price_list": self.price_list})
		self._add_item_price(self.price_list, 300)
		self.assertEqual(self._billed(), 100)

	def test_saving_the_menu_changes_the_price_everywhere(self):
		self.menu.items[0].rate = 130
		self.menu.save(ignore_permissions=True)
		self.assertEqual(self._item_price().price_list_rate, 130)
		self.assertEqual(self._billed(), 130)
