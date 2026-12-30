"""Tests for the validate_pos_close daily-close gate.

The business day starts at the branch's URY Report Settings hour, or at
midnight when none is set.
"""

from __future__ import annotations

import unittest
from datetime import date, datetime
from unittest.mock import patch

from ury.ury_pos.api import validate_pos_close


PROFILE = "Demo Branch POS Profile"


@patch("ury.ury_pos.api.get_business_day_hours")
@patch("ury.ury_pos.api.frappe.utils.now_datetime")
@patch("ury.ury_pos.api.frappe.db.exists")
@patch("ury.ury_pos.api.frappe.db.get_value", return_value=1)
class TestValidatePosClose(unittest.TestCase):
    def assert_overdue_before(self, mock_exists, expected_date):
        mock_exists.assert_called_once_with(
            "POS Opening Entry",
            {
                "posting_date": ["<", expected_date],
                "status": "Open",
                "pos_profile": PROFILE,
                "docstatus": 1,
            },
        )

    def test_disabled_option_always_success(self, mock_get_value, mock_exists, mock_now, mock_hours):
        mock_get_value.return_value = 0

        self.assertEqual(validate_pos_close(PROFILE), "Success")
        mock_exists.assert_not_called()

    def test_before_branch_hour_is_still_the_previous_day(self, mock_get_value, mock_exists, mock_now, mock_hours):
        mock_hours.return_value = 4
        mock_now.return_value = datetime(2026, 9, 8, 3, 59)
        mock_exists.return_value = None

        self.assertEqual(validate_pos_close(PROFILE), "Success")
        self.assert_overdue_before(mock_exists, date(2026, 9, 7))

    def test_from_branch_hour_is_the_new_day(self, mock_get_value, mock_exists, mock_now, mock_hours):
        mock_hours.return_value = 4
        mock_now.return_value = datetime(2026, 9, 8, 4, 0)
        mock_exists.return_value = "POS-OPE-YESTERDAY"

        self.assertEqual(validate_pos_close(PROFILE), "Failed")
        self.assert_overdue_before(mock_exists, date(2026, 9, 8))

    def test_without_branch_hour_the_day_changes_at_midnight(self, mock_get_value, mock_exists, mock_now, mock_hours):
        mock_hours.return_value = 0
        mock_now.return_value = datetime(2026, 9, 8, 0, 30)
        mock_exists.return_value = "POS-OPE-YESTERDAY"

        self.assertEqual(validate_pos_close(PROFILE), "Failed")
        self.assert_overdue_before(mock_exists, date(2026, 9, 8))
