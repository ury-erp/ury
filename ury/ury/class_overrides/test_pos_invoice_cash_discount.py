import unittest
from types import SimpleNamespace
from unittest.mock import patch

from erpnext.accounts.doctype.pos_invoice.pos_invoice import POSInvoice

from ury.ury.class_overrides.pos_invoice import (
	CASH_DISCOUNT_LIMIT,
	CustomPOSInvoice,
	is_cash_discount_shortfall,
)


def _db(account):
	return SimpleNamespace(get_value=lambda *args, **kwargs: account)


class TestCashDiscountShortfall(unittest.TestCase):
	def test_limit_is_five(self):
		self.assertEqual(CASH_DISCOUNT_LIMIT, 5)

	def test_up_to_five_short_is_allowed(self):
		for paid in (165, 161):
			with self.subTest(paid=paid):
				self.assertTrue(is_cash_discount_shortfall(166, paid, "Cash Discount - T"))

	def test_exactly_five_short_is_allowed(self):
		self.assertTrue(is_cash_discount_shortfall(165, 160, "Cash Discount - T"))

	def test_more_than_five_short_is_not_allowed(self):
		self.assertFalse(is_cash_discount_shortfall(166, 160, "Cash Discount - T"))
		self.assertFalse(is_cash_discount_shortfall(165, 159.99, "Cash Discount - T"))

	def test_fully_paid_or_overpaid_is_not_a_shortfall(self):
		self.assertFalse(is_cash_discount_shortfall(166, 166, "Cash Discount - T"))
		self.assertFalse(is_cash_discount_shortfall(166, 170, "Cash Discount - T"))

	def test_needs_a_cash_discount_account(self):
		self.assertFalse(is_cash_discount_shortfall(166, 161, None))
		self.assertFalse(is_cash_discount_shortfall(166, 161, ""))

	def test_nothing_paid_is_not_a_cash_discount_even_on_a_small_bill(self):
		self.assertFalse(is_cash_discount_shortfall(5, 0, "Cash Discount - T"))
		self.assertFalse(is_cash_discount_shortfall(4, 0, "Cash Discount - T"))
		self.assertTrue(is_cash_discount_shortfall(5, 1, "Cash Discount - T"))


class TestValidateFullPayment(unittest.TestCase):
	def _invoice(self, **values):
		doc = CustomPOSInvoice.__new__(CustomPOSInvoice)
		defaults = {"is_return": 0, "pos_profile": "URY", "rounded_total": 166, "grand_total": 166, "paid_amount": 161}
		doc.__dict__.update({**defaults, **values})
		doc.precision = lambda fieldname: 2
		return doc

	def test_short_payment_within_limit_skips_the_erpnext_partial_payment_check(self):
		with patch("frappe.db", new=_db("Cash Discount - T")), patch.object(
			POSInvoice, "validate_full_payment"
		) as erpnext_check:
			self._invoice().validate_full_payment()
		erpnext_check.assert_not_called()

	def test_short_payment_over_limit_goes_to_erpnext(self):
		with patch("frappe.db", new=_db("Cash Discount - T")), patch.object(
			POSInvoice, "validate_full_payment"
		) as erpnext_check:
			self._invoice(paid_amount=160).validate_full_payment()
		erpnext_check.assert_called_once()

	def test_without_a_cash_discount_account_erpnext_decides(self):
		with patch("frappe.db", new=_db(None)), patch.object(
			POSInvoice, "validate_full_payment"
		) as erpnext_check:
			self._invoice().validate_full_payment()
		erpnext_check.assert_called_once()

	def test_returns_always_go_to_erpnext(self):
		with patch("frappe.db", new=_db("Cash Discount - T")), patch.object(
			POSInvoice, "validate_full_payment"
		) as erpnext_check:
			self._invoice(is_return=1, paid_amount=-161, rounded_total=-166, grand_total=-166).validate_full_payment()
		erpnext_check.assert_called_once()
