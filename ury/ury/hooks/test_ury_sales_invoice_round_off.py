"""Tests for round_off_journal_entry: a write_off_amount is already posted by
ERPNext, so the cash-discount Journal Entry must only cover the remainder.

Mock-based: no DB writes. frappe.get_doc is patched to capture the JE dict.
"""

import unittest
from unittest.mock import MagicMock, patch

import frappe

from ury.ury.hooks.ury_sales_invoice import round_off_journal_entry


MODULE = "ury.ury.hooks.ury_sales_invoice"


def _doc(rounded_total, paid_amount, write_off_amount):
    doc = frappe._dict(
        {
            "is_pos": 1,
            "rounded_total": rounded_total,
            "paid_amount": paid_amount,
            "write_off_amount": write_off_amount,
            "grand_total": 500,
            "pos_profile": "POS-1",
            "debit_to": "Debtors - X",
            "customer": "CUST-1",
            "cost_center": "Main - X",
            "company": "Company X",
            "posting_date": "2026-12-21",
            "name": "SINV-1",
        }
    )
    doc.db_set = MagicMock()
    return doc


class TestRoundOffJournalEntry(unittest.TestCase):
    def _run(self, doc):
        """Run the hook with DB/doc helpers mocked; return the mocked get_doc."""
        je = MagicMock()
        je.name = "JE-1"
        with patch(f"{MODULE}.frappe.db.get_value", return_value="Cash Discount - X"), \
                patch(f"{MODULE}.frappe.get_doc", return_value=je) as get_doc, \
                patch(f"{MODULE}.frappe.db.savepoint"), \
                patch(f"{MODULE}.frappe.db.rollback"), \
                patch(f"{MODULE}.frappe.log_error"):
            round_off_journal_entry(doc)
        return get_doc

    def test_full_shortfall_written_off_creates_no_journal_entry(self):
        """500 due, 497 paid, 3 written off -> nothing left to post."""
        get_doc = self._run(_doc(500, 497, 3))
        get_doc.assert_not_called()

    def test_shortfall_without_write_off_posts_full_difference(self):
        """500 due, 497 paid, no write-off -> JE for 3 on the cash discount account."""
        get_doc = self._run(_doc(500, 497, 0))
        get_doc.assert_called_once()
        je_dict = get_doc.call_args[0][0]
        self.assertEqual(je_dict["doctype"], "Journal Entry")
        cash_discount_lines = [
            a for a in je_dict["accounts"] if a["account"] == "Cash Discount - X"
        ]
        self.assertEqual(len(cash_discount_lines), 1)
        self.assertEqual(cash_discount_lines[0]["debit_in_account_currency"], 3)

    def test_partial_write_off_posts_only_remainder(self):
        """500 due, 495 paid, 3 written off -> JE for 2 only."""
        get_doc = self._run(_doc(500, 495, 3))
        get_doc.assert_called_once()
        je_dict = get_doc.call_args[0][0]
        cash_discount_lines = [
            a for a in je_dict["accounts"] if a["account"] == "Cash Discount - X"
        ]
        self.assertEqual(len(cash_discount_lines), 1)
        self.assertEqual(cash_discount_lines[0]["debit_in_account_currency"], 2)
        debtor_lines = [a for a in je_dict["accounts"] if a["account"] == "Debtors - X"]
        self.assertEqual(debtor_lines[0]["credit_in_account_currency"], 2)

    def test_change_given_back_after_write_off_creates_no_journal_entry(self):
        """600 due, 600 paid incl. 5 change handed back, 5 written off -> nothing to post."""
        doc = _doc(600, 600, 5)
        doc.change_amount = 5
        get_doc = self._run(doc)
        get_doc.assert_not_called()

    def test_overpaid_by_change_creates_no_journal_entry(self):
        """300 due, 305 tendered, 5 change handed back -> outstanding 0, nothing to post."""
        doc = _doc(300, 305, 0)
        doc.change_amount = 5
        get_doc = self._run(doc)
        get_doc.assert_not_called()

    def test_shortfall_with_zero_change_posts_difference(self):
        """300 due, 297 paid, no change, no write-off -> JE for 3 on the cash discount account."""
        doc = _doc(300, 297, 0)
        doc.change_amount = 0
        get_doc = self._run(doc)
        get_doc.assert_called_once()
        je_dict = get_doc.call_args[0][0]
        cash_discount_lines = [
            a for a in je_dict["accounts"] if a["account"] == "Cash Discount - X"
        ]
        self.assertEqual(len(cash_discount_lines), 1)
        self.assertEqual(cash_discount_lines[0]["debit_in_account_currency"], 3)
