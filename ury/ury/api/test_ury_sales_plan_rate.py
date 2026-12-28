import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, nowdate

from ury.ury.api import ury_sales_plan_rate as rate_mod
from ury.ury.tests.factories import make_branch, make_item


class _Row(frappe._dict):
	def precision(self, fieldname):
		return 2


class _Doc(frappe._dict):
	def precision(self, fieldname):
		return 2


def _fake_get_all_factory(menu_price_lists):
	"""menu_price_lists: [price_list,...]."""

	def fake_get_all(doctype, filters=None, **kwargs):
		if doctype == "URY Menu":
			return list(menu_price_lists)
		return []

	return fake_get_all


class TestResolveItemRates(unittest.TestCase):
	def _resolve(self, items, menu_pls, prices, active_menu="Main", default_pl="PL-Main"):
		def fake_get_value(doctype, filters, fieldname=None, *a, **k):
			if doctype == "Branch":
				return active_menu
			if doctype == "URY Menu":
				return default_pl
			return None

		def fake_selling_rates(item_codes, price_list):
			return {code: rate for code, rate in prices.get(price_list, {}).items() if code in item_codes}

		with patch.object(frappe, "get_all", _fake_get_all_factory(menu_pls)), patch.object(
			frappe, "db", SimpleNamespace(get_value=fake_get_value)
		), patch.object(rate_mod, "get_selling_rates", side_effect=fake_selling_rates):
			return rate_mod.resolve_item_rates(items, "Branch-1")

	def test_default_menu_price_list_wins(self):
		prices = {"PL-Main": {"A": 100}, "PL-Other": {"A": 90}}
		rates = self._resolve(["A"], ["PL-Main", "PL-Other"], prices)
		self.assertEqual(rates["A"], 100)

	def test_falls_back_to_other_menu_price_list(self):
		prices = {"PL-Main": {}, "PL-Other": {"B": 55}}
		rates = self._resolve(["B"], ["PL-Main", "PL-Other"], prices)
		self.assertEqual(rates["B"], 55)

	def test_unpriced_item_is_zero(self):
		rates = self._resolve(["C"], ["PL-Main"], {"PL-Main": {}})
		self.assertEqual(rates, {"C": 0.0})

	def test_no_branch_menu_returns_zero(self):
		rates = self._resolve(["A"], [], {}, active_menu=None)
		self.assertEqual(rates, {"A": 0.0})

	def test_empty_input(self):
		self.assertEqual(rate_mod.resolve_item_rates([], "Branch-1"), {})


def _flt(value, precision=None):
	# frappe's flt needs a live site for precision rounding; stub it here.
	value = float(value or 0)
	return round(value, precision) if precision is not None else value


class TestCalculateTotals(unittest.TestCase):
	def setUp(self):
		patcher = patch.object(rate_mod, "flt", _flt)
		patcher.start()
		self.addCleanup(patcher.stop)

	def test_amount_and_total(self):
		doc = _Doc(items=[_Row(qty=3, rate=10.5), _Row(qty=0, rate=99), _Row(qty=2, rate=0)])
		rate_mod.calculate_totals(doc)
		self.assertEqual([r.amount for r in doc["items"]], [31.5, 0, 0])
		self.assertEqual(doc.expected_sales_amount, 31.5)

	def test_total_updates_after_row_removed(self):
		doc = _Doc(items=[_Row(qty=1, rate=10), _Row(qty=2, rate=5)])
		rate_mod.calculate_totals(doc)
		self.assertEqual(doc.expected_sales_amount, 20)
		doc["items"].pop()
		rate_mod.calculate_totals(doc)
		self.assertEqual(doc.expected_sales_amount, 10)


class TestResolveItemRatesFromMenu(FrappeTestCase):
	def _make_menu_with_item(self, branch, item_code, rate):
		return frappe.get_doc(
			{
				"doctype": "URY Menu",
				"name": "TEST-MENU-SALESPLAN",
				"branch": branch,
				"enabled": 1,
				"items": [{"item": item_code, "item_name": item_code, "rate": rate}],
			}
		).insert(ignore_permissions=True)

	def tearDown(self):
		frappe.db.rollback()

	def test_menu_rate_beats_hand_added_box_price(self):
		branch = make_branch().name
		item = make_item(standard_rate=100, uoms=[{"uom": "Box", "conversion_factor": 10}])
		menu = self._make_menu_with_item(branch, item.item_code, 100)
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"price_list": menu.price_list,
				"item_code": item.item_code,
				"uom": "Box",
				"price_list_rate": 60,
				"valid_from": add_days(nowdate(), 1),
			}
		).insert(ignore_permissions=True)

		self.assertEqual(rate_mod.resolve_item_rates([item.item_code], branch), {item.item_code: 100.0})

	def test_item_not_on_menu_falls_back_to_item_price(self):
		branch = make_branch().name
		menu_item = make_item(standard_rate=10)
		other = make_item(standard_rate=10)
		menu = self._make_menu_with_item(branch, menu_item.item_code, 10)
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"price_list": menu.price_list,
				"item_code": other.item_code,
				"price_list_rate": 45,
			}
		).insert(ignore_permissions=True)

		self.assertEqual(rate_mod.resolve_item_rates([other.item_code], branch), {other.item_code: 45.0})
