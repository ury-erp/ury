# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Unit tests for Item Buffer Stock % validation and the max-percent accessor.

Mocked only; no dependency on the new DB columns.
"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api import ury_production_settings as settings
from ury.ury.api.ury_buffer_stock import compute_buffer_qty, get_item_buffer_percents
from ury.ury.hooks.ury_item import validate_buffer_stock_percent

ACCESSOR = "ury.ury.api.ury_production_settings.get_max_buffer_stock_percent"


class TestValidateBufferStockPercent(FrappeTestCase):
	def _check(self, value, maximum=100):
		with patch(ACCESSOR, return_value=maximum):
			validate_buffer_stock_percent(frappe._dict(custom_ury_buffer_stock_percent=value))

	def test_within_range_passes(self):
		self._check(0)
		self._check(10)
		self._check(100)
		self._check(25.5, maximum=30)

	def test_unset_is_zero(self):
		self._check(None)
		validate_buffer_stock_percent(frappe._dict())

	def test_negative_throws(self):
		with self.assertRaises(frappe.ValidationError):
			self._check(-1)

	def test_above_max_throws(self):
		with self.assertRaises(frappe.ValidationError):
			self._check(30.01, maximum=30)
		with self.assertRaises(frappe.ValidationError):
			self._check(101)


class TestMaxBufferStockAccessor(FrappeTestCase):
	def _get(self, stored):
		with patch.object(frappe.db, "get_single_value", return_value=stored):
			return settings.get_max_buffer_stock_percent()

	def test_default_when_unset(self):
		self.assertEqual(self._get(None), 100)

	def test_configured_value(self):
		self.assertEqual(self._get(40), 40)

	def test_zero_means_unset(self):
		# Frappe reads a never-saved Percent single as 0.0, not None.
		self.assertEqual(self._get(0), 100)
		self.assertEqual(self._get(0.0), 100)


class TestComputeBufferQty(FrappeTestCase):
	def test_percent_of_base_demand(self):
		self.assertEqual(compute_buffer_qty(20, 10), 2.0)
		self.assertAlmostEqual(compute_buffer_qty(7.5, 12.5), 0.9375)

	def test_zero_or_negative_inputs_give_zero(self):
		self.assertEqual(compute_buffer_qty(20, 0), 0.0)
		self.assertEqual(compute_buffer_qty(20, None), 0.0)
		self.assertEqual(compute_buffer_qty(20, -5), 0.0)
		self.assertEqual(compute_buffer_qty(0, 10), 0.0)
		self.assertEqual(compute_buffer_qty(-3, 10), 0.0)
		self.assertEqual(compute_buffer_qty(None, 10), 0.0)


class TestGetItemBufferPercents(FrappeTestCase):
	def test_empty_input_runs_no_query(self):
		with patch("ury.ury.api.ury_buffer_stock.frappe.get_all") as get_all:
			self.assertEqual(get_item_buffer_percents([]), {})
			self.assertEqual(get_item_buffer_percents(None), {})
		get_all.assert_not_called()

	def test_one_batched_query_and_zero_values_skipped(self):
		rows = [
			{"name": "RICE", "custom_ury_buffer_stock_percent": 10.0},
			{"name": "SALT", "custom_ury_buffer_stock_percent": 0},
			{"name": "OIL", "custom_ury_buffer_stock_percent": None},
		]
		with patch("ury.ury.api.ury_buffer_stock.frappe.get_all", return_value=rows) as get_all:
			result = get_item_buffer_percents({"RICE", "SALT", "OIL"})
		self.assertEqual(result, {"RICE": 10.0})
		get_all.assert_called_once()
