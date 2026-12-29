from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.hooks import ury_pos_closing_entry as closing


class TestClosingWithUnpaidBills(FrappeTestCase):
	def validate(self, block, unpaid):
		profile = frappe._dict(custom_block_closing_with_unpaid_bills=block)
		doc = frappe._dict(pos_profile="Till", period_start_date="2026-01-01 09:00:00", period_end_date="2026-01-01 22:00:00")
		with patch("frappe.get_doc", return_value=profile), patch.object(closing, "count_unpaid_bills", return_value=unpaid):
			closing.validate_ported_checks(doc, "validate")

	def test_blocks_unpaid_bills_only_when_the_profile_asks(self):
		self.assertRaisesRegex(frappe.ValidationError, "Unpaid bills: 2", self.validate, 1, 2)
		self.validate(0, 2)
		self.validate(1, 0)

	def test_counts_drafts_of_this_till_since_the_shift_started(self):
		with patch("frappe.db.count", return_value=3) as count, patch.object(closing, "_validate_checklist_branch") as branch:
			self.assertEqual(closing.get_unpaid_bill_count("Till", "2026-01-01 09:00:00"), 3)
		branch.assert_called_once_with("Till")
		count.assert_called_once_with(
			"POS Invoice", {"pos_profile": "Till", "docstatus": 0, "creation": (">=", "2026-01-01 09:00:00")}
		)
