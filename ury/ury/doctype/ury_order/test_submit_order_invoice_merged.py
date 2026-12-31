# Copyright (c) 2023, Tridz Technologies Pvt. Ltd. and contributors
# See license.txt

"""submit_order_invoice() must not re-sync merged bill payments on submit.

make_invoice() already splits the payments between a merged POS Invoice and its
target (custom_merged_pos_invoice) when the draft is saved. submit_order_invoice()
reloads the draft, so the in-memory flag is lost; without it sync_merged_invoice
rewrites the target's payments to its full total. The flag is set on the reloaded
doc before submit, and only for merged bills.

Mock-based, unittest.TestCase, no database writes.
"""

import unittest
from unittest.mock import MagicMock, patch

import frappe

from ury.ury.doctype.ury_order.ury_order import submit_order_invoice

ORDER = "ury.ury.doctype.ury_order.ury_order"


def _draft_invoice(merged_to=""):
	doc = MagicMock()
	doc.name = "POS-INV-A"
	doc.docstatus = 0
	doc.custom_merged_pos_invoice = merged_to
	doc.flags = frappe._dict()
	return doc


@patch(f"{ORDER}.require_own_branch", lambda doc: None)
class TestSubmitOrderInvoiceMerged(unittest.TestCase):
	@patch(f"{ORDER}._submit_and_release_tables")
	@patch(f"{ORDER}.frappe.get_doc")
	def test_merged_draft_sets_ignore_payment_sync(self, mock_get_doc, mock_submit):
		doc = _draft_invoice(merged_to="POS-INV-B")
		mock_get_doc.return_value = doc

		result = submit_order_invoice(doc.name)

		self.assertTrue(doc.flags.ignore_payment_sync)
		mock_submit.assert_called_once_with(doc)
		self.assertEqual(result, {"name": "POS-INV-A", "status": "Submitted"})

	@patch(f"{ORDER}._submit_and_release_tables")
	@patch(f"{ORDER}.frappe.get_doc")
	def test_unmerged_draft_does_not_set_ignore_payment_sync(self, mock_get_doc, mock_submit):
		doc = _draft_invoice(merged_to="")
		mock_get_doc.return_value = doc

		submit_order_invoice(doc.name)

		self.assertNotIn("ignore_payment_sync", doc.flags)
		mock_submit.assert_called_once_with(doc)

	@patch(f"{ORDER}._submit_and_release_tables")
	@patch(f"{ORDER}.frappe.get_doc")
	def test_already_submitted_returns_without_submitting(self, mock_get_doc, mock_submit):
		doc = _draft_invoice(merged_to="POS-INV-B")
		doc.docstatus = 1
		mock_get_doc.return_value = doc

		result = submit_order_invoice(doc.name)

		self.assertEqual(result, {"name": "POS-INV-A", "status": "Submitted"})
		mock_submit.assert_not_called()
		self.assertNotIn("ignore_payment_sync", doc.flags)
