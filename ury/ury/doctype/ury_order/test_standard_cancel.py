# Copyright (c) 2026, Tridz Technologies and contributors
# For license information, please see license.txt

"""A paid bill is cancelled only by cancel_order(), on real POS Invoices.

Runs as Administrator: a route closed to Administrator is closed to every role.
Role, branch, reason and closed-shift rules of cancel_order() are covered in
test_payment_and_cancel_checks.py. Everything is rolled back in cleanup.
"""

import json
from unittest.mock import patch

import frappe
from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice
from frappe.desk.doctype.bulk_update.bulk_update import submit_cancel_or_update_docs
from frappe.desk.form import save as desk_save
from frappe.handler import run_doc_method
from frappe.tests.utils import FrappeTestCase
from frappe.utils import now_datetime, nowtime, today

from ury.ury.doctype.ury_order.ury_order import cancel_order
from ury.ury.tests.factories import make_branch, make_customer, make_item

SAVEPOINT = "standard_cancel"


class TestStandardCancel(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.savepoint(SAVEPOINT)
		self.addCleanup(self._rollback)
		self.company = frappe.db.get_value("Company", {}, "name")
		self.branch = make_branch(branch="_Test Standard Cancel").name
		self.customer = make_customer(mobile_number="9999999999").name
		self.item = make_item(is_stock_item=0).name
		self.profile = self._make_profile()
		self._open_shift()
		self.bill = self._make_bill()

	def _rollback(self):
		frappe.db.rollback(save_point=SAVEPOINT)
		frappe.clear_cache()

	# Fixtures

	def _account(self, **filters):
		return frappe.db.get_value("Account", {"company": self.company, "is_group": 0, **filters}, "name")

	def _make_profile(self):
		cost_center = frappe.db.get_value("Cost Center", {"company": self.company, "is_group": 0}, "name")
		profile = frappe.get_doc(
			{
				"doctype": "POS Profile",
				"name": "_Test Standard Cancel",
				"company": self.company,
				"currency": frappe.db.get_value("Company", self.company, "default_currency"),
				"warehouse": frappe.db.get_value("Warehouse", {"company": self.company, "is_group": 0}, "name"),
				"branch": self.branch,
				"custom_kot_naming_series": "TSC-KOT-",
				"cost_center": cost_center,
				"write_off_cost_center": cost_center,
				"income_account": self._account(root_type="Income"),
				"expense_account": self._account(root_type="Expense"),
				"write_off_account": self._account(root_type="Expense"),
				"payments": [{"mode_of_payment": "Cash", "default": 1}],
				"applicable_for_users": [{"user": "Administrator"}],
			}
		)
		return profile.insert(ignore_permissions=True).name

	def _open_shift(self):
		# The site may already have a shift open for Administrator.
		frappe.db.set_value("POS Opening Entry", {"user": "Administrator", "status": "Open"}, "status", "Closed")
		opening = frappe.get_doc(
			{
				"doctype": "POS Opening Entry",
				"pos_profile": self.profile,
				"user": "Administrator",
				"company": self.company,
				"branch": self.branch,
				"period_start_date": now_datetime(),
				"balance_details": [{"mode_of_payment": "Cash"}],
			}
		)
		opening.insert(ignore_permissions=True)
		opening.submit()

	def _make_bill(self, qty=2, submit=True, **values):
		bill = frappe.get_doc(
			{
				"doctype": "POS Invoice",
				"pos_profile": self.profile,
				"customer": self.customer,
				"company": self.company,
				"branch": self.branch,
				"is_pos": 1,
				"items": [{"item_code": self.item, "qty": qty, "rate": 10}],
				"payments": [{"mode_of_payment": "Cash", "amount": 10 * qty}],
				**values,
			}
		)
		bill.insert(ignore_permissions=True)
		if submit:
			bill.submit()
		bill.reload()
		return bill

	def _make_return(self):
		return self._make_bill(qty=-2, is_return=1, return_against=self.bill.name)

	def _make_ticket(self, bill):
		ticket = frappe.get_doc(
			{
				"doctype": "URY KOT",
				"invoice": bill.name,
				"naming_series": "TSC-KOT-",
				"pos_profile": self.profile,
				"branch": self.branch,
				"date": today(),
				"time": nowtime(),
				"type": "New Order",
				"order_status": "Ready For Prepare",
				"kot_items": [{"item": self.item, "item_name": self.item, "quantity": 2}],
			}
		)
		ticket.insert(ignore_permissions=True)
		ticket.submit()
		return ticket.name

	# Checks

	def status(self, name, doctype="POS Invoice"):
		return frappe.db.get_value(doctype, name, "docstatus")

	def assert_refused(self, cancel):
		with self.assertRaisesRegex(frappe.PermissionError, "Cancel button"):
			cancel()
		self.assertEqual(self.status(self.bill.name), 1)

	def request_copy(self, **values):
		"""The bill as a request can send it."""
		return frappe.as_json({**self.bill.as_dict(), **values})

	# A paid bill, by the standard routes

	def test_client_cancel_is_refused(self):
		self.assert_refused(lambda: frappe.client.cancel("POS Invoice", self.bill.name))

	def test_desk_form_cancel_is_refused(self):
		self.assert_refused(lambda: desk_save.cancel("POS Invoice", self.bill.name))
		self.assert_refused(lambda: desk_save.savedocs(self.request_copy(), "Cancel"))

	def test_save_with_cancelled_docstatus_is_refused(self):
		self.assert_refused(lambda: frappe.client.save(json.loads(self.request_copy(docstatus=2))))

	def test_list_cancel_is_refused(self):
		submit_cancel_or_update_docs("POS Invoice", [self.bill.name], "cancel")
		self.assertEqual(self.status(self.bill.name), 1)

	def test_request_cannot_pose_as_cancel_order_or_as_a_return(self):
		forged = self.request_copy(is_return=1, ury_cancel_order=1, flags={"ury_cancel_order": 1})
		self.assert_refused(lambda: run_doc_method("cancel", docs=forged))
		self.assert_refused(lambda: frappe.client.save(json.loads(forged) | {"docstatus": 2}))

	def test_ticket_stays_open_with_the_refused_bill(self):
		ticket = self._make_ticket(self.bill)
		self.assert_refused(lambda: frappe.client.cancel("POS Invoice", self.bill.name))
		self.assertEqual(self.status(ticket, "URY KOT"), 1)

	# cancel_order()

	def test_cancel_order_cancels_bill_and_ticket(self):
		ticket = self._make_ticket(self.bill)
		cancel_order(self.bill.name, "Wrong bill")
		self.assertEqual(self.status(self.bill.name), 2)
		self.assertEqual(self.status(ticket, "URY KOT"), 2)
		self.assertEqual(frappe.db.get_value("POS Invoice", self.bill.name, "cancel_reason"), "Wrong bill")

	def test_cancel_order_cancels_an_unpaid_order(self):
		order = self._make_bill(submit=False)
		cancel_order(order.name, "Guest left")
		self.assertEqual(self.status(order.name), 2)

	def test_cancelled_bill_is_refused(self):
		cancel_order(self.bill.name, "Wrong bill")
		with self.assertRaisesRegex(frappe.ValidationError, "already cancelled"):
			cancel_order(self.bill.name, "Again")

	def test_cancelling_one_bill_does_not_open_another(self):
		other = self._make_bill()
		cancel_order(other.name, "Wrong bill")
		self.assert_refused(lambda: frappe.client.cancel("POS Invoice", self.bill.name))

	def test_failed_cancel_does_not_leave_the_route_open(self):
		with patch("erpnext.accounts.doctype.pos_invoice.pos_invoice.POSInvoice.on_cancel", side_effect=ValueError):
			frappe.db.savepoint("failed_cancel")
			with self.assertRaises(ValueError):
				cancel_order(self.bill.name, "Wrong bill")
			frappe.db.rollback(save_point="failed_cancel")
		self.assert_refused(lambda: frappe.client.cancel("POS Invoice", self.bill.name))

	# Returns

	def test_return_is_made_and_cancelled_the_standard_way(self):
		credit = self._make_return()
		self.assertEqual(frappe.db.get_value("POS Invoice", self.bill.name, "status"), "Credit Note Issued")

		frappe.client.cancel("POS Invoice", credit.name)
		self.assertEqual(self.status(credit.name), 2)
		self.assertEqual(self.status(self.bill.name), 1)
		self.assertEqual(frappe.db.get_value("POS Invoice", self.bill.name, "status"), "Paid")

	def test_return_is_cancelled_with_its_sales_invoice(self):
		credit = self._make_return()
		sales_invoice = frappe._dict(name="SINV-TEST")
		frappe.db.set_value("POS Invoice", credit.name, "consolidated_invoice", sales_invoice.name)
		SalesInvoice.cancel_pos_invoice_credit_note_generated_during_sales_invoice_mode(sales_invoice)
		self.assertEqual(self.status(credit.name), 2)

	def test_bill_with_a_return_is_still_refused(self):
		self._make_return()
		self.assert_refused(lambda: frappe.client.cancel("POS Invoice", self.bill.name))
