from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

MODULE = "ury.ury.doctype.ury_sales_event.ury_sales_event"


def _make(**overrides):
	values = {
		"doctype": "URY Sales Event",
		"branch": "Main",
		"event_type": "Festival",
		"from_date": "2026-12-10",
	}
	values.update(overrides)
	return frappe.get_doc(values)


class TestURYSalesEvent(UnitTestCase):
	def test_to_date_defaults_to_from_date(self):
		doc = _make()
		with patch(f"{MODULE}.frappe.get_all", return_value=[]):
			doc.validate()
		self.assertEqual(str(doc.to_date), "2026-12-10")

	def test_to_date_before_from_date_is_rejected(self):
		doc = _make(to_date="2026-12-09")
		with patch(f"{MODULE}.frappe.get_all", return_value=[]):
			self.assertRaises(frappe.ValidationError, doc.validate)

	def test_adjustment_out_of_range_is_rejected(self):
		for value in (-91, 201):
			doc = _make(forecast_adjustment_percent=value)
			with self.subTest(value=value), patch(f"{MODULE}.frappe.get_all", return_value=[]):
				self.assertRaises(frappe.ValidationError, doc.validate)

	def test_adjustment_given_as_string_is_validated(self):
		for value, ok in (("-20", True), ("", True), ("-91", False), ("250", False)):
			doc = _make(forecast_adjustment_percent=value)
			with self.subTest(value=value), patch(f"{MODULE}.frappe.get_all", return_value=[]):
				if ok:
					doc.validate()
				else:
					self.assertRaises(frappe.ValidationError, doc.validate)

	def test_adjustment_boundaries_and_none_are_accepted(self):
		for value in (-90, 200, None):
			doc = _make(forecast_adjustment_percent=value)
			with self.subTest(value=value), patch(f"{MODULE}.frappe.get_all", return_value=[]):
				doc.validate()

	def test_overlap_warns_without_throwing(self):
		doc = _make(to_date="2026-12-12")
		with (
			patch(f"{MODULE}.frappe.get_all", return_value=["SE-2026-00001"]),
			patch(f"{MODULE}.frappe.msgprint") as msgprint,
		):
			doc.validate()
		msgprint.assert_called_once()
		self.assertEqual(msgprint.call_args.kwargs.get("indicator"), "orange")

	def test_no_overlap_does_not_warn(self):
		doc = _make()
		with (
			patch(f"{MODULE}.frappe.get_all", return_value=[]),
			patch(f"{MODULE}.frappe.msgprint") as msgprint,
		):
			doc.validate()
		msgprint.assert_not_called()

	def test_before_insert_flags_past_event(self):
		doc = _make(from_date="2026-12-10", to_date="2026-12-11")
		with patch(f"{MODULE}.today", return_value="2026-12-21"):
			doc.before_insert()
		self.assertEqual(doc.recorded_after_event, 1)

	def test_before_insert_leaves_future_event_unflagged(self):
		doc = _make(from_date="2027-01-05", to_date="2027-01-06")
		with patch(f"{MODULE}.today", return_value="2026-12-21"):
			doc.before_insert()
		self.assertEqual(doc.recorded_after_event, 0)

	def test_dip_with_positive_adjustment_is_rejected(self):
		doc = _make(event_type="Expected Low Sales (Dip)", forecast_adjustment_percent=10)
		with patch(f"{MODULE}.frappe.get_all", return_value=[]):
			self.assertRaises(frappe.ValidationError, doc.validate)

	def test_dip_with_negative_or_zero_adjustment_is_accepted(self):
		for value in (-20, 0):
			doc = _make(event_type="Expected Low Sales (Dip)", forecast_adjustment_percent=value)
			with self.subTest(value=value), patch(f"{MODULE}.frappe.get_all", return_value=[]):
				doc.validate()

	def test_non_dip_with_positive_adjustment_is_accepted(self):
		doc = _make(event_type="Planned Promotion", forecast_adjustment_percent=10)
		with patch(f"{MODULE}.frappe.get_all", return_value=[]):
			doc.validate()
