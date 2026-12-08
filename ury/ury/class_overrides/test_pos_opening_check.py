from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, today

from ury.ury.class_overrides.pos_invoice import CustomPOSInvoice

PROFILE = "_Test Outdated Opening Profile"


def _opening(name, start_date):
	return frappe._dict(name=name, period_start_date=start_date)


class TestOptionalOutdatedOpeningCheck(FrappeTestCase):
	def _validate(self, flag, opening_entries):
		profile = frappe._dict(validate_outdated_pos_opening=flag)
		invoice = CustomPOSInvoice({"doctype": "POS Invoice", "pos_profile": PROFILE})
		with (
			patch("frappe.get_cached_doc", return_value=profile),
			patch("frappe.get_all", return_value=opening_entries),
		):
			invoice.validate_pos_opening_entry()

	def assertBlocks(self, message, flag, opening_entries):
		with self.assertRaisesRegex(frappe.ValidationError, message):
			self._validate(flag, opening_entries)

	def test_flag_on_blocks_outdated_entry(self):
		self.assertBlocks("is outdated", 1, [_opening("OPE-1", add_days(today(), -1))])

	def test_flag_on_allows_todays_entry(self):
		self._validate(1, [_opening("OPE-1", today())])

	def test_flag_off_allows_outdated_entry(self):
		self._validate(0, [_opening("OPE-1", add_days(today(), -1))])

	def test_flag_unset_allows_outdated_entry(self):
		self._validate(None, [_opening("OPE-1", add_days(today(), -2))])

	def test_flag_off_still_blocks_missing_entry(self):
		self.assertBlocks("No open POS Opening Entry", 0, [])

	def test_flag_unset_still_blocks_multiple_entries(self):
		self.assertBlocks(
			"multiple open POS Opening Entries",
			None,
			[_opening("OPE-1", today()), _opening("OPE-2", today())],
		)
