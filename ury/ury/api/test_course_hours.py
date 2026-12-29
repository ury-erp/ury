import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from ury.ury.api.course_hours import get_closed_courses, get_closed_items, is_within_hours
from ury.ury.doctype.ury_order.ury_order import _validate_sync_items_against_menu
from ury.ury_pos.api import resolve_restaurant_menu

MODULE = "ury.ury.api.course_hours"
ORDER = "ury.ury.doctype.ury_order.ury_order"


def _at(hour, minute=0):
	return timedelta(hours=hour, minutes=minute)


class TestIsWithinHours(unittest.TestCase):
	def test_blank_means_always(self):
		self.assertTrue(is_within_hours(None, None, _at(3)))
		self.assertTrue(is_within_hours("", "", _at(3)))

	def test_same_day_window_includes_the_start_only(self):
		self.assertTrue(is_within_hours(_at(7), _at(11), _at(7)))
		self.assertFalse(is_within_hours(_at(7), _at(11), _at(11)))
		self.assertFalse(is_within_hours("07:00:00", "11:00:00", _at(6, 59)))

	def test_window_crossing_midnight(self):
		for now in (_at(22), _at(23, 30), _at(0), _at(1, 59)):
			self.assertTrue(is_within_hours(_at(22), _at(2), now), now)
		for now in (_at(2), _at(12), _at(21, 59)):
			self.assertFalse(is_within_hours(_at(22), _at(2), now), now)

	def test_one_side_and_midnight_as_a_bound(self):
		self.assertTrue(is_within_hours(_at(18), None, _at(23)))
		self.assertFalse(is_within_hours(_at(18), None, _at(1)))
		self.assertFalse(is_within_hours(None, _at(11), _at(12)))
		# Midnight is a value, not a blank.
		self.assertFalse(is_within_hours(_at(0), _at(6), _at(12)))


class TestGetClosedCourses(unittest.TestCase):
	@patch(f"{MODULE}.now_datetime")
	@patch(f"{MODULE}.frappe.get_all")
	def test_no_hours_means_no_work(self, get_all, now):
		self.assertEqual(get_closed_courses([None, ""]), set())
		get_all.assert_not_called()
		get_all.return_value = [frappe._dict(name="Mains", available_from=None, available_to=None)]
		self.assertEqual(get_closed_courses(["Mains", "Mains"]), set())
		get_all.assert_called_once()
		now.assert_not_called()

	@patch(f"{MODULE}.now_datetime", return_value=datetime(2026, 10, 2, 0, 30))
	@patch(f"{MODULE}.frappe.get_all")
	def test_only_courses_outside_their_window_are_closed(self, get_all, _now):
		get_all.return_value = [
			frappe._dict(name="Late", available_from=_at(22), available_to=_at(2)),
			frappe._dict(name="Breakfast", available_from=_at(7), available_to=_at(11)),
		]
		self.assertEqual(get_closed_courses(["Late", "Breakfast"]), {"Breakfast"})


class TestCourseHoursAtTheTill(unittest.TestCase):
	@patch("ury.ury_pos.api.frappe.db.get_value", return_value=None)
	@patch("ury.ury_pos.api.get_closed_courses", return_value={"Breakfast"})
	@patch("ury.ury_pos.api.get_branch_menu", return_value="Menu A")
	@patch("ury.ury_pos.api.frappe.get_all")
	def test_menu_leaves_out_closed_courses(self, get_all, _menu, _closed, _value):
		get_all.return_value = [
			frappe._dict(item="Idli", item_name="Idli", course="Breakfast"),
			frappe._dict(item="Soup", item_name="Soup", course="Starters"),
		]
		items = resolve_restaurant_menu("Branch A")["items"]
		self.assertEqual([item["item"] for item in items], ["Soup"])

	def _validate(self, past_item, qty=2):
		with patch(f"{ORDER}._resolve_menu_for_sync", return_value="Menu A"), patch(
			f"{ORDER}.frappe.get_all", return_value=[SimpleNamespace(item="Idli", course="Breakfast")]
		), patch(f"{ORDER}.frappe.db.get_value", return_value=0), patch(
			f"{ORDER}.get_closed_courses", return_value={"Breakfast"}
		):
			_validate_sync_items_against_menu(
				[{"item": "Idli", "qty": qty}], past_item, "Branch A", order_type="Take Away"
			)

	def test_new_line_outside_hours_is_refused(self):
		with self.assertRaises(frappe.ValidationError) as ctx:
			self._validate([])
		self.assertIn("not served at this time", str(ctx.exception))

	def test_saved_line_outside_hours_is_still_valid(self):
		self._validate([{"item_code": "Idli", "qty": 2}])
		self._validate([{"item_code": "Idli", "qty": 2}], qty=1)

	def test_quantity_increase_outside_hours_is_refused(self):
		with self.assertRaises(frappe.ValidationError) as ctx:
			self._validate([{"item_code": "Idli", "qty": 1}])
		self.assertIn("not served at this time", str(ctx.exception))

	def test_increase_is_counted_across_lines_of_one_item(self):
		self._validate([{"item_code": "Idli", "qty": 1}, {"item_code": "Idli", "qty": 1}])


class TestAggregatorCourseHours(unittest.TestCase):
	@patch(f"{MODULE}.get_closed_courses", return_value={"Breakfast"})
	@patch(f"{MODULE}.get_branch_menu", return_value="Menu A")
	@patch(f"{MODULE}.frappe.get_all")
	def test_course_comes_from_the_branch_menu(self, get_all, _menu, _closed):
		get_all.return_value = [
			frappe._dict(item="Idli", course="Breakfast"),
			frappe._dict(item="Soup", course="Starters"),
		]
		self.assertEqual(get_closed_items("Branch A", ["Idli", "Soup", "Combo"]), {"Idli"})

	def test_new_and_added_lines_outside_hours_are_refused(self):
		for past in ([], [{"item_code": "Idli", "qty": 1}]):
			with patch(f"{ORDER}.get_closed_items", return_value={"Idli"}), patch(
				f"{ORDER}.frappe.db.get_value", return_value=0
			), self.assertRaises(frappe.ValidationError) as ctx:
				_validate_sync_items_against_menu(
					[{"item": "Idli", "qty": 2}], past, "Branch A", order_type="Aggregators"
				)
			self.assertIn("not served at this time", str(ctx.exception))
