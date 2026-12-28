from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

from ury.ury.api.ury_production_settings import (
	DEFAULT_FORECAST_WEEKS,
	get_dip_downlift_percent,
	get_sales_forecast_weeks,
)


def _settings(rows, week_count=None, dip_downlift_percent=None):
	return frappe.get_doc(
		{
			"doctype": "URY Production Settings",
			"sales_forecast_week_count": week_count,
			"sales_forecast_weeks": [{"weeks_ago": weeks, "weight": weight} for weeks, weight in rows],
			"dip_downlift_percent": dip_downlift_percent,
		}
	)


def _forecast_weeks(rows, week_count=0):
	with (
		patch("ury.ury.api.ury_production_settings.frappe.get_all", return_value=rows),
		patch("ury.ury.api.ury_production_settings.frappe.db.get_single_value", return_value=week_count),
	):
		return get_sales_forecast_weeks()


class TestURYProductionSettingsForecastWeeks(UnitTestCase):
	def test_default_weights_pass(self):
		_settings([(1, 50), (2, 30), (3, 20)]).validate()

	def test_fractional_weights_within_tolerance_pass(self):
		_settings([(1, 33.33), (2, 33.33), (3, 33.34)]).validate()

	def test_empty_table_passes(self):
		_settings([]).validate()

	def test_total_not_100_throws(self):
		with self.assertRaises(frappe.ValidationError) as ctx:
			_settings([(1, 50), (2, 30), (3, 10)]).validate()
		self.assertIn("90", str(ctx.exception))

	def test_duplicate_weeks_ago_throws(self):
		with self.assertRaises(frappe.ValidationError) as ctx:
			_settings([(1, 50), (1, 50)]).validate()
		self.assertIn("more than once", str(ctx.exception))

	def test_weeks_ago_zero_throws(self):
		with self.assertRaises(frappe.ValidationError):
			_settings([(0, 50), (2, 50)]).validate()

	def test_weeks_ago_above_max_throws(self):
		with self.assertRaises(frappe.ValidationError):
			_settings([(13, 50), (2, 50)]).validate()

	def test_zero_weight_throws(self):
		with self.assertRaises(frappe.ValidationError):
			_settings([(1, 0), (2, 100)]).validate()

	def test_negative_weight_throws(self):
		with self.assertRaises(frappe.ValidationError):
			_settings([(1, -10), (2, 110)]).validate()

	def test_week_count_within_rows_passes(self):
		_settings([(1, 50), (2, 30), (3, 20)], week_count=2).validate()

	def test_week_count_above_rows_throws(self):
		with self.assertRaises(frappe.ValidationError) as ctx:
			_settings([(1, 50), (2, 30), (3, 20)], week_count=4).validate()
		self.assertIn("4", str(ctx.exception))

	def test_week_count_above_max_throws(self):
		with self.assertRaises(frappe.ValidationError):
			_settings([(1, 50), (2, 30), (3, 20)], week_count=13).validate()

	def test_week_count_with_empty_table_above_default_throws(self):
		with self.assertRaises(frappe.ValidationError) as ctx:
			_settings([], week_count=4).validate()
		self.assertIn("default weeks", str(ctx.exception))

	def test_week_count_zero_passes(self):
		_settings([(1, 50), (2, 30), (3, 20)], week_count=0).validate()


class TestGetSalesForecastWeeks(UnitTestCase):
	def test_empty_table_returns_default(self):
		self.assertEqual(_forecast_weeks([]), list(DEFAULT_FORECAST_WEEKS))

	def test_rows_are_returned_sorted(self):
		rows = [
			{"weeks_ago": 3, "weight": 20},
			{"weeks_ago": 1, "weight": 50},
			{"weeks_ago": 2, "weight": 30},
		]
		weeks = _forecast_weeks(rows)
		self.assertEqual([weeks_ago for weeks_ago, _ in weeks], [1, 2, 3])
		for (_, actual), expected in zip(weeks, [50.0, 30.0, 20.0]):
			self.assertAlmostEqual(actual, expected)

	def test_zero_weight_rows_are_skipped(self):
		rows = [
			{"weeks_ago": 1, "weight": 0},
			{"weeks_ago": 2, "weight": 100},
		]
		self.assertEqual(_forecast_weeks(rows), [(2, 100.0)])

	def test_week_count_one_keeps_only_most_recent_week(self):
		rows = [
			{"weeks_ago": 1, "weight": 50},
			{"weeks_ago": 2, "weight": 30},
			{"weeks_ago": 3, "weight": 20},
		]
		self.assertEqual(_forecast_weeks(rows, week_count=1), [(1, 100.0)])

	def test_week_count_two_scales_remaining_weights(self):
		rows = [
			{"weeks_ago": 1, "weight": 50},
			{"weeks_ago": 2, "weight": 30},
			{"weeks_ago": 3, "weight": 20},
		]
		weeks = _forecast_weeks(rows, week_count=2)
		self.assertEqual([weeks_ago for weeks_ago, _ in weeks], [1, 2])
		self.assertAlmostEqual(weeks[0][1], 62.5)
		self.assertAlmostEqual(weeks[1][1], 37.5)

	def test_week_count_zero_uses_all_rows(self):
		rows = [
			{"weeks_ago": 1, "weight": 50},
			{"weeks_ago": 2, "weight": 30},
			{"weeks_ago": 3, "weight": 20},
		]
		weeks = _forecast_weeks(rows, week_count=0)
		self.assertEqual([weeks_ago for weeks_ago, _ in weeks], [1, 2, 3])
		for (_, actual), expected in zip(weeks, [50.0, 30.0, 20.0]):
			self.assertAlmostEqual(actual, expected)

	def test_week_count_two_with_empty_table_scales_default(self):
		weeks = _forecast_weeks([], week_count=2)
		self.assertEqual([weeks_ago for weeks_ago, _ in weeks], [1, 2])
		self.assertAlmostEqual(weeks[0][1], 62.5)
		self.assertAlmostEqual(weeks[1][1], 37.5)


class TestURYProductionSettingsDipDownlift(UnitTestCase):
	def test_negative_percent_throws(self):
		with self.assertRaises(frappe.ValidationError):
			_settings([], dip_downlift_percent=-1).validate_dip_downlift_percent()

	def test_percent_above_max_throws(self):
		with self.assertRaises(frappe.ValidationError):
			_settings([], dip_downlift_percent=91).validate_dip_downlift_percent()

	def test_bounds_pass(self):
		_settings([], dip_downlift_percent=0).validate_dip_downlift_percent()
		_settings([], dip_downlift_percent=20).validate_dip_downlift_percent()
		_settings([], dip_downlift_percent=90).validate_dip_downlift_percent()

	def test_unset_passes(self):
		_settings([], dip_downlift_percent=None).validate_dip_downlift_percent()

	def test_getter_returns_default_when_unset(self):
		with patch("ury.ury.api.ury_production_settings.frappe.db.get_singles_dict", return_value={}):
			self.assertEqual(get_dip_downlift_percent(), 20.0)

	def test_getter_returns_configured_value(self):
		with patch("ury.ury.api.ury_production_settings.frappe.db.get_singles_dict", return_value={"dip_downlift_percent": "35"}):
			self.assertEqual(get_dip_downlift_percent(), 35.0)

	def test_getter_clamps_above_max(self):
		with patch("ury.ury.api.ury_production_settings.frappe.db.get_singles_dict", return_value={"dip_downlift_percent": "150"}):
			self.assertEqual(get_dip_downlift_percent(), 90.0)

	def test_getter_stored_zero_means_no_reduction(self):
		with patch("ury.ury.api.ury_production_settings.frappe.db.get_singles_dict", return_value={"dip_downlift_percent": "0"}):
			self.assertEqual(get_dip_downlift_percent(), 0.0)

	def test_getter_empty_string_returns_default(self):
		with patch("ury.ury.api.ury_production_settings.frappe.db.get_singles_dict", return_value={"dip_downlift_percent": ""}):
			self.assertEqual(get_dip_downlift_percent(), 20.0)

	def test_getter_clamps_below_zero(self):
		with patch("ury.ury.api.ury_production_settings.frappe.db.get_singles_dict", return_value={"dip_downlift_percent": "-5"}):
			self.assertEqual(get_dip_downlift_percent(), 0.0)


class TestSetDefaultDipDownlift(UnitTestCase):
	_MODULE = "ury.patches.v3_58.set_default_dip_downlift_percent"

	def _run(self, stored):
		from ury.patches.v3_58.set_default_dip_downlift_percent import execute

		with (
			patch(f"{self._MODULE}.frappe.reload_doc") as reload_doc,
			patch("ury.ury.api.ury_production_settings.frappe.db.get_singles_dict", return_value=stored),
			patch(f"{self._MODULE}.frappe.db.set_single_value") as set_single_value,
		):
			execute()
		return reload_doc, set_single_value

	def test_unset_value_gets_default(self):
		_, set_single_value = self._run({})
		set_single_value.assert_called_once_with("URY Production Settings", "dip_downlift_percent", 20)

	def test_configured_value_is_kept(self):
		_, set_single_value = self._run({"dip_downlift_percent": "35"})
		set_single_value.assert_not_called()

	def test_empty_string_gets_default(self):
		_, set_single_value = self._run({"dip_downlift_percent": ""})
		set_single_value.assert_called_once_with("URY Production Settings", "dip_downlift_percent", 20)

	def test_zero_is_kept_as_deliberate_no_reduction(self):
		_, set_single_value = self._run({"dip_downlift_percent": "0"})
		set_single_value.assert_not_called()
