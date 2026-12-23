import inspect
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe
from erpnext.accounts.doctype.sales_invoice.sales_invoice import SalesInvoice
from frappe.tests.utils import FrappeTestCase

from ury.ury.class_overrides.sales_invoice import (
	CustomSalesInvoice,
	get_pos_discount_shares,
	is_valid_pos_discount_account,
)

MODULE = "ury.ury.class_overrides.sales_invoice"


class FakeRow:
	def __init__(self, **kwargs):
		self.project = None
		self.enable_deferred_revenue = 0
		self.cost_center = "Main - X"
		self.__dict__.update(kwargs)

	def get(self, key, default=None):
		return getattr(self, key, default)

	def precision(self, fieldname):
		return 2


def make_invoice(items, is_consolidated=1, pos_discount_account="Disc - X"):
	invoice = CustomSalesInvoice({"doctype": "Sales Invoice"})
	invoice.is_consolidated = is_consolidated
	invoice.customer = "C1"
	invoice.company = "Ury Co"
	invoice.conversion_rate = 1
	invoice.project = None
	invoice.items = items
	invoice.ury_pos_discount_account = pos_discount_account
	return invoice


def run_pos_discount_gl(invoice, shares):
	gl_entries = []
	with (
		patch.object(CustomSalesInvoice, "get_gl_dict", side_effect=lambda d, *a, **k: d),
		patch.object(
			CustomSalesInvoice,
			"get_item_income_account",
			create=True,
			side_effect=lambda item, *a, **k: item.income_account,
		),
		patch(f"{MODULE}.get_account_currency", return_value="INR"),
		patch(f"{MODULE}.get_pos_discount_shares", return_value=shares) as get_shares,
	):
		invoice.make_pos_discount_gl_entries(gl_entries, None)
	return gl_entries, get_shares


class TestCustomSalesInvoicePosDiscount(FrappeTestCase):
	def test_books_debit_and_income_credit_per_discounted_item(self):
		items = [
			FakeRow(pos_invoice_item="PII-1", income_account="Sales - X"),
			FakeRow(pos_invoice_item="PII-2", income_account="Food - X"),
		]
		shares = {"PII-1": 47.62, "PII-2": 20.0}

		gl_entries, _ = run_pos_discount_gl(make_invoice(items), shares)

		self.assertEqual(len(gl_entries), 4)

		debit_1, credit_1, debit_2, credit_2 = gl_entries
		self.assertEqual(debit_1["account"], "Disc - X")
		self.assertEqual(debit_1["debit"], 47.62)
		self.assertEqual(debit_1["cost_center"], "Main - X")
		self.assertEqual(credit_1["account"], "Sales - X")
		self.assertEqual(credit_1["credit"], 47.62)
		self.assertEqual(credit_1["cost_center"], "Main - X")

		self.assertEqual(debit_2["account"], "Disc - X")
		self.assertEqual(debit_2["debit"], 20.0)
		self.assertEqual(credit_2["account"], "Food - X")
		self.assertEqual(credit_2["credit"], 20.0)

		total_debit = sum(e.get("debit", 0) for e in gl_entries)
		total_credit = sum(e.get("credit", 0) for e in gl_entries)
		self.assertEqual(total_debit, total_credit)

	def test_uses_stored_account_for_every_line(self):
		items = [
			FakeRow(pos_invoice_item="PII-1", income_account="Sales - X"),
			FakeRow(pos_invoice_item="PII-2", income_account="Food - X"),
		]
		shares = {"PII-1": 5.0, "PII-2": 6.0}

		gl_entries, _ = run_pos_discount_gl(make_invoice(items, pos_discount_account="Stored - X"), shares)

		debit_accounts = [e["account"] for e in gl_entries if "debit" in e]
		self.assertEqual(debit_accounts, ["Stored - X", "Stored - X"])

	def test_no_lines_when_pos_discount_account_not_set(self):
		items = [FakeRow(pos_invoice_item="PII-1", income_account="Sales - X")]

		gl_entries, get_shares = run_pos_discount_gl(
			make_invoice(items, pos_discount_account=None), {"PII-1": 10.0}
		)

		self.assertEqual(gl_entries, [])
		get_shares.assert_not_called()

	def test_not_consolidated_appends_nothing_and_skips_lookup(self):
		items = [FakeRow(pos_invoice_item="PII-1", income_account="Sales - X")]

		gl_entries, get_shares = run_pos_discount_gl(make_invoice(items, is_consolidated=0), {"PII-1": 10.0})

		self.assertEqual(gl_entries, [])
		get_shares.assert_not_called()

	def test_row_without_share_gets_no_lines(self):
		items = [
			FakeRow(pos_invoice_item="PII-1", income_account="Sales - X"),
			FakeRow(pos_invoice_item="PII-2", income_account="Food - X"),
		]

		gl_entries, _ = run_pos_discount_gl(make_invoice(items), {"PII-1": 5.0})

		self.assertEqual(len(gl_entries), 2)
		self.assertFalse(any(e["account"] == "Food - X" for e in gl_entries))

	def test_return_row_negative_share_is_passed_through(self):
		items = [FakeRow(pos_invoice_item="PII-1", income_account="Sales - X")]

		gl_entries, _ = run_pos_discount_gl(make_invoice(items), {"PII-1": -30.0})

		self.assertEqual(len(gl_entries), 2)
		self.assertEqual(gl_entries[0]["account"], "Disc - X")
		self.assertEqual(gl_entries[0]["debit"], -30.0)
		self.assertEqual(gl_entries[1]["account"], "Sales - X")
		self.assertEqual(gl_entries[1]["credit"], -30.0)

	def test_make_discount_gl_entries_calls_super_then_pos_method(self):
		invoice = make_invoice([])
		with (
			patch.object(SalesInvoice, "make_discount_gl_entries") as parent_method,
			patch.object(CustomSalesInvoice, "make_pos_discount_gl_entries") as pos_method,
		):
			invoice.make_discount_gl_entries([], None)

		parent_method.assert_called_once_with([], None)
		pos_method.assert_called_once_with([], None)

	def test_make_discount_gl_entries_accepts_the_older_erpnext_call(self):
		invoice = make_invoice([])
		with (
			patch.object(SalesInvoice, "make_discount_gl_entries") as parent_method,
			patch.object(CustomSalesInvoice, "make_pos_discount_gl_entries") as pos_method,
		):
			invoice.make_discount_gl_entries([])

		parent_method.assert_called_once_with([])
		pos_method.assert_called_once_with([])

	def test_make_discount_gl_entries_runs_with_the_installed_erpnext(self):
		# Mocking the parent hid that its signature differs between releases.
		invoice = make_invoice([])
		signature = inspect.signature(SalesInvoice.make_discount_gl_entries)
		extra = [None] * (len(signature.parameters) - 2)
		gl_entries = []
		with patch("frappe.get_single_value", return_value=0):
			invoice.make_discount_gl_entries(gl_entries, *extra)
		self.assertEqual(gl_entries, [])

	def test_income_account_without_the_erpnext_helper(self):
		invoice = make_invoice([])
		item = FakeRow(
			income_account="Sales - X", enable_deferred_revenue=1, deferred_revenue_account="Deferred - X"
		)
		with patch(f"{MODULE}.hasattr", return_value=False, create=True):
			self.assertEqual(invoice.get_pos_discount_income_account(item), "Deferred - X")
			invoice.is_return = 1
			self.assertEqual(invoice.get_pos_discount_income_account(item), "Sales - X")

	def test_get_pos_discount_shares_empty_returns_empty_without_query(self):
		with patch(f"{MODULE}.frappe") as frappe_mock:
			self.assertEqual(get_pos_discount_shares([]), {})
			self.assertEqual(get_pos_discount_shares(None), {})
			self.assertEqual(get_pos_discount_shares([FakeRow(income_account="Sales - X")]), {})
			frappe_mock.qb.assert_not_called()

	def test_get_pos_discount_shares_maps_item_name_to_amount(self):
		rows = [
			SimpleNamespace(name="PII-1", distributed_discount_amount=12.5),
			SimpleNamespace(name="PII-2", distributed_discount_amount=-3.0),
		]
		with patch(f"{MODULE}.frappe") as frappe_mock:
			query = frappe_mock.qb.from_.return_value.select.return_value.where.return_value.where.return_value
			query.run.return_value = rows

			shares = get_pos_discount_shares([FakeRow(pos_invoice_item="PII-1"), FakeRow(pos_invoice_item="PII-2")])

		self.assertEqual(shares, {"PII-1": 12.5, "PII-2": -3.0})


class TestCustomSalesInvoiceSetPosDiscountAccount(FrappeTestCase):
	def run_before_submit(self, invoice, accounts=None, valid=(True, ""), side_effect=None):
		with (
			patch.object(SalesInvoice, "before_submit", create=True) as parent_before_submit,
			patch(f"{MODULE}.get_pos_discount_accounts", return_value=accounts or set(), side_effect=side_effect)
			as get_accounts,
			patch(f"{MODULE}.is_valid_pos_discount_account", return_value=valid) as is_valid,
			patch(f"{MODULE}.frappe.log_error") as log_error,
		):
			invoice.before_submit()
		return parent_before_submit, get_accounts, is_valid, log_error

	def test_sets_account_when_one_valid_account_found(self):
		invoice = make_invoice([FakeRow(pos_invoice="POS-1")], pos_discount_account=None)

		_, _, is_valid, log_error = self.run_before_submit(invoice, accounts={"Disc - X"})

		self.assertEqual(invoice.ury_pos_discount_account, "Disc - X")
		is_valid.assert_called_once_with("Disc - X", "Ury Co")
		log_error.assert_not_called()

	def test_calls_parent_before_submit(self):
		invoice = make_invoice([], is_consolidated=0, pos_discount_account=None)

		parent_before_submit, _, _, _ = self.run_before_submit(invoice)

		parent_before_submit.assert_called_once_with()

	def test_does_not_set_and_logs_when_two_accounts_found(self):
		invoice = make_invoice([FakeRow(pos_invoice="POS-1")], pos_discount_account=None)

		_, _, is_valid, log_error = self.run_before_submit(invoice, accounts={"Disc A - X", "Disc B - X"})

		self.assertFalse(invoice.get("ury_pos_discount_account"))
		is_valid.assert_not_called()
		log_error.assert_called_once()

	def test_does_not_set_and_logs_when_account_invalid(self):
		invoice = make_invoice([FakeRow(pos_invoice="POS-1")], pos_discount_account=None)

		_, _, _, log_error = self.run_before_submit(
			invoice, accounts={"Disc - X"}, valid=(False, "is disabled")
		)

		self.assertFalse(invoice.get("ury_pos_discount_account"))
		log_error.assert_called_once()

	def test_does_nothing_for_non_consolidated_invoice(self):
		invoice = make_invoice([FakeRow(pos_invoice="POS-1")], is_consolidated=0, pos_discount_account=None)

		_, get_accounts, _, log_error = self.run_before_submit(invoice, accounts={"Disc - X"})

		get_accounts.assert_not_called()
		self.assertFalse(invoice.get("ury_pos_discount_account"))
		log_error.assert_not_called()

	def test_does_not_overwrite_existing_account(self):
		invoice = make_invoice([FakeRow(pos_invoice="POS-1")], pos_discount_account="Existing - X")

		_, get_accounts, _, _ = self.run_before_submit(invoice, accounts={"Disc - X"})

		get_accounts.assert_not_called()
		self.assertEqual(invoice.ury_pos_discount_account, "Existing - X")

	def test_never_throws_when_lookup_fails(self):
		invoice = make_invoice([FakeRow(pos_invoice="POS-1")], pos_discount_account=None)

		_, _, _, log_error = self.run_before_submit(invoice, side_effect=Exception("boom"))

		self.assertFalse(invoice.get("ury_pos_discount_account"))
		log_error.assert_called_once()


class TestIsValidPosDiscountAccount(FrappeTestCase):
	def check(self, account_row, currency="INR"):
		with (
			patch.object(frappe.db, "get_value", return_value=account_row) as get_value,
			patch.object(frappe, "get_cached_value", return_value=currency) as get_cached,
		):
			result = is_valid_pos_discount_account("Disc - X", "Ury Co")
		return result, get_value, get_cached

	def test_valid_account(self):
		row = frappe._dict(company="Ury Co", is_group=0, disabled=0, account_currency="INR")

		result, get_value, get_cached = self.check(row)

		self.assertEqual(result, (True, ""))
		get_value.assert_called_once()
		get_cached.assert_called_once_with("Company", "Ury Co", "default_currency")

	def test_missing_account(self):
		result, _, _ = self.check(None)
		self.assertEqual(result, (False, "does not exist"))

	def test_other_company(self):
		row = frappe._dict(company="Other Co", is_group=0, disabled=0, account_currency="INR")
		result, _, _ = self.check(row)
		self.assertEqual(result, (False, "belongs to company Other Co"))

	def test_group_account(self):
		row = frappe._dict(company="Ury Co", is_group=1, disabled=0, account_currency="INR")
		result, _, _ = self.check(row)
		self.assertEqual(result, (False, "is a group account"))

	def test_disabled_account(self):
		row = frappe._dict(company="Ury Co", is_group=0, disabled=1, account_currency="INR")
		result, _, _ = self.check(row)
		self.assertEqual(result, (False, "is disabled"))

	def test_foreign_currency_account(self):
		row = frappe._dict(company="Ury Co", is_group=0, disabled=0, account_currency="USD")
		result, _, _ = self.check(row, currency="INR")
		self.assertEqual(result, (False, "currency USD is not the company currency INR"))
