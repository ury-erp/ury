# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# See license.txt

"""Loyalty redemption in make_invoice.

Mock-based, unittest.TestCase, no database writes.
"""

import unittest
from unittest.mock import MagicMock, patch

import frappe

from ury.ury.doctype.ury_order.ury_order import (
	get_redeemable_loyalty_points,
	include_loyalty_in_paid_amount,
	make_invoice,
	validate_loyalty_points_left,
)

ORDER = "ury.ury.doctype.ury_order.ury_order"


class TestMakeInvoiceLoyalty(unittest.TestCase):
	def setUp(self):
		self.invoice = MagicMock(
			company="Company A",
			pos_profile="Test Profile",
			custom_merged_pos_invoice=None,
			rounded_total=200,
			grand_total=200,
			conversion_rate=1,
			is_return=0,
			redeem_loyalty_points=0,
			loyalty_points=0,
			loyalty_amount=0,
			loyalty_program="Earning",
		)
		self.invoice.name = "POS-INV-A"
		self.invoice.precision.return_value = 2
		self.invoice.payments = []
		self.invoice.append.side_effect = lambda table, row: self.invoice.payments.append(MagicMock(**row))

		self.details = frappe._dict(
			company="Company A",
			loyalty_points=100,
			conversion_factor=0.5,
			expense_account="Loyalty Expense",
			cost_center="Main",
		)
		for name, kwargs in (
			("_enforce_billing_role", {}),
			("_validate_additional_discount", {"return_value": None}),
			("_is_merged_bill", {"return_value": False}),
			("get_order_invoice", {"return_value": self.invoice}),
			("_get_closing_user", {}),
			("_set_closing_owner", {}),
			("get_loyalty_program_details_with_points", {"return_value": self.details}),
			("get_redeemable_loyalty_points", {"return_value": 100}),
			("frappe.get_value", {"return_value": "Take Away"}),
			("frappe.db.get_value", {"return_value": "Points"}),
			("frappe.get_cached_doc", {"return_value": MagicMock(company="Company A")}),
			("frappe.get_system_settings", {"return_value": "Banker's Rounding"}),
		):
			patcher = patch(f"{ORDER}.{name}", **kwargs)
			self.addCleanup(patcher.stop)
			patcher.start()

	def settle(self, **kwargs):
		return make_invoice(
			"Cust",
			[{"mode_of_payment": "Cash", "amount": 160}],
			"c@example.com",
			"Test Profile",
			"c@example.com",
			submit_invoice=0,
			**kwargs,
		)

	def test_sets_the_erpnext_redemption_fields(self):
		self.settle(loyalty_points="80")
		self.assertEqual(self.invoice.redeem_loyalty_points, 1)
		self.assertEqual(self.invoice.loyalty_program, "Points")
		self.assertEqual(self.invoice.loyalty_points, 80)
		self.assertEqual(self.invoice.loyalty_amount, 40)
		self.assertEqual(self.invoice.loyalty_redemption_account, "Loyalty Expense")
		self.assertEqual(self.invoice.loyalty_redemption_cost_center, "Main")
		self.assertEqual(self.invoice.paid_amount, 200)

	def assert_refused(self, points, reason):
		with self.assertRaises(frappe.ValidationError) as ctx:
			self.settle(loyalty_points=points)
		self.assertIn(reason, str(ctx.exception))
		self.invoice.save.assert_not_called()

	def test_more_than_the_balance_is_refused(self):
		self.assert_refused(101, "enough Loyalty Points")

	def test_points_the_till_cannot_deduct_are_refused(self):
		with patch(f"{ORDER}.get_redeemable_loyalty_points", return_value=5):
			self.assert_refused(10, "enough Loyalty Points")

	def test_value_above_the_payable_is_refused(self):
		self.invoice.rounded_total = 30
		self.assert_refused(80, "more value than the Total")

	def test_merged_bill_is_refused(self):
		with patch(f"{ORDER}._is_merged_bill", return_value=True):
			self.assert_refused(10, "merged bill")

	def test_without_points_a_stale_redemption_is_cleared(self):
		self.invoice.redeem_loyalty_points = 1
		self.invoice.loyalty_points = 80
		self.invoice.loyalty_amount = 40
		self.settle()
		self.assertEqual(self.invoice.redeem_loyalty_points, 0)
		self.assertEqual(self.invoice.loyalty_amount, 0)
		self.assertEqual(self.invoice.loyalty_program, "Earning")

	def test_without_points_the_loyalty_fields_are_left_alone(self):
		self.invoice.loyalty_redemption_account = "Untouched"
		self.settle()
		self.assertEqual(self.invoice.loyalty_redemption_account, "Untouched")

	def test_save_hook_counts_points_as_paid(self):
		doc = MagicMock(redeem_loyalty_points=1, loyalty_amount=40, is_return=0, conversion_rate=1)
		doc.payments = [MagicMock(amount=160)]
		doc.precision.return_value = 2
		include_loyalty_in_paid_amount(doc)
		include_loyalty_in_paid_amount(doc)
		self.assertEqual(doc.paid_amount, 200)


class TestRedeemablePoints(unittest.TestCase):
	def test_only_unspent_points_from_till_bills_count(self):
		entries = [
			frappe._dict(name="A", invoice_type="POS Invoice", loyalty_points=100),
			frappe._dict(name="B", invoice_type="Sales Invoice", loyalty_points=70),
			frappe._dict(name="C", invoice_type=None, loyalty_points=500),
		]
		with (
			patch(f"{ORDER}.get_loyalty_point_entries", return_value=entries),
			patch(f"{ORDER}.get_redemption_details", return_value={"A": -30}),
			patch(f"{ORDER}.nowdate", return_value="2026-12-30"),
		):
			self.assertEqual(get_redeemable_loyalty_points("Cust", "Points", "Company A"), 70)

	def bill(self, **values):
		return MagicMock(
			**{"redeem_loyalty_points": 1, "is_return": 0, "loyalty_points": 50, "flags": frappe._dict(), **values}
		)

	def test_points_spent_on_another_bill_stop_the_submit(self):
		with patch(f"{ORDER}.get_redeemable_loyalty_points", return_value=20):
			self.assertRaises(frappe.ValidationError, validate_loyalty_points_left, self.bill())
			validate_loyalty_points_left(self.bill(loyalty_points=20))
			validate_loyalty_points_left(self.bill(redeem_loyalty_points=0))
			validate_loyalty_points_left(self.bill(flags=frappe._dict(ury_cancel_order=True)))
