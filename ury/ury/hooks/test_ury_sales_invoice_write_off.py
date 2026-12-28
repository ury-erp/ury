"""A short POS payment is written off by ERPNext, using the POS Profile's Write Off
Account and Write Off Limit. URY must not post a second entry for it."""

import unittest
from unittest.mock import MagicMock, patch

import frappe

from ury.hooks import doc_events
from ury.ury.hooks.ury_sales_invoice import journal_entry_cancel

MODULE = "ury.ury.hooks.ury_sales_invoice"


class TestSalesInvoiceWriteOff(unittest.TestCase):
    def test_short_payment_creates_no_journal_entry(self):
        doc = frappe._dict(
            name="SINV-1",
            is_pos=1,
            pos_profile="POS-1",
            debit_to="Debtors - X",
            grand_total=500,
            rounded_total=500,
            paid_amount=497,
        )
        doc.db_set = MagicMock()
        with patch(f"{MODULE}.frappe.db.get_value", return_value="Cash Discount - X"), patch(
            f"{MODULE}.frappe.get_doc"
        ) as get_doc:
            for method in doc_events["Sales Invoice"]["on_submit"]:
                frappe.get_attr(method)(doc)
        get_doc.assert_not_called()

    def test_cancel_reverses_a_journal_entry_posted_by_an_older_version(self):
        doc = frappe._dict(name="SINV-1", cash_discount_journal_entry="JE-1")
        doc.db_set = MagicMock()
        entry = MagicMock(docstatus=1)
        with patch(f"{MODULE}.frappe.get_doc", return_value=entry):
            journal_entry_cancel(doc)
        entry.cancel.assert_called_once()
        doc.db_set.assert_called_once_with("cash_discount_journal_entry", None)
