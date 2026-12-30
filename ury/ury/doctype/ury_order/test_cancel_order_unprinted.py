"""cancel_order() must work for a table order whose bill was never printed.

cancel_order() submits a draft POS Invoice before cancelling it. The
before_submit hook validate_invoice_print() refuses to submit an unprinted
table order, which made every unprinted dine-in order uncancellable unless the
POS Profile had custom_enable_payment_without_printing. cancel_order() now
marks the submit with doc.flags.ury_cancel_order and the hook skips the print
check for it. The normal submit path (settlement) must still require printing.

cancel_order() also releases the table without committing, so a cancellation
that fails later leaves the table occupied instead of free with an open order.

Mock-based, matching the other cancel_order tests in test_ury_order.py.
"""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.doctype.ury_order.ury_order import _fill_full_payment, cancel_order
from ury.ury.hooks.ury_pos_invoice import validate_invoice_print

ORDER = "ury.ury.doctype.ury_order.ury_order"
HOOK = "ury.ury.hooks.ury_pos_invoice"
PRINT_MANDATORY = "Printing the invoice is mandatory"


def _unprinted_table_invoice():
	doc = MagicMock()
	doc.name = "POS-INV-TABLE-DRAFT"
	doc.branch = "Test Branch"
	doc.restaurant_table = "T1"
	doc.pos_profile = "Test Profile"
	doc.docstatus = 0
	doc.flags = frappe._dict()
	# Run the real print hook during submit, as before_submit does.
	doc.submit.side_effect = lambda: validate_invoice_print(doc, "before_submit")
	return doc


class TestCancelOrderUnprinted(FrappeTestCase):
	@patch(f"{HOOK}.frappe.db.get_value", return_value=0)  # no PWP, invoice_printed = 0
	@patch(f"{ORDER}.release_order_reservations")
	@patch(f"{ORDER}.cancel_kot")
	@patch(f"{ORDER}.release_merge_cluster_tables")
	@patch(f"{ORDER}.frappe.get_doc")
	@patch(f"{ORDER}.frappe.has_permission", return_value=True)
	def test_cancel_unprinted_table_order_does_not_require_print(
		self, _perm, mock_get_doc, mock_release_tables, _cancel_kot, _release_res, _get_value
	):
		doc = _unprinted_table_invoice()
		mock_get_doc.return_value = doc

		cancel_order(doc.name, "guest left")

		doc.submit.assert_called_once()
		doc.cancel.assert_called_once()
		doc.db_set.assert_called_once_with("cancel_reason", "guest left")
		self.assertTrue(doc.flags.ury_cancel_order)
		mock_release_tables.assert_called_once_with("T1", commit=False)

	@patch(f"{ORDER}.cancel_kot", side_effect=frappe.ValidationError("kot failed"))
	@patch(f"{ORDER}.frappe.db.commit")
	@patch(f"{ORDER}.publish_table_occupancy_updates")
	@patch(f"{ORDER}.frappe.get_doc")
	@patch(f"{ORDER}.frappe.has_permission", return_value=True)
	def test_failed_cancel_does_not_commit_table_release(
		self, _perm, mock_get_doc, _publish, mock_commit, _cancel_kot
	):
		"""A step after the table release throws: nothing may be committed,
		so the request rollback restores the table as occupied."""
		doc = _unprinted_table_invoice()
		mock_get_doc.return_value = doc

		with self.assertRaises(frappe.ValidationError):
			cancel_order(doc.name, "guest left")

		mock_commit.assert_not_called()
		doc.submit.assert_not_called()

	@patch(f"{ORDER}.release_order_reservations")
	@patch(f"{ORDER}.cancel_kot")
	@patch(f"{ORDER}.release_merge_cluster_tables")
	@patch(f"{ORDER}.frappe.get_doc")
	@patch(f"{ORDER}.frappe.has_permission", return_value=True)
	def test_cancelled_invoice_is_refused_before_anything_changes(
		self, _perm, mock_get_doc, mock_release_tables, mock_cancel_kot, mock_release_res
	):
		doc = _unprinted_table_invoice()
		doc.docstatus = 2
		mock_get_doc.return_value = doc

		with self.assertRaisesRegex(frappe.ValidationError, "already cancelled"):
			cancel_order(doc.name, "again")

		mock_release_tables.assert_not_called()
		mock_cancel_kot.assert_not_called()
		mock_release_res.assert_not_called()

	@patch(f"{HOOK}.frappe.db.get_value", return_value=0)
	def test_print_still_required_for_normal_submit(self, _get_value):
		doc = _unprinted_table_invoice()
		with self.assertRaises(frappe.ValidationError) as ctx:
			validate_invoice_print(doc, "before_submit")
		self.assertIn(PRINT_MANDATORY, str(ctx.exception))

	@patch(f"{HOOK}.frappe.db.get_value", return_value=0)
	def test_print_check_skipped_only_with_cancel_flag(self, _get_value):
		doc = _unprinted_table_invoice()
		doc.flags.ury_cancel_order = True
		validate_invoice_print(doc, "before_submit")  # must not raise


class TestCancelOrderUnpaid(FrappeTestCase):
	def test_draft_is_recorded_as_fully_paid(self):
		doc = frappe.new_doc("POS Invoice")
		doc.rounded_total = 450
		doc.append("payments", {"mode_of_payment": "Cash", "amount": 100})
		doc.append("payments", {"mode_of_payment": "Card", "amount": 20})

		_fill_full_payment(doc)

		self.assertEqual([(p.mode_of_payment, p.amount) for p in doc.payments], [("Cash", 450)])
