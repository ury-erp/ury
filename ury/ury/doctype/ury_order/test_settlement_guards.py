# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# See license.txt

"""Server settlement rules: billing role, no discount on merged bills, and an
all-or-nothing merged settlement.

Mock-based, unittest.TestCase, no database writes.
"""

import unittest
from unittest.mock import MagicMock, patch

import frappe

from ury.ury.doctype.ury_order.ury_order import (
	_enforce_billing_role,
	_refuse_non_cash_over_payment,
	make_invoice,
	submit_order_invoice,
)
from ury.ury.hooks.ury_pos_invoice import sync_merged_invoice

ORDER = "ury.ury.doctype.ury_order.ury_order"
HOOKS = "ury.ury.hooks.ury_pos_invoice"


class TestEnforceBillingRole(unittest.TestCase):
	def _enforce(self, allowed, roles, user="cashier@example.com"):
		rows = [frappe._dict(role=role) for role in allowed]
		with patch(f"{ORDER}.frappe.get_all", return_value=rows), patch(
			f"{ORDER}.frappe.get_roles", return_value=roles
		), patch(f"{ORDER}.frappe.session", MagicMock(user=user)):
			_enforce_billing_role("Test Profile")

	def test_billing_role_is_allowed(self):
		self._enforce(["URY Cashier"], ["URY Cashier"])

	def test_other_role_is_denied(self):
		with self.assertRaises(frappe.PermissionError):
			self._enforce(["URY Cashier"], ["URY Captain"])

	def test_empty_list_allows_anyone(self):
		self._enforce([], ["URY Captain"])

	def test_system_manager_and_administrator_are_allowed(self):
		self._enforce(["URY Cashier"], ["System Manager"])
		self._enforce(["URY Cashier"], [], user="Administrator")


class TestSettlementEndpoints(unittest.TestCase):
	@patch(f"{ORDER}.get_order_invoice")
	@patch(f"{ORDER}._enforce_billing_role", side_effect=frappe.PermissionError)
	def test_make_invoice_denied_before_loading_the_bill(self, mock_enforce, mock_load):
		with self.assertRaises(frappe.PermissionError):
			make_invoice("Walk In", [], "c@example.com", "Test Profile", "c@example.com")
		mock_enforce.assert_called_once_with("Test Profile")
		mock_load.assert_not_called()

	@patch(f"{ORDER}._submit_and_release_tables")
	@patch(f"{ORDER}._enforce_billing_role", side_effect=frappe.PermissionError)
	@patch(f"{ORDER}.frappe.get_doc")
	def test_submit_order_invoice_checks_the_bills_profile(self, mock_get_doc, mock_enforce, mock_submit):
		mock_get_doc.return_value = MagicMock(docstatus=0, pos_profile="Bill Profile")
		with self.assertRaises(frappe.PermissionError):
			submit_order_invoice("POS-INV-A")
		mock_enforce.assert_called_once_with("Bill Profile")
		mock_submit.assert_not_called()

	def _discounted(self, merged_to, partner_exists):
		invoice = MagicMock(custom_merged_pos_invoice=merged_to, pos_profile="Test Profile")
		invoice.name = "POS-INV-A"
		with patch(f"{ORDER}._enforce_billing_role"), patch(
			f"{ORDER}._validate_additional_discount", return_value=10
		), patch(f"{ORDER}.get_order_invoice", return_value=invoice), patch(
			f"{ORDER}.frappe.get_value", return_value="Dine In"
		), patch(f"{ORDER}.frappe.db.exists", return_value=partner_exists):
			with self.assertRaises(frappe.ValidationError) as ctx:
				make_invoice(
					"Walk In", [], "c@example.com", "Test Profile", "c@example.com", additionalDiscount=10
				)
		self.assertIn("merged bill", str(ctx.exception))
		invoice.save.assert_not_called()

	def test_discount_on_a_merged_bill_is_refused(self):
		self._discounted("POS-INV-B", None)

	def test_discount_on_the_partner_of_a_merged_bill_is_refused(self):
		self._discounted(None, "POS-INV-B")


class TestMergedPartnerFailure(unittest.TestCase):
	def _sync(self, docstatus, target_docstatus=0):
		doc = MagicMock(
			custom_merged_pos_invoice="POS-INV-B",
			docstatus=docstatus,
			paid_amount=0,
			invoice_printed=1,
		)
		target = MagicMock(docstatus=target_docstatus)
		target.submit.side_effect = frappe.ValidationError("partner failed")
		target.save.side_effect = None if target_docstatus == 0 else frappe.ValidationError("locked")
		with patch.dict(frappe.flags, {"in_bill_merge_sync": False}), patch(
			f"{HOOKS}.frappe.db.exists", return_value=True
		), patch(f"{HOOKS}.frappe.get_doc", return_value=target), patch(
			f"{HOOKS}.frappe.log_error"
		) as mock_log, patch(f"{HOOKS}.frappe.publish_realtime"):
			try:
				sync_merged_invoice(doc)
			finally:
				self.assertFalse(frappe.flags.in_bill_merge_sync)
		return mock_log

	def test_partner_submit_failure_propagates(self):
		with self.assertRaises(frappe.ValidationError):
			self._sync(docstatus=1)

	def test_failure_after_the_partner_is_submitted_is_only_logged(self):
		self._sync(docstatus=1, target_docstatus=1).assert_called_once()

	def test_draft_sync_failure_is_only_logged(self):
		target = MagicMock(docstatus=0)
		target.save.side_effect = frappe.ValidationError("draft save failed")
		doc = MagicMock(custom_merged_pos_invoice="POS-INV-B", docstatus=0, paid_amount=0)
		with patch.dict(frappe.flags, {"in_bill_merge_sync": False}), patch(
			f"{HOOKS}.frappe.db.exists", return_value=True
		), patch(f"{HOOKS}.frappe.get_doc", return_value=target), patch(
			f"{HOOKS}.frappe.log_error"
		) as doc_log, patch(f"{HOOKS}.frappe.publish_realtime"):
			sync_merged_invoice(doc)
		doc_log.assert_called_once()


class TestNonCashOverPayment(unittest.TestCase):
	def check(self, payments, modes=("Cash", "Card")):
		profile = {"payments": [frappe._dict(mode_of_payment=mode) for mode in modes]}
		rows = [{"mode_of_payment": mode, "amount": amount} for mode, amount in payments]
		_refuse_non_cash_over_payment(rows, 100, profile)

	def test_card_above_the_bill_is_refused(self):
		self.assertRaises(frappe.ValidationError, self.check, [("Card", 101)])
		self.assertRaises(frappe.ValidationError, self.check, [("Cash", 50), ("Card", "120")])

	def test_cash_may_exceed_and_exact_card_is_fine(self):
		self.check([("Cash", 500)])
		self.check([("Card", 100)])
		self.check([("Cash", 50), ("Card", 60)])

	def test_rounding_difference_of_older_clients_is_allowed(self):
		self.check([("Card", 100.8)])

	def test_profile_without_a_cash_mode_is_left_alone(self):
		self.check([("Card", 120)], modes=("Card", "UPI"))
