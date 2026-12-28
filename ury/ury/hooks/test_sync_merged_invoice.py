# Copyright (c) 2023, Tridz Technologies Pvt. Ltd. and contributors
# See license.txt

"""Payments that sync_merged_invoice() writes on the other bill of a merged pair.

Runs when a merged bill is saved or submitted outside make_invoice(), such as
from Desk. Mock-based, no database writes.
"""

import unittest
from unittest.mock import patch

import frappe

from ury.ury.hooks.ury_pos_invoice import sync_merged_invoice

MODULE = "ury.ury.hooks.ury_pos_invoice"


class _Bill(frappe._dict):
	def __init__(self, name, total, payments, docstatus=0, previous=None):
		super().__init__(
			name=name,
			docstatus=docstatus,
			rounded_total=total,
			grand_total=total,
			payments=[frappe._dict(mode_of_payment=m, amount=a) for m, a in payments],
			paid_amount=sum(a for _m, a in payments),
			invoice_printed=1,
			custom_merged_pos_invoice="OTHER",
			flags=frappe._dict(),
		)
		self["_previous"] = previous
		self["saved"] = self["submitted"] = 0

	def get_doc_before_save(self):
		return self["_previous"]

	def precision(self, fieldname):
		return 2

	def set(self, key, value):
		self[key] = value

	def append(self, key, value):
		self[key].append(frappe._dict(value))

	def save(self, **kwargs):
		self["saved"] += 1

	def submit(self):
		self["submitted"] += 1
		self["docstatus"] = 1

	@property
	def split(self):
		return [(p.mode_of_payment, p.amount) for p in self.payments]


class TestSyncMergedInvoicePayments(unittest.TestCase):
	def sync(self, doc, target):
		with (
			patch(f"{MODULE}.frappe.get_doc", return_value=target),
			patch(f"{MODULE}.frappe.db.exists", return_value=True),
			patch(f"{MODULE}.frappe.publish_realtime"),
			patch(f"{MODULE}.frappe.log_error") as log_error,
		):
			sync_merged_invoice(doc)
		log_error.assert_not_called()

	def test_mixed_payment_pays_the_other_bill_once(self):
		target = _Bill("OTHER", 400, [])
		self.sync(_Bill("A", 600, [("Cash", 300), ("Card", 300)]), target)
		self.assertEqual(target.split, [("Cash", 200), ("Card", 200)])
		self.assertEqual(target.paid_amount, 400)

	def test_rounding_stays_within_the_total(self):
		target = _Bill("OTHER", 100, [])
		self.sync(_Bill("A", 300, [("Cash", 100), ("Card", 100), ("UPI", 100)]), target)
		self.assertEqual(target.split, [("Cash", 33.33), ("Card", 33.33), ("UPI", 33.34)])

	def test_rounding_disabled_uses_the_grand_total(self):
		target = _Bill("OTHER", 40.5, [])
		target.rounded_total = 0
		self.sync(_Bill("A", 60, [("Cash", 60)]), target)
		self.assertEqual(target.split, [("Cash", 40.5)])

	def test_submitting_a_pos_draft_keeps_its_split(self):
		payments = [("Cash", 500), ("Card", 1)]
		doc = _Bill("A", 498, payments, docstatus=1, previous=_Bill("A", 498, payments))
		target = _Bill("OTHER", 499, [("Card", 499)])
		self.sync(doc, target)
		self.assertEqual(target.split, [("Card", 499)])
		self.assertEqual(target.submitted, 1)

	def test_changed_payment_is_mirrored_again(self):
		doc = _Bill("A", 498, [("Card", 498)], previous=_Bill("A", 498, [("Cash", 498)]))
		target = _Bill("OTHER", 499, [("Cash", 499)])
		self.sync(doc, target)
		self.assertEqual(target.split, [("Card", 499)])

	def test_submitted_bill_is_not_paid_again(self):
		doc = _Bill("A", 498, [("Card", 498)], docstatus=1)
		target = _Bill("OTHER", 499, [("Cash", 499)], docstatus=1)
		self.sync(doc, target)
		self.assertEqual(target.split, [("Cash", 499)])
