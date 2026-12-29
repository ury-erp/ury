# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# See license.txt

"""Server rules behind the POS modes: merged bill discounts and totals, sends to
an occupied table, and the reprint marker.

Mock-based, unittest.TestCase, no database writes.
"""

import unittest
from unittest.mock import MagicMock, patch

import frappe

from ury.ury.api import ury_print
from ury.ury.doctype.ury_order.ury_order import _sync_order, make_invoice
from ury.ury.hooks.ury_pos_invoice import sync_merged_invoice, validate_invoice_print

ORDER = "ury.ury.doctype.ury_order.ury_order"
HOOKS = "ury.ury.hooks.ury_pos_invoice"
PRINT = "ury.ury.api.ury_print"


def _patch(test, name, **kwargs):
	patcher = patch(name, **kwargs)
	test.addCleanup(patcher.stop)
	return patcher.start()


class TestMergedBillSettlement(unittest.TestCase):
	def setUp(self):
		_patch(self, f"{ORDER}._enforce_billing_role")
		_patch(self, f"{ORDER}.frappe.get_value", return_value="Dine In")
		_patch(self, f"{ORDER}.frappe.get_cached_doc")
		_patch(self, f"{ORDER}._get_closing_user", return_value=None)
		_patch(self, f"{ORDER}._set_closing_owner")
		_patch(self, f"{ORDER}._is_merged_bill", return_value=True)
		self.load = _patch(self, f"{ORDER}.get_order_invoice")
		self.get_doc = _patch(self, f"{ORDER}.frappe.get_doc")

	def settle(self, invoice, payments):
		self.load.return_value = invoice
		make_invoice(
			"Walk In", payments, "c@example.com", "Test Profile", "c@example.com",
			submit_invoice=0, discountType="percentage",
		)

	def test_stored_discount_is_kept_when_none_is_sent(self):
		invoice = MagicMock(
			pos_profile="Test Profile",
			custom_merged_pos_invoice=None,
			additional_discount_percentage=5,
			discount_amount=25,
		)
		self.settle(invoice, [])
		self.assertEqual(invoice.additional_discount_percentage, 5)
		self.assertEqual(invoice.discount_amount, 25)

	def test_payments_split_on_grand_total_without_rounding(self):
		invoice = MagicMock(
			pos_profile="Test Profile",
			custom_merged_pos_invoice="POS-INV-B",
			rounded_total=0,
			grand_total=40,
		)
		target = MagicMock(rounded_total=0, grand_total=60)
		self.get_doc.return_value = target
		with patch.dict(frappe.flags, {"in_bill_merge_sync": False}):
			self.settle(invoice, [{"mode_of_payment": "Cash", "amount": 100}])
		invoice.append.assert_called_once_with("payments", {"mode_of_payment": "Cash", "amount": 40})
		target.append.assert_called_once_with("payments", {"mode_of_payment": "Cash", "amount": 60})

	def test_partner_sync_pays_grand_total_without_rounding(self):
		doc = MagicMock(
			custom_merged_pos_invoice="POS-INV-B",
			docstatus=0,
			paid_amount=100,
			payments=[MagicMock(mode_of_payment="Cash", account=None)],
		)
		doc.flags.ignore_payment_sync = False
		target = MagicMock(docstatus=0, rounded_total=0, grand_total=60)
		with patch.dict(frappe.flags, {"in_bill_merge_sync": False}), patch(
			f"{HOOKS}.frappe.db.exists", return_value=True
		), patch(f"{HOOKS}.frappe.get_doc", return_value=target), patch(
			f"{HOOKS}.frappe.publish_realtime"
		):
			sync_merged_invoice(doc)
		self.assertEqual(target.paid_amount, 60)
		self.assertEqual(target.append.call_args.args[1]["amount"], 60)


class _PastGates(Exception):
	pass


class TestSendToATable(unittest.TestCase):
	def setUp(self):
		role = frappe._dict(role="URY Cashier")
		profile = MagicMock(
			role_allowed_for_billing=[role],
			transfer_role_permissions=[],
			role_restricted_for_table_order=[],
			custom_enable_multiple_cashier=0,
			applicable_for_users=[],
			remove_items=1,
		)
		_patch(self, f"{ORDER}.request_doc", return_value=profile)
		_patch(self, f"{ORDER}.frappe.get_doc")
		_patch(self, f"{ORDER}.frappe.get_roles", return_value=["URY Cashier"])
		_patch(self, f"{ORDER}.frappe.session", new=MagicMock(user="cashier@example.com"))
		_patch(self, f"{ORDER}.frappe.has_permission", return_value=True)
		_patch(self, f"{ORDER}.frappe.msgprint")
		_patch(self, f"{ORDER}.frappe.db.get_value", return_value=("Branch A", None))
		_patch(self, f"{ORDER}.getBranch", return_value="Branch A")
		_patch(self, f"{ORDER}._resolve_order_type_change", return_value=None)
		_patch(self, f"{ORDER}._validate_customer_change")
		_patch(self, f"{ORDER}._require_open_cashier_session")
		_patch(self, f"{ORDER}._resolve_sync_opening_room", return_value=None)
		_patch(self, f"{ORDER}._reconcile_invoice_merged_tables")
		self.validate_items = _patch(self, f"{ORDER}._validate_sync_items_against_menu")

		self.invoice = MagicMock(
			branch="Branch A",
			restaurant_table="T1",
			invoice_printed=0,
			invoice_created=1,
			order_type="Dine In",
			waiter="cashier@example.com",
			custom_merged_tables=None,
			items=[],
		)
		self.invoice.name = "POS-INV-1"
		_patch(self, f"{ORDER}.get_order_invoice", return_value=self.invoice)

	def send(self, **kwargs):
		args = dict(
			items=[], cashier="c", owner="c", mode_of_payment="Cash", customer="Walk In",
			no_of_pax=2, last_invoice=None, waiter="c", pos_profile="Test Profile", table="T1",
		)
		args.update(kwargs)
		return _sync_order(**args)

	def test_unloaded_bill_on_the_table_is_not_overwritten(self):
		self.assertEqual(self.send(), {"status": "Failure"})
		self.invoice.save.assert_not_called()

	def test_a_named_bill_is_accepted(self):
		self.validate_items.side_effect = _PastGates
		for named in ({"invoice": "POS-INV-1"}, {"last_invoice": "POS-INV-1"}):
			with self.assertRaises(_PastGates):
				self.send(**named)

	def _edit_printed_bill(self, new_qty):
		self.invoice.invoice_printed = 1
		self.invoice.grand_total = self.invoice.rounded_total = 100
		self.invoice.items = [MagicMock(item_code="Tea", qty=1)]

		def append(table, row):
			if table == "items":
				self.invoice.items.append(MagicMock(**row))

		self.invoice.append.side_effect = append
		_patch(self, f"{ORDER}._previous_line_snapshot", return_value=[])
		_patch(self, f"{ORDER}._resolve_menu_for_sync", return_value="Menu A")
		_patch(
			self,
			f"{ORDER}.price_items_for_invoice",
			return_value=[{"item_code": "Tea", "qty": new_qty}],
		)
		_patch(
			self,
			f"{ORDER}.get_branch_stock_policy",
			return_value=MagicMock(reservation_control_enabled=False),
		)
		_patch(self, f"{ORDER}.kot_execute")
		_patch(self, f"{ORDER}.remember_doc")
		_patch(self, f"{ORDER}.publish_table_occupancy_updates")
		self.send(invoice="POS-INV-1", last_invoice="POS-INV-1")

	def test_changing_a_printed_bill_marks_it(self):
		self._edit_printed_bill(2)
		self.invoice.db_set.assert_called_once_with(
			"custom_bill_changed_after_print", 1, update_modified=False
		)

	def test_resending_the_same_printed_bill_does_not_mark_it(self):
		self._edit_printed_bill(1)
		self.invoice.db_set.assert_not_called()


class TestReprintMarker(unittest.TestCase):
	def check(self, **values):
		values = {"custom_enable_payment_without_printing": 0, "invoice_printed": 1, **values}
		doc = MagicMock(restaurant_table="T1", pos_profile="Test Profile")
		doc.flags = frappe._dict()
		with patch(
			f"{HOOKS}.frappe.db.get_value",
			side_effect=lambda doctype, name, field: values.get(field),
		):
			validate_invoice_print(doc, "before_submit")

	def test_changed_bill_must_be_printed_again(self):
		with self.assertRaises(frappe.ValidationError):
			self.check(custom_bill_changed_after_print=1)

	def test_reprinted_bill_passes(self):
		self.check(custom_bill_changed_after_print=0)

	def test_profile_without_print_requirement_is_not_blocked(self):
		self.check(custom_bill_changed_after_print=1, custom_enable_payment_without_printing=1)

	def test_printing_clears_the_bill_and_its_merged_partner(self):
		with patch(f"{PRINT}.frappe.db.sql") as sql:
			ury_print._clear_reprint_marker("POS-INV-A")
		query, values = sql.call_args.args
		self.assertIn("SET custom_bill_changed_after_print = 0", query)
		self.assertIn("custom_merged_pos_invoice = %(name)s", query)
		self.assertEqual(values, {"name": "POS-INV-A"})
