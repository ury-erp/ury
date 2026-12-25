import json
from concurrent.futures import ThreadPoolExecutor
from datetime import time, timedelta
from random import randint
from unittest.mock import patch

import frappe
from erpnext.accounts.doctype.accounting_period.accounting_period import (
	ClosedAccountingPeriod,
	validate_accounting_period_on_doc_save,
)
from erpnext.accounts.doctype.budget.budget import BudgetError, get_accumulated_monthly_budget
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from erpnext.accounts.utils import get_fiscal_year
from erpnext.buying.doctype.purchase_order.purchase_order import (
	make_purchase_invoice as make_purchase_invoice_from_order,
)
from erpnext.buying.doctype.purchase_order.purchase_order import (
	make_purchase_receipt as make_purchase_receipt_from_order,
)
from erpnext.stock.doctype.purchase_receipt.purchase_receipt import (
	make_purchase_invoice as make_purchase_invoice_from_receipt,
)
from frappe.client import submit as client_submit
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, add_months, flt, get_first_day, get_last_day, getdate, nowdate, random_string

from ury.ury.approval import budget as budget_control
from ury.ury.approval.budget import get_expense_budget_summary
from ury.ury.approval import payments, periods, purchase_totals, purchases, service
from ury.ury.approval.config import (
	CONTROL_FIELDS,
	ENABLE_FIELDS,
	get_payment_levels,
	get_payment_type,
	validate_branch,
)
from ury.ury.approval.notifications import _message
from ury.ury.approval.service import (
	assert_approved,
	decide_approval,
	document_hash,
	get_document_approvals,
	request_approval,
)
from ury.ury.approval.setup import get_approval_custom_fields
from ury.ury.tests.factories import make_branch, make_item, make_user


class TestApprovalControls(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		frappe.set_user("Administrator")
		self.addCleanup(lambda: frappe.set_user("Administrator"))
		if (
			frappe.db.exists("Company", "_Test Company")
			and frappe.db.exists(
				"Account", {"company": "_Test Company", "root_type": "Expense", "is_group": 0}
			)
		):
			self.company = "_Test Company"
		else:
			self.company = frappe.db.get_value(
				"Account",
				{
					"root_type": "Expense",
					"is_group": 0,
					"company": ["!=", "_Test Company"],
				},
				"company",
			)
		suffix = random_string(8)
		if not hasattr(self.__class__, "_approval_test_users"):
			self.__class__._approval_test_users = (
				self._approval_user("ury-requester-", ["Restaurant Manager"]),
				self._approval_user("ury-approver-", ["Restaurant Manager"]),
			)
		self.requester, self.approver = self.__class__._approval_test_users
		self.branch = make_branch(branch=f"URY Approval {suffix}", company=self.company)
		self.branch2 = make_branch(branch=f"URY Approval Other {suffix}", company=self.company)
		for branch in (self.branch, self.branch2):
			branch.custom_ury_period_admin_role = "Finance Head"
			if not branch.get("user"):
				branch.append("user", {"user": self.requester.name})
				branch.save(ignore_permissions=True)
		self.cost_center = self._make_cost_center(self.branch)
		self.other_cost_center = self._make_cost_center(self.branch2)
		self.account = self._expense_account()

	def _approval_user(self, email_prefix, roles):
		existing = frappe.get_all(
			"User",
			filters={"name": ["like", f"{email_prefix}%@example.com"]},
			order_by="creation desc",
			limit=1,
		)
		if not existing:
			return make_user(f"{email_prefix}{random_string(8)}@example.com", roles)
		user = frappe.get_doc("User", existing[0].name)
		user.enabled = 1
		user.set("roles", [])
		user.save(ignore_permissions=True)
		for role in roles:
			user.add_roles(role)
		return user

	def _make_cost_center(self, branch):
		parent = frappe.db.get_value("Cost Center", {"company": self.company, "is_group": 1}, "name")
		doc = frappe.get_doc(
			{
				"doctype": "Cost Center",
				"cost_center_name": f"URY {random_string(8)}",
				"company": self.company,
				"parent_cost_center": parent,
				"is_group": 0,
				"branch": branch.name,
			}
		).insert(ignore_permissions=True)
		return doc.name

	def _expense_account(self):
		return frappe.db.get_value(
			"Account", {"company": self.company, "root_type": "Expense", "is_group": 0}, "name"
		)

	def _configure(self, control="payment"):
		self.branch.custom_ury_master_approval_control = 1
		if control != "purchase_price":
			self.branch.set(ENABLE_FIELDS[control], 1)
		if control == "backdated":
			self.branch.custom_ury_backdated_lock_day = 5
			self.branch.set("custom_ury_backdated_approval_roles", [])
			self.branch.append("custom_ury_backdated_approval_roles", {"role": "Restaurant Manager"})
			self.branch.append("custom_ury_backdated_approval_roles", {"role": "Finance Head"})
		if control == "expense":
			self.branch.custom_ury_expense_up_to_budget_approval = "Restaurant Manager"
			self.branch.custom_ury_expense_above_budget_approval = "Finance Head"
		if control not in ("backdated", "expense"):
			table = CONTROL_FIELDS.get(control, f"custom_ury_{control}_approval_levels")
			self.branch.set(table, [])
			level_kwargs = {"level": 1, "approver_role": "Restaurant Manager"}
			if control == "payment":
				level_kwargs["threshold"] = 1
			elif control in ("purchase_price", "purchase_total"):
				level_kwargs["payment_limit"] = 1
			self.branch.append(table, level_kwargs)
			level_kwargs = {"level": 2, "approver_role": "Finance Head"}
			if control == "payment":
				level_kwargs["threshold"] = 2
			elif control in ("purchase_price", "purchase_total"):
				level_kwargs["payment_limit"] = 2
			self.branch.append(table, level_kwargs)
		self.branch.save(ignore_permissions=True)

	def _configure_purchase_total(self, thresholds=(100, 200)):
		self.branch.custom_ury_master_approval_control = 1
		self.branch.custom_ury_enable_purchase_approval = 1
		self.branch.set("custom_ury_purchase_approval_levels", [])
		for level, threshold in enumerate(thresholds, 1):
			self.branch.append(
				"custom_ury_purchase_approval_levels",
				{
					"level": level,
					"payment_limit": threshold,
					"approver_role": "Restaurant Manager" if level == 1 else "Finance Head",
				},
			)
		self.branch.save(ignore_permissions=True)

	def _purchase_total_request(self, doc):
		return frappe.get_doc(
			"URY Approval Request",
			{
				"reference_doctype": doc.doctype,
				"reference_name": doc.name,
				"control_type": "purchase_total",
			},
		)

	def _submitted_purchase_order(self, rate=600, item=None, qty=1):
		doc = self._purchase_order(item or make_item(is_stock_item=0), rate)
		doc.items[0].qty = qty
		doc.insert(ignore_permissions=True)
		doc.submit()
		return doc

	def _source(self, amount=1000):
		return frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"company": self.company,
				"payment_type": "Pay",
				"posting_date": nowdate(),
				"base_paid_amount": amount,
				"paid_amount": amount,
				"custom_ury_branch": self.branch.name,
			}
		)

	def _request(self, doc, control="payment", approver=None):
		levels = [{"level": 1, "approver_role": None, "approver_user": (approver or self.approver).name}]
		frappe.set_user(self.requester.name)
		try:
			return request_approval(
				doc, control, self.branch.name, levels=levels, amount=doc.base_paid_amount
			)
		finally:
			frappe.set_user("Administrator")

	def _persisted_advance(self, amount=1000):
		employee = frappe.get_doc(
			{
				"doctype": "Employee",
				"first_name": f"URY {random_string(8)}",
				"company": self.company,
				"status": "Active",
				"gender": "Male",
				"date_of_birth": "1990-01-01",
				"date_of_joining": nowdate(),
			}
		).insert(ignore_permissions=True)
		parent_account = frappe.db.get_value(
			"Account", {"company": self.company, "root_type": "Asset", "is_group": 1}, "name"
		)
		advance_account = frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": f"URY Advance {random_string(8)}",
				"company": self.company,
				"parent_account": parent_account,
				"account_type": "Receivable",
				"is_group": 0,
			}
		).insert(ignore_permissions=True)
		doc = self._advance(amount)
		doc.update(
			{
				"employee": employee.name,
				"purpose": "URY approval integration test",
				"currency": frappe.get_cached_value("Company", self.company, "default_currency"),
				"advance_account": advance_account.name,
			}
		)
		doc.insert(ignore_permissions=True)
		return doc

	def _persisted_bank_payment(
		self, amount, posting_date=None, branch=None, mode_of_payment=None, payment_category=None
	):
		branch = branch or self.branch
		# A customer refund keeps the payment type tied to the mode; a supplier payment would be an advance.
		doc = frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"company": self.company,
				"payment_type": "Pay",
				"party_type": "Customer",
				"party": self._customer(),
				"posting_date": posting_date or nowdate(),
				"paid_from": self._money_account("Cash"),
				"paid_to": self._money_account("Receivable"),
				"paid_amount": amount,
				"received_amount": amount,
				"custom_ury_branch": branch.name,
			}
		)
		if mode_of_payment:
			doc.mode_of_payment = mode_of_payment
		if payment_category:
			doc.custom_ury_payment_category = payment_category
		doc.insert(ignore_permissions=True)
		return doc

	def _customer(self):
		name = f"URY Customer {random_string(8)}"
		return frappe.get_doc({"doctype": "Customer", "customer_name": name}).insert(ignore_permissions=True).name

	def _budget(self, action="Ignore", budget_amount=120000, distribution_frequency="Monthly"):
		fiscal_year = get_fiscal_year(nowdate(), company=self.company)[0]
		doc = frappe.get_doc(
			{
				"doctype": "Budget",
				"company": self.company,
				"budget_against": "Cost Center",
				"cost_center": self.cost_center,
				"account": self.account,
				"from_fiscal_year": fiscal_year,
				"to_fiscal_year": fiscal_year,
				"budget_amount": budget_amount,
				"distribution_frequency": distribution_frequency,
				"applicable_on_booking_actual_expenses": 1,
				"action_if_annual_budget_exceeded": action,
				"action_if_accumulated_monthly_budget_exceeded": action,
			}
		)
		doc.insert(ignore_permissions=True)
		doc.submit()
		return doc

	def _price_control_item(self):
		self._configure("purchase_price")
		self._original_auto_update_price = frappe.db.get_single_value(
			"Stock Settings", "update_existing_price_list_rate"
		)
		self.addCleanup(self._set_auto_update_item_prices, self._original_auto_update_price)
		self._set_auto_update_item_prices(0)
		currency = frappe.get_cached_value("Company", self.company, "default_currency")
		price_list = frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": f"URY Buying {random_string(8)}",
				"currency": currency,
				"buying": 1,
				"enabled": 1,
			}
		).insert(ignore_permissions=True)
		self.price_list = price_list.name
		item = make_item(is_stock_item=0)
		item.custom_ury_enable_price_control = 1
		item.set("custom_ury_price_warning_limits", [])
		item.append(
			"custom_ury_price_warning_limits",
			{
				"branch": self.branch.name,
				"warning_price_limit": 10,
				"enabled": 1,
			},
		)
		item.set("custom_ury_price_approval_limits", [])
		for level, limit in ((1, 20), (2, 30)):
			item.append(
				"custom_ury_price_approval_limits",
				{
					"level": level,
					"approval_price_limit": limit,
					"approver_role": "Restaurant Manager",
				},
			)
		item.save(ignore_permissions=True)
		self.item_price = frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item.name,
				"price_list": price_list.name,
				"buying": 1,
				"currency": currency,
				"uom": item.stock_uom,
				"price_list_rate": 100,
				"valid_from": nowdate(),
			}
		).insert(ignore_permissions=True)
		return item

	def _set_auto_update_item_prices(self, enabled):
		frappe.db.set_single_value("Stock Settings", "update_existing_price_list_rate", enabled)
		frappe.clear_cache(doctype="Stock Settings")

	def _purchase_order(self, item, rate):
		supplier_group = frappe.db.get_value("Supplier Group", {"is_group": 0}, "name")
		supplier = frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_name": f"URY Supplier {random_string(8)}",
				"supplier_group": supplier_group,
			}
		).insert(ignore_permissions=True)
		return frappe.get_doc(
			{
				"doctype": "Purchase Order",
				"company": self.company,
				"supplier": supplier.name,
				"transaction_date": nowdate(),
				"transaction_time": "01:29:04.308151",
				"schedule_date": nowdate(),
				"currency": frappe.get_cached_value("Company", self.company, "default_currency"),
				"conversion_rate": 1,
				"buying_price_list": getattr(self, "price_list", "Standard Buying"),
				"plc_conversion_rate": 1,
				"custom_ury_branch": self.branch.name,
				"items": [
					{
						"item_code": item.name,
						"qty": 1,
						"uom": item.stock_uom,
						"stock_uom": item.stock_uom,
						"conversion_factor": 1,
						"rate": rate,
						"schedule_date": nowdate(),
						"expense_account": self.account,
						"cost_center": self.cost_center,
					}
				],
			}
		)

	def _purchase_invoice(self, item, rate, branch=None):
		return frappe.get_doc(
			{
				"doctype": "Purchase Invoice",
				"company": self.company,
				"supplier": self._supplier().name,
				"posting_date": nowdate(),
				"bill_date": nowdate(),
				"due_date": nowdate(),
				"currency": frappe.get_cached_value("Company", self.company, "default_currency"),
				"conversion_rate": 1,
				"buying_price_list": getattr(self, "price_list", "Standard Buying"),
				"plc_conversion_rate": 1,
				"custom_ury_branch": (branch or self.branch).name,
				"items": [
					{
						"item_code": item.name,
						"qty": 1,
						"uom": item.stock_uom,
						"stock_uom": item.stock_uom,
						"conversion_factor": 1,
						"rate": rate,
						"expense_account": self.account,
						"cost_center": self.cost_center,
					}
				],
			}
		)

	def _advance(self, amount, name=None):
		return frappe.get_doc(
			{
				"doctype": "Employee Advance",
				"company": self.company,
				"posting_date": nowdate(),
				"advance_amount": amount,
				"custom_ury_branch": self.branch.name,
				"custom_ury_expense_account": self.account,
				"custom_ury_cost_center": self.cost_center,
			}
		)

	def _configure_payment_branch(self, branch, threshold):
		branch.custom_ury_master_approval_control = 1
		branch.custom_ury_enable_payment_approval = 1
		branch.custom_ury_default_bank_threshold = threshold
		branch.custom_ury_cash_approver_role = "Finance Head"
		branch.custom_ury_advance_approver_role = "Finance Head"
		branch.set("custom_ury_payment_approval_levels", [])
		branch.append(
			"custom_ury_payment_approval_levels",
			{"level": 1, "payment_type": "Bank", "threshold": 1, "approver_role": "Restaurant Manager"},
		)
		branch.append(
			"custom_ury_payment_approval_levels",
			{"level": 2, "payment_type": "Bank", "threshold": threshold + 1, "approver_role": "Finance Head"},
		)
		branch.save(ignore_permissions=True)

	def _payment_request(self, doc):
		rows = frappe.get_all(
			"URY Approval Request",
			filters={
				"reference_doctype": doc.doctype,
				"reference_name": doc.name,
				"control_type": "payment",
			},
			order_by="creation desc",
			limit=1,
		)
		return frappe.get_doc("URY Approval Request", rows[0].name)

	def _supplier(self):
		supplier_group = frappe.db.get_value("Supplier Group", {"is_group": 0}, "name")
		return frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_name": f"URY Audit Supplier {random_string(8)}",
				"supplier_group": supplier_group,
			}
		).insert(ignore_permissions=True)

	def _submitted_purchase_invoice(self, amount, supplier=None):
		item = make_item(is_stock_item=0)
		doc = frappe.get_doc(
			{
				"doctype": "Purchase Invoice",
				"company": self.company,
				"supplier": supplier or self._supplier().name,
				"posting_date": nowdate(),
				"bill_date": nowdate(),
				"due_date": nowdate(),
				"currency": frappe.get_cached_value("Company", self.company, "default_currency"),
				"conversion_rate": 1,
				"custom_ury_branch": self.branch.name,
				"items": [
					{
						"item_code": item.name,
						"qty": 1,
						"uom": item.stock_uom,
						"stock_uom": item.stock_uom,
						"conversion_factor": 1,
						"rate": amount,
						"expense_account": self.account,
						"cost_center": self.cost_center,
					}
				],
			}
		).insert(ignore_permissions=True)
		doc.submit()
		return doc

	def _book_actual_expense(self, amount):
		bank = frappe.db.get_value(
			"Account", {"company": self.company, "account_type": "Cash", "is_group": 0}, "name"
		)
		doc = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"voucher_type": "Journal Entry",
				"company": self.company,
				"branch": self.branch.name,
				"posting_date": nowdate(),
				"accounts": [
					{
						"account": self.account,
						"debit_in_account_currency": amount,
						"cost_center": self.cost_center,
					},
					{"account": bank, "credit_in_account_currency": amount, "cost_center": self.cost_center},
				],
			}
		).insert(ignore_permissions=True)
		doc.submit()
		return doc

	def _money_account(self, account_type="Cash"):
		account = frappe.db.get_value(
			"Account",
			{
				"company": self.company,
				"account_type": account_type,
				"account_currency": frappe.get_cached_value("Company", self.company, "default_currency"),
				"is_group": 0,
			},
			"name",
		)
		self.assertTrue(account)
		return account

	def _journal(self, voucher_type, debit, amount, credit_account=None, posting_date=None):
		return frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"voucher_type": voucher_type,
				"company": self.company,
				"branch": self.branch.name,
				"posting_date": posting_date or nowdate(),
				"cheque_no": "TEST-REF",
				"cheque_date": nowdate(),
				"accounts": [
					{"debit_in_account_currency": amount, "cost_center": self.cost_center, **debit},
					{
						"account": credit_account or self._money_account(),
						"credit_in_account_currency": amount,
						"cost_center": self.cost_center,
					},
				],
			}
		)

	def _supplier_line(self, invoice=None):
		line = {
			"account": frappe.get_cached_value("Company", self.company, "default_payable_account"),
			"party_type": "Supplier",
			"party": invoice.supplier if invoice else self._supplier().name,
		}
		if invoice:
			line.update({"reference_type": invoice.doctype, "reference_name": invoice.name})
		return line

	def _configure_journal_payment(self):
		self.approver.add_roles("Restaurant Manager", "Finance Head")
		self.branch.custom_ury_master_approval_control = 1
		self.branch.custom_ury_enable_payment_approval = 1
		self.branch.set("custom_ury_payment_approval_levels", [])
		for level, limit, role in ((1, 1000, "Restaurant Manager"), (2, 5000, "Finance Head")):
			self.branch.append(
				"custom_ury_payment_approval_levels",
				{"level": level, "threshold": limit, "approver_role": role},
			)
		self.branch.save(ignore_permissions=True)

	def _has_payment_request(self, doc):
		return bool(
			frappe.db.exists(
				"URY Approval Request", {"reference_name": doc.name, "control_type": "payment"}
			)
		)

	def test_journal_payment_routes_by_amount_and_blocks_until_approved(self):
		self._configure_journal_payment()
		for voucher_type in ("Cash Entry", "Bank Entry", "Credit Card Entry", "Journal Entry"):
			for amount, role in ((999.99, None), (1000, "Restaurant Manager"), (5000, "Finance Head")):
				with self.subTest(voucher_type=voucher_type, amount=amount):
					doc = self._journal(voucher_type, self._supplier_line(), amount)
					doc.insert(ignore_permissions=True)
					if not role:
						self.assertFalse(self._has_payment_request(doc))
						doc.submit()
						continue
					request = self._payment_request(doc)
					self.assertEqual(json.loads(request.approval_plan)[0]["approver_role"], role)
					self.assertEqual(request.requested_amount, amount)
					with self.assertRaisesRegex(frappe.PermissionError, "Payment approval is required"):
						doc.submit()
					self._approve(request)
					doc.reload()
					doc.submit()
					self.assertEqual(doc.docstatus, 1)

	def test_journal_without_payment_needs_no_payment_approval(self):
		self._configure_journal_payment()
		cash = self._money_account()
		cases = {
			"expense": self._journal("Journal Entry", {"account": self.account}, 9000),
			"transfer": self._journal("Bank Entry", {"account": cash}, 9000, credit_account=cash),
			"money received": self._journal("Cash Entry", {"account": cash}, 9000, self.account),
		}
		for label, doc in cases.items():
			with self.subTest(label):
				doc.insert(ignore_permissions=True)
				self.assertFalse(self._has_payment_request(doc))

	def test_cash_entry_for_an_expense_needs_payment_approval(self):
		self._configure_journal_payment()
		doc = self._journal("Cash Entry", {"account": self.account}, 1500).insert(ignore_permissions=True)
		self.assertEqual(self._payment_request(doc).requested_amount, 1500)

	def test_journal_payment_type_follows_the_money_account(self):
		cash = self._journal("Journal Entry", self._supplier_line(), 10).insert(ignore_permissions=True)
		self.assertEqual(get_payment_type(cash), "Cash")
		bank = self._journal("Bank Entry", self._supplier_line(), 10)
		bank.accounts[1].account = self._money_account("Bank")
		bank.insert(ignore_permissions=True)
		self.assertEqual(get_payment_type(bank), "Bank")
		cash.accounts[0].is_advance = "Yes"
		self.assertEqual(get_payment_type(cash), "Supplier Advance")

	def test_journal_and_payment_entries_on_one_bill_are_added_up(self):
		self._configure_journal_payment()
		invoice = self._submitted_purchase_invoice(2000)
		first = self._journal("Cash Entry", self._supplier_line(invoice), 800).insert(ignore_permissions=True)
		self.assertFalse(self._has_payment_request(first))
		first.submit()
		frappe.db.commit()
		second = self._journal("Cash Entry", self._supplier_line(invoice), 700)
		second.insert(ignore_permissions=True)
		self.assertEqual(
			json.loads(self._payment_request(second).details)["invoice_exposures"][0]["cumulative_amount"], 1500
		)
		payment = self._linked_payment(invoice, 700, 700)
		payment.reference_no = "TEST-REF"
		payment.reference_date = nowdate()
		payment.insert(ignore_permissions=True)
		self.assertTrue(self._has_payment_request(payment))

	def test_rejected_and_edited_journal_payment_cannot_be_submitted(self):
		self._configure_journal_payment()
		doc = self._journal("Cash Entry", self._supplier_line(), 1000).insert(ignore_permissions=True)
		request = self._payment_request(doc)
		self._approve(request)
		doc.reload()
		doc.accounts[0].debit_in_account_currency = doc.accounts[1].credit_in_account_currency = 1200
		doc.save(ignore_permissions=True)
		self.assertEqual(request.reload().status, "Invalidated")
		second = self._payment_request(doc)
		frappe.set_user(self.approver.name)
		self.addCleanup(frappe.set_user, "Administrator")
		decide_approval(second.name, "reject", "Not needed")
		frappe.set_user("Administrator")
		doc.reload()
		with self.assertRaises(frappe.PermissionError):
			doc.submit()

	def test_backdated_journal_request_shows_total_debit(self):
		self._configure("backdated")
		old_date = add_days(get_first_day(add_months(nowdate(), -1)), 14)
		self.branch.custom_ury_backdated_lock_day = 1
		self.branch.save(ignore_permissions=True)
		doc = self._journal("Journal Entry", {"account": self.account}, 500, posting_date=old_date)
		doc.insert(ignore_permissions=True)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": doc.name, "control_type": "backdated"}
		)
		self.assertEqual(request.requested_amount, 500)

	def _linked_payment(self, invoice, paid_amount, allocated_amount):
		doc = get_payment_entry(invoice.doctype, invoice.name)
		doc.paid_amount = paid_amount
		doc.references[0].allocated_amount = allocated_amount
		doc.custom_ury_branch = self.branch.name
		return doc

	def _approve(self, request, approver=None):
		frappe.set_user((approver or self.approver).name)
		try:
			request.reload()
			while request.status in ("Pending", "Changes Requested"):
				decide_approval(request.name, "approve")
				request.reload()
		finally:
			frappe.set_user("Administrator")
		request.reload()

	def test_repeated_save_reuses_open_request_and_notifies_once(self):
		doc = self._source()
		request = self._request(doc)
		initial_notifications = frappe.db.count(
			"Notification Log",
			{"document_type": request.reference_doctype, "document_name": request.reference_name},
		)
		frappe.set_user(self.approver.name)
		try:
			again = request_approval(
				doc,
				"payment",
				self.branch.name,
				levels=[{"level": 1, "approver_role": None, "approver_user": self.approver.name}],
				amount=doc.base_paid_amount,
			)
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(again.requester, self.requester.name)
		self.assertEqual(request.name, again.name)
		self.assertEqual(frappe.db.count("URY Approval Request", {"reference_name": doc.name}), 1)
		self.assertEqual(
			frappe.db.count(
				"Notification Log",
				{"document_type": request.reference_doctype, "document_name": request.reference_name},
			),
			initial_notifications,
		)

	def test_unauthorized_approval_is_blocked(self):
		doc = self._source()
		request = self._request(doc, approver=self.approver)
		plain_user = self._approval_user("ury-plain-approver-", [])
		frappe.set_user(plain_user.name)
		with self.assertRaises(frappe.PermissionError):
			decide_approval(request.name, "approve")

	def test_self_approval_is_allowed_when_user_has_approver_role(self):
		request = self._request(self._source(), approver=self.requester)
		self.requester.add_roles("Restaurant Manager")
		frappe.set_user(self.requester.name)
		decide_approval(request.name, "approve")
		request.reload()
		self.assertEqual(request.status, "Approved")

	def test_employee_advance_actions_follow_current_approval_role(self):
		self._configure("payment")
		self._configure("expense")
		self.approver.add_roles("Restaurant Manager", "Finance Head", "Expense Approver")
		self._budget(budget_amount=10000, distribution_frequency="Yearly")
		frappe.set_user(self.requester.name)
		doc = self._persisted_advance(4000)
		expense = frappe.get_doc(
			"URY Approval Request", {"reference_name": doc.name, "control_type": "expense"}
		)
		self.assertEqual(json.loads(expense.approval_plan)[0]["approver_role"], "Restaurant Manager")

		frappe.set_user(self.approver.name)
		views = {row["control_type"]: row for row in get_document_approvals(doc.doctype, doc.name)}
		self.assertTrue(views["expense"]["can_decide"])
		self.assertEqual(views["expense"]["status"], "Pending")
		self.assertTrue(views["payment"]["can_decide"])
		self.assertEqual(views["payment"]["approver_role"], "Finance Head")

		decide_approval(views["expense"]["name"], "approve")
		decide_approval(views["payment"]["name"], "approve")
		views = {row["control_type"]: row for row in get_document_approvals(doc.doctype, doc.name)}
		self.assertTrue(all(row["status"] == "Approved" for row in views.values()))
		self.assertFalse(any(row["can_decide"] for row in views.values()))

	def test_all_approval_source_doctypes_have_desk_approval_controls(self):
		doctype_js = frappe.get_hooks("doctype_js")
		for doctype in (
			"Purchase Receipt",
			"Purchase Invoice",
			"Payment Entry",
			"Employee Advance",
			"Expense Claim",
			"Material Request",
			"Journal Entry",
			"POS Invoice",
			"Sales Invoice",
			"Stock Entry",
			"Stock Reconciliation",
		):
			with self.subTest(doctype=doctype):
				self.assertIn("public/js/approval_documents.js", doctype_js.get(doctype, []))
		self.assertNotIn("public/js/approval_documents.js", doctype_js.get("Purchase Order", []))

	def test_document_approval_status_shows_actions_only_to_current_approver(self):
		self._configure_purchase_total()
		self.requester.add_roles("Accounts User")
		self.approver.add_roles("Finance Head", "Accounts User")
		doc = self._purchase_invoice(make_item(is_stock_item=0), 200).insert(ignore_permissions=True)

		frappe.set_user(self.requester.name)
		requester_view = get_document_approvals(doc.doctype, doc.name)
		self.assertEqual(len(requester_view), 1)
		self.assertFalse(requester_view[0]["can_decide"])

		frappe.set_user(self.approver.name)
		approver_view = get_document_approvals(doc.doctype, doc.name)
		self.assertTrue(approver_view[0]["can_decide"])
		self.assertEqual(approver_view[0]["approver_role"], "Finance Head")
		self.assertEqual(approver_view[0]["current_level"], 2)

		decide_approval(approver_view[0]["name"], "approve")
		approved_view = get_document_approvals(doc.doctype, doc.name)
		self.assertEqual(approved_view[0]["status"], "Approved")
		self.assertFalse(approved_view[0]["is_open"])
		self.assertFalse(approved_view[0]["can_decide"])

	def test_document_approval_status_allows_self_approval_for_requester_with_role(self):
		self._configure_purchase_total()
		self.approver.add_roles("Finance Head", "Accounts User")
		item = make_item(is_stock_item=0)
		frappe.set_user(self.approver.name)
		doc = self._purchase_invoice(item, 125).insert(ignore_permissions=True)
		approvals = get_document_approvals(doc.doctype, doc.name)
		self.assertTrue(approvals[0]["can_decide"])
		self.assertTrue(approvals[0]["is_requester"])

	def test_document_approval_status_requires_document_read_permission(self):
		self._configure_purchase_total()
		doc = self._purchase_invoice(make_item(is_stock_item=0), 125).insert(ignore_permissions=True)
		plain_user = self._approval_user("ury-plain-requester-", [])
		frappe.set_user(plain_user.name)
		with self.assertRaises(frappe.PermissionError):
			get_document_approvals(doc.doctype, doc.name)

	def test_draft_purchase_invoice_owner_can_edit_while_approval_pending(self):
		self._configure_purchase_total()
		self.requester.add_roles("Accounts User")
		item = make_item(is_stock_item=0)
		frappe.set_user(self.requester.name)
		try:
			doc = self._purchase_invoice(item, 200).insert()
		finally:
			frappe.set_user("Administrator")
		request = self._purchase_total_request(doc)
		self.assertEqual(request.status, "Pending")

		frappe.set_user(self.requester.name)
		try:
			doc.items[0].qty = 2
			doc.save()
		finally:
			frappe.set_user("Administrator")
		doc.reload()
		self.assertEqual(doc.docstatus, 0)
		self.assertEqual(doc.items[0].qty, 2)
		with self.assertRaises(frappe.PermissionError):
			doc.submit()

	def test_draft_purchase_receipt_owner_can_edit_while_approval_pending(self):
		self._configure_purchase_total()
		self.requester.add_roles("Purchase User")
		po = self._submitted_purchase_order()
		frappe.set_user(self.requester.name)
		try:
			doc = make_purchase_receipt_from_order(po.name)
			doc.insert()
		finally:
			frappe.set_user("Administrator")
		request = self._purchase_total_request(doc)
		self.assertEqual(request.status, "Pending")

		frappe.set_user(self.requester.name)
		try:
			doc.items[0].qty = 2
			doc.items[0].received_qty = 2
			doc.save()
		finally:
			frappe.set_user("Administrator")
		doc.reload()
		self.assertEqual(doc.docstatus, 0)
		self.assertEqual(doc.items[0].qty, 2)
		with self.assertRaises(frappe.PermissionError):
			doc.submit()

	def test_document_approval_status_returns_independent_latest_controls(self):
		self._configure_purchase_total()
		self.approver.add_roles("Finance Head", "Accounts User")
		doc = self._purchase_invoice(make_item(is_stock_item=0), 125).insert(ignore_permissions=True)
		request_approval(
			doc,
			"purchase_price",
			self.branch.name,
			levels=[{"level": 2, "approver_role": "Finance Head", "approver_user": None}],
			amount=doc.base_grand_total,
		)

		frappe.set_user(self.approver.name)
		requests = get_document_approvals(doc.doctype, doc.name)
		self.assertEqual(
			{request["control_type"] for request in requests},
			{"purchase_total", "purchase_price"},
		)
		self.assertTrue(all(request["can_decide"] for request in requests))

	def test_changed_amount_invalidates_approval(self):
		doc = self._source()
		request = self._request(doc)
		frappe.set_user(self.approver.name)
		decide_approval(request.name, "approve")
		frappe.set_user("Administrator")
		doc.base_paid_amount += 1
		new_request = self._request(doc)
		request.reload()
		self.assertEqual(request.status, "Invalidated")
		self.assertEqual(new_request.status, "Pending")
		self.assertNotEqual(request.name, new_request.name)

	def test_submit_lifecycle_changes_do_not_invalidate_approval(self):
		doc = self._source()
		request = self._request(doc)
		frappe.set_user(self.approver.name)
		decide_approval(request.name, "approve")
		doc.docstatus = 1
		doc.status = "Submitted"
		self.assertEqual(assert_approved(doc, "payment").name, request.name)

	def test_employee_advance_payment_fields_do_not_invalidate_draft_approval(self):
		doc = self._advance(1000)
		frappe.set_user(self.requester.name)
		request = request_approval(
			doc,
			"payment",
			self.branch.name,
			levels=[{"level": 1, "approver_role": None, "approver_user": self.approver.name}],
			amount=doc.advance_amount,
		)
		frappe.set_user(self.approver.name)
		decide_approval(request.name, "approve")
		doc.docstatus = 1
		doc.status = "Paid"
		doc.advance_account = "Native Advance Account"
		doc.paid_amount = doc.advance_amount
		self.assertEqual(assert_approved(doc, "payment").name, request.name)

	def test_multiple_controls_are_independent(self):
		doc = self._source()
		payment = self._request(doc, "payment")
		expense = self._request(doc, "expense")
		frappe.set_user(self.approver.name)
		decide_approval(payment.name, "approve")
		expense.reload()
		self.assertEqual(expense.status, "Pending")

	def test_real_advance_requires_independent_draft_approvals_before_submit(self):
		self._configure("payment")
		self._configure("expense")
		self.branch.set("custom_ury_payment_approval_levels", [])
		self.branch.append(
			"custom_ury_payment_approval_levels",
			{
				"level": 1,
				"payment_type": "Employee Advance",
				"threshold": 1,
				"approver_role": "Restaurant Manager",
			},
		)
		self.branch.save(ignore_permissions=True)
		self._budget()
		doc = self._persisted_advance(1000)
		requests = {
			row.control_type: row
			for row in frappe.get_all(
				"URY Approval Request",
				filters={"reference_doctype": doc.doctype, "reference_name": doc.name},
				fields=["name", "control_type", "status"],
			)
		}
		self.assertEqual(set(requests), {"payment", "expense"})
		self.assertEqual(
			len(json.loads(frappe.get_doc("URY Approval Request", requests["expense"].name).approval_plan)), 1
		)
		with self.assertRaises(frappe.PermissionError):
			doc.submit()
		doc.reload()
		frappe.set_user(self.approver.name)
		decide_approval(requests["payment"].name, "approve")
		frappe.set_user("Administrator")
		with self.assertRaises(frappe.PermissionError):
			doc.submit()
		doc.reload()
		frappe.set_user(self.approver.name)
		decide_approval(requests["expense"].name, "approve")
		frappe.set_user("Administrator")
		doc.submit()
		self.assertEqual(doc.docstatus, 1)
		reservation = frappe.get_doc("URY Budget Reservation", {"reference_name": doc.name})
		self.assertEqual(reservation.status, "Consumed")
		doc.cancel()
		reservation.reload()
		self.assertEqual(reservation.status, "Released")

	def test_concurrent_expenses_do_not_share_available_budget(self):
		self._configure("expense")
		budget = self._budget(budget_amount=40000, distribution_frequency="Yearly")
		request_names = []
		self.addCleanup(self._cleanup_concurrent_fixtures, budget.name, request_names)
		frappe.db.commit()
		site = frappe.local.site
		current_levels = []

		def create_expense():
			frappe.init(site, force=True)
			frappe.connect()
			try:
				frappe.set_user("Administrator")
				doc = self._advance(30000)
				budget_control.validate(doc)
				request = frappe.get_doc(
					"URY Approval Request", {"reference_name": doc.name, "control_type": "expense"}
				)
				request_names.append(request.name)
				current_levels.append(request.current_level)
				with self.assertRaises(frappe.PermissionError):
					budget_control.before_submit(doc)
				frappe.db.commit()
			except Exception:
				frappe.db.rollback()
				raise
			finally:
				frappe.destroy()

		with ThreadPoolExecutor(max_workers=2) as executor:
			futures = [executor.submit(create_expense) for _ in range(2)]
			for future in futures:
				future.result(timeout=30)
		self.assertEqual(sorted(current_levels), [1, 1])

	def _cleanup_concurrent_fixtures(self, budget_name, request_names):
		frappe.set_user("Administrator")
		if request_names:
			reference_names = frappe.get_all(
				"URY Approval Request",
				filters={"name": ["in", request_names]},
				pluck="reference_name",
			)
			frappe.db.delete("Notification Log", {"document_name": ["in", reference_names]})
			frappe.db.delete("URY Approval Log", {"approval_request": ["in", request_names]})
			frappe.db.delete("URY Approval Request", {"name": ["in", request_names]})
		frappe.db.delete("URY Budget Reservation", {"budget": budget_name})
		if frappe.db.exists("Budget", budget_name):
			budget = frappe.get_doc("Budget", budget_name)
			if budget.docstatus == 1:
				budget.cancel()
			budget.delete(force=True, ignore_permissions=True)
		for doctype, names in (
			("Cost Center", [self.cost_center, self.other_cost_center]),
			("Branch", [self.branch.name, self.branch2.name]),
		):
			for name in names:
				if frappe.db.exists(doctype, name):
					frappe.delete_doc(doctype, name, force=True, ignore_permissions=True)
		frappe.db.commit()

	def test_disabled_feature_preserves_pending_request(self):
		self._configure("payment")
		self.branch.set("custom_ury_payment_approval_levels", [])
		self.branch.append(
			"custom_ury_payment_approval_levels",
			{"level": 1, "payment_type": "Bank", "threshold": 1, "approver_role": "Restaurant Manager"},
		)
		self.branch.save(ignore_permissions=True)
		doc = self._source(99999)
		payments.validate(doc)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": doc.name, "control_type": "payment"}
		)
		original_hash = request.document_version_hash
		self.branch.custom_ury_enable_payment_approval = 0
		self.branch.save(ignore_permissions=True)
		doc.base_paid_amount = 100001
		payments.validate(doc)
		request.reload()
		self.assertEqual(request.status, "Pending")
		self.assertEqual(request.document_version_hash, original_hash)
		self.assertEqual(len(self.branch.custom_ury_payment_approval_levels), 1)

	def test_payment_limit_boundaries(self):
		self.branch.set("custom_ury_payment_approval_levels", [])
		for level, threshold, role in ((1, 100000, "Restaurant Manager"), (2, 100001, "Finance Head")):
			self.branch.append(
				"custom_ury_payment_approval_levels",
				{"level": level, "payment_type": "Bank", "threshold": threshold, "approver_role": role},
			)
		doc = self._source(99999)
		self.assertEqual(get_payment_levels(self.branch, doc), [])
		for amount, role in (
			(100000, "Restaurant Manager"),
			(100001, "Finance Head"),
		):
			doc = self._source(amount)
			self.assertEqual(get_payment_levels(self.branch, doc)[-1]["approver_role"], role)

	def test_payment_entry_needs_approval_only_when_money_goes_out(self):
		self._configure("payment")
		self.branch.custom_ury_default_bank_threshold = 1000
		self.branch.custom_ury_default_payment_approver_role = "Finance Head"
		self.branch.save(ignore_permissions=True)
		doc = self._persisted_bank_payment(5000)
		self.assertEqual(self._payment_request(doc).status, "Pending")

		doc.update(
			{"payment_type": "Receive", "paid_from": doc.paid_to, "paid_to": doc.paid_from, "party_balance": 0}
		)
		doc.save(ignore_permissions=True)
		self.assertEqual(self._payment_request(doc).status, "Invalidated")
		doc.submit()
		self.assertEqual(doc.docstatus, 1)

	def test_real_bank_payment_limit_boundaries(self):
		self._configure("payment")
		self.branch.set("custom_ury_payment_approval_levels", [])
		for level, threshold, role in ((1, 100000, "Restaurant Manager"), (2, 100001, "Finance Head")):
			self.branch.append(
				"custom_ury_payment_approval_levels",
				{"level": level, "payment_type": "Bank", "threshold": threshold, "approver_role": role},
			)
		self.branch.save(ignore_permissions=True)
		doc = self._persisted_bank_payment(99999)
		self.assertFalse(
			frappe.db.exists("URY Approval Request", {"reference_name": doc.name, "control_type": "payment"})
		)
		for amount, role in (
			(100000, "Restaurant Manager"),
			(100001, "Finance Head"),
		):
			doc = self._persisted_bank_payment(amount)
			request = frappe.get_doc(
				"URY Approval Request", {"reference_name": doc.name, "control_type": "payment"}
			)
			self.assertEqual(json.loads(request.approval_plan)[-1]["approver_role"], role)
			self.assertEqual(
				request.document_version_hash, document_hash(frappe.get_doc(doc.doctype, doc.name))
			)
			if amount == 100000:
				frappe.set_user(self.approver.name)
				decide_approval(request.name, "approve")
				frappe.set_user("Administrator")
				doc.submit()
				self.assertEqual(doc.docstatus, 1)

	def test_audit_branch_specific_bank_and_cash_payment_routing(self):
		self._configure_payment_branch(self.branch, 100000)
		self._configure_payment_branch(self.branch2, 50000)
		for amount, expected_role in (
			(80000, "Restaurant Manager"),
			(100000, "Restaurant Manager"),
			(120000, "Finance Head"),
		):
			with self.subTest(branch="A", amount=amount):
				request = self._payment_request(self._persisted_bank_payment(amount))
				self.assertEqual(json.loads(request.approval_plan)[-1]["approver_role"], expected_role)
		for amount, expected_role in ((50000, "Restaurant Manager"), (75000, "Finance Head")):
			with self.subTest(branch="B", amount=amount):
				request = self._payment_request(self._persisted_bank_payment(amount, branch=self.branch2))
				self.assertEqual(json.loads(request.approval_plan)[-1]["approver_role"], expected_role)
		self.branch.custom_ury_default_bank_threshold = 90000
		self.branch.save(ignore_permissions=True)
		branch_b_payment = self._persisted_bank_payment(75000, branch=self.branch2)
		self.assertEqual(
			json.loads(self._payment_request(branch_b_payment).approval_plan)[-1]["approver_role"],
			"Finance Head",
		)
		cash_mode = frappe.get_doc(
			{
				"doctype": "Mode of Payment",
				"mode_of_payment": f"URY Audit Cash {random_string(6)}",
				"type": "Cash",
				"enabled": 1,
			}
		).insert(ignore_permissions=True)
		for amount in (100000, 120000):
			with self.subTest(payment_type="Cash", amount=amount):
				payment = self._persisted_bank_payment(amount, mode_of_payment=cash_mode.name)
				self.assertEqual(
					json.loads(self._payment_request(payment).approval_plan)[-1]["approver_role"],
					"Finance Head",
				)
		below_cash = self._persisted_bank_payment(5000, mode_of_payment=cash_mode.name)
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request",
				{"reference_name": below_cash.name, "control_type": "payment"},
			)
		)

	def test_audit_employee_advance_uses_default_finance_head(self):
		self._configure_payment_branch(self.branch, 100000)
		doc = self._persisted_advance(100000)
		request = self._payment_request(doc)
		self.assertEqual(
			json.loads(request.approval_plan),
			[{"level": 1, "approver_role": "Finance Head", "approver_user": None}],
		)
		with self.assertRaises(frappe.PermissionError):
			doc.submit()
		doc.reload()
		self.approver.add_roles("Finance Head")
		self._approve(request)
		doc.submit()
		self.assertEqual(doc.docstatus, 1)

	def test_supplier_advance_uses_default_finance_head_without_changing_normal_supplier_payments(self):
		self._configure_payment_branch(self.branch, 100000)
		supplier = self._supplier()
		paid_from = frappe.db.get_value(
			"Account", {"company": self.company, "account_type": "Bank", "is_group": 0}, "name"
		)
		paid_to = frappe.db.get_value(
			"Account", {"company": self.company, "account_type": "Payable", "is_group": 0}, "name"
		)
		doc = frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"company": self.company,
				"payment_type": "Pay",
				"posting_date": nowdate(),
				"party_type": "Supplier",
				"party": supplier.name,
				"paid_from": paid_from,
				"paid_to": paid_to,
				"paid_amount": 100000,
				"received_amount": 100000,
				"reference_no": f"URY-ADV-{random_string(8)}",
				"reference_date": nowdate(),
				"custom_ury_branch": self.branch.name,
			}
		).insert(ignore_permissions=True)
		self.assertEqual(doc.unallocated_amount, 100000)
		self.assertEqual(
			json.loads(self._payment_request(doc).approval_plan)[-1]["approver_role"],
			"Finance Head",
		)

		invoice = self._submitted_purchase_invoice(5000)
		normal_payment = self._linked_payment(invoice, 5000, 5000).insert(ignore_permissions=True)
		self.assertEqual(normal_payment.unallocated_amount, 0)
		self.assertEqual(
			json.loads(self._payment_request(normal_payment).approval_plan)[-1]["approver_role"],
			"Restaurant Manager",
		)

	def test_purchase_order_payment_is_a_supplier_advance(self):
		self._configure_payment_branch(self.branch, 100000)
		item = make_item(is_stock_item=0)
		order = self._purchase_order(item, 100000)
		order.insert(ignore_permissions=True)
		order.submit()
		payment = self._linked_payment(order, 100000, 100000).insert(ignore_permissions=True)
		self.assertEqual(payment.references[0].reference_doctype, "Purchase Order")
		self.assertEqual(payment.unallocated_amount, 0)
		self.assertEqual(
			json.loads(self._payment_request(payment).approval_plan)[-1]["approver_role"],
			"Finance Head",
		)

	def test_statutory_and_utility_categories_use_configured_rules(self):
		self._configure_payment_branch(self.branch, 100000)
		for category in ("Statutory", "Electricity", "Internet", "Utility"):
			self.branch.append(
				"custom_ury_payment_approval_levels",
				{"level": 1, "payment_type": category, "threshold": 1, "approver_role": "Finance Head"},
			)
		self.branch.save(ignore_permissions=True)
		for category, amount in (
			("Electricity", 2000),
			("Electricity", 50000),
			("Internet", 1000),
			("Internet", 25000),
			("Statutory", 3000),
			("Utility", 4000),
		):
			with self.subTest(category=category, amount=amount):
				payment = self._persisted_bank_payment(amount, payment_category=category)
				self.assertEqual(
					json.loads(self._payment_request(payment).approval_plan)[-1]["approver_role"],
					"Finance Head",
				)
		normal_bank = self._persisted_bank_payment(5000)
		self.assertEqual(
			json.loads(self._payment_request(normal_bank).approval_plan)[-1]["approver_role"],
			"Restaurant Manager",
		)

	def test_invoice_excess_uses_unallocated_supplier_advance_and_finance_head(self):
		self._configure_payment_branch(self.branch, 100000)
		self.approver.add_roles("Finance Head")
		invoice = self._submitted_purchase_invoice(100000)
		overallocated = self._linked_payment(invoice, 105000, 105000)
		with self.assertRaises(frappe.ValidationError):
			overallocated.insert(ignore_permissions=True)
		self.assertFalse(frappe.db.exists("URY Approval Request", {"reference_name": overallocated.name}))
		doc = self._linked_payment(invoice, 105000, 100000).insert(ignore_permissions=True)
		self.assertEqual(doc.unallocated_amount, 5000)
		request = self._payment_request(doc)
		self.assertEqual(json.loads(request.approval_plan)[-1]["approver_role"], "Finance Head")
		with self.assertRaises(frappe.PermissionError):
			doc.submit()
		self._approve(request)
		doc.submit()
		self.assertEqual(doc.docstatus, 1)
		self.assertEqual(invoice.reload().outstanding_amount, 0)

	def test_payment_native_remark_formatting_preserves_approval_but_real_edits_do_not(self):
		self._configure_payment_branch(self.branch, 100000)
		invoice = self._submitted_purchase_invoice(30000)
		payment = self._linked_payment(invoice, 1000, 1000).insert(ignore_permissions=True)
		request = self._payment_request(payment)
		self._approve(request)
		frappe.db.commit()
		reloaded = frappe.get_doc("Payment Entry", payment.name)
		reloaded.submit()
		self.assertEqual(reloaded.docstatus, 1)

		edited = self._linked_payment(invoice, 1000, 1000).insert(ignore_permissions=True)
		edited_request = self._payment_request(edited)
		self._approve(edited_request)
		reloaded_edit = frappe.get_doc("Payment Entry", edited.name)
		reloaded_edit.remarks = f"{reloaded_edit.remarks}\nChanged after approval"
		self.assertNotEqual(document_hash(reloaded_edit), edited_request.document_version_hash)

	def test_split_payments_use_per_invoice_cumulative_threshold(self):
		self._configure_payment_branch(self.branch, 20000)
		invoice = self._submitted_purchase_invoice(30000)
		first = self._linked_payment(invoice, 15000, 15000).insert(ignore_permissions=True)
		first_request = self._payment_request(first)
		self.assertEqual(json.loads(first_request.approval_plan)[-1]["approver_role"], "Restaurant Manager")
		self._approve(first_request)
		first.submit()
		frappe.db.commit()

		second = self._linked_payment(invoice, 15000, 15000).insert(ignore_permissions=True)
		second_request = self._payment_request(second)
		self.assertEqual(json.loads(second_request.approval_plan)[-1]["approver_role"], "Finance Head")
		details = json.loads(second_request.details)
		self.assertEqual(details["invoice_exposures"][0]["existing_submitted_amount"], 15000)
		self.assertEqual(details["invoice_exposures"][0]["current_allocated_amount"], 15000)
		self.assertEqual(details["invoice_exposures"][0]["cumulative_amount"], 30000)
		second.save(ignore_permissions=True)
		self.assertEqual(self._payment_request(second).name, second_request.name)
		with self.assertRaises(frappe.PermissionError):
			second.submit()
		self.approver.add_roles("Finance Head")
		self._approve(second_request)
		second.submit()
		self.assertEqual(invoice.reload().outstanding_amount, 0)

	def test_cumulative_exposure_invalidates_stale_approval(self):
		self._configure_payment_branch(self.branch, 20000)
		invoice = self._submitted_purchase_invoice(30000)
		first = self._linked_payment(invoice, 15000, 15000).insert(ignore_permissions=True)
		second = self._linked_payment(invoice, 15000, 15000).insert(ignore_permissions=True)
		first_request = self._payment_request(first)
		second_request = self._payment_request(second)
		self._approve(first_request)
		self._approve(second_request)
		first.submit()
		frappe.db.commit()

		second.reload().save(ignore_permissions=True)
		second_request.reload()
		self.assertEqual(second_request.status, "Invalidated")
		replacement = self._payment_request(second)
		self.assertNotEqual(replacement.name, second_request.name)
		self.assertEqual(json.loads(replacement.approval_plan)[-1]["approver_role"], "Finance Head")
		with self.assertRaises(frappe.PermissionError):
			second.submit()

	def test_concurrent_second_payments_cannot_bypass_cumulative_threshold(self):
		self._configure_payment_branch(self.branch, 20000)
		invoice = self._submitted_purchase_invoice(30000)
		initial = self._linked_payment(invoice, 19000, 19000).insert(ignore_permissions=True)
		self._approve(self._payment_request(initial))
		initial.submit()
		frappe.db.commit()
		drafts = [self._linked_payment(invoice, 1000, 1000).insert(ignore_permissions=True) for _ in range(2)]
		for draft in drafts:
			request = self._payment_request(draft)
			self.assertEqual(json.loads(request.approval_plan)[-1]["approver_role"], "Restaurant Manager")
			self._approve(request)
		frappe.db.commit()
		site = frappe.local.site

		def submit_payment(name):
			frappe.init(site, force=True)
			frappe.connect()
			try:
				frappe.set_user("Administrator")
				doc = frappe.get_doc("Payment Entry", name)
				try:
					doc.submit()
					frappe.db.commit()
					return name, "submitted", None
				except (frappe.PermissionError, frappe.ValidationError) as error:
					frappe.db.rollback()
					return name, "blocked", f"{type(error).__name__}: {error}"
			finally:
				frappe.destroy()

		with ThreadPoolExecutor(max_workers=2) as executor:
			outcomes = list(executor.map(submit_payment, [draft.name for draft in drafts]))
		self.assertEqual(sorted(outcome[1] for outcome in outcomes), ["blocked", "submitted"], outcomes)
		blocked_name = next(name for name, status, _ in outcomes if status == "blocked")
		frappe.db.rollback()
		blocked = frappe.get_doc("Payment Entry", blocked_name)
		blocked.save(ignore_permissions=True)
		replacement = self._payment_request(blocked)
		self.assertEqual(json.loads(replacement.approval_plan)[-1]["approver_role"], "Finance Head")
		self.assertEqual(json.loads(replacement.details)["invoice_exposures"][0]["cumulative_amount"], 21000)

	def test_cumulative_payment_exact_boundary_and_cancelled_payment_exclusion(self):
		self._configure_payment_branch(self.branch, 20000)
		invoice = self._submitted_purchase_invoice(30000)
		first = self._linked_payment(invoice, 10000, 10000).insert(ignore_permissions=True)
		self._approve(self._payment_request(first))
		first.submit()
		frappe.db.commit()
		second = self._linked_payment(invoice, 10000, 10000).insert(ignore_permissions=True)
		second_request = self._payment_request(second)
		self.assertEqual(json.loads(second_request.approval_plan)[-1]["approver_role"], "Restaurant Manager")
		self.assertEqual(
			json.loads(second_request.details)["invoice_exposures"][0]["cumulative_amount"], 20000
		)
		self._approve(second_request)
		second.submit()
		second.cancel()
		frappe.db.commit()
		replacement = self._linked_payment(invoice, 10000, 10000).insert(ignore_permissions=True)
		details = json.loads(self._payment_request(replacement).details)
		self.assertEqual(details["invoice_exposures"][0]["existing_submitted_amount"], 10000)
		self.assertEqual(details["invoice_exposures"][0]["cumulative_amount"], 20000)

	def test_cumulative_exposure_is_per_invoice_and_supports_multiple_references(self):
		self._configure_payment_branch(self.branch, 20000)
		supplier = self._supplier()
		invoices = [self._submitted_purchase_invoice(30000, supplier=supplier.name) for _ in range(2)]
		for invoice in invoices:
			payment = self._linked_payment(invoice, 15000, 15000).insert(ignore_permissions=True)
			self._approve(self._payment_request(payment))
			payment.submit()
			frappe.db.commit()

		combined = self._linked_payment(invoices[0], 2000, 1000)
		combined.append(
			"references",
			{
				"reference_doctype": "Purchase Invoice",
				"reference_name": invoices[1].name,
				"allocated_amount": 1000,
				"exchange_rate": 1,
			},
		)
		combined.insert(ignore_permissions=True)
		request = self._payment_request(combined)
		self.assertEqual(json.loads(request.approval_plan)[-1]["approver_role"], "Restaurant Manager")
		exposures = json.loads(request.details)["invoice_exposures"]
		self.assertEqual(len(exposures), 2)
		self.assertEqual({row["reference_name"] for row in exposures}, {invoice.name for invoice in invoices})
		self.assertEqual([row["cumulative_amount"] for row in exposures], [16000, 16000])

	def test_payment_total_across_bills_uses_payment_limit(self):
		self._configure_payment_branch(self.branch, 20000)
		payment = self._two_bill_payment(15000)
		request = self._payment_request(payment)
		self.assertEqual(json.loads(request.approval_plan)[-1]["approver_role"], "Finance Head")
		with self.assertRaises(frappe.PermissionError):
			payment.submit()

	def test_payment_total_across_bills_uses_default_limit(self):
		self._configure_payment_branch(self.branch, 20000)
		self.branch.set("custom_ury_payment_approval_levels", [])
		self.branch.custom_ury_default_payment_approver_role = "Finance Head"
		self.branch.save(ignore_permissions=True)
		request = self._payment_request(self._two_bill_payment(15000))
		self.assertEqual(json.loads(request.approval_plan)[-1]["approver_role"], "Finance Head")
		below = self._two_bill_payment(9000)
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request", {"reference_name": below.name, "control_type": "payment"}
			)
		)

	def _two_bill_payment(self, amount_per_bill):
		supplier = self._supplier()
		bills = [
			self._submitted_purchase_invoice(amount_per_bill, supplier=supplier.name) for _ in range(2)
		]
		payment = self._linked_payment(bills[0], amount_per_bill * 2, amount_per_bill)
		payment.append(
			"references",
			{
				"reference_doctype": "Purchase Invoice",
				"reference_name": bills[1].name,
				"allocated_amount": amount_per_bill,
				"exchange_rate": 1,
			},
		)
		return payment.insert(ignore_permissions=True)

	def test_cumulative_exposure_uses_company_currency_conversion(self):
		self._configure_payment_branch(self.branch, 20000)
		accounts = {}
		for key, root_type, account_type in (("bank", "Asset", "Bank"), ("payable", "Liability", "Payable")):
			parent = frappe.db.get_value(
				"Account", {"company": self.company, "root_type": root_type, "is_group": 1}, "name"
			)
			accounts[key] = frappe.get_doc(
				{
					"doctype": "Account",
					"account_name": f"URY USD {key} {random_string(6)}",
					"company": self.company,
					"parent_account": parent,
					"account_type": account_type,
					"account_currency": "USD",
					"is_group": 0,
				}
			).insert(ignore_permissions=True)
		invoice = self._purchase_invoice(make_item(is_stock_item=0), 15000)
		invoice.currency = "USD"
		invoice.conversion_rate = 2
		invoice.plc_conversion_rate = 2
		invoice.credit_to = accounts["payable"].name
		invoice.insert(ignore_permissions=True)
		invoice.submit()
		self.assertEqual(invoice.base_grand_total, 30000)

		first = self._linked_payment(invoice, 7500, 7500)
		first.paid_from = accounts["bank"].name
		first.paid_to = accounts["payable"].name
		first.paid_from_account_currency = "USD"
		first.paid_to_account_currency = "USD"
		first.party_account_currency = "USD"
		first.source_exchange_rate = 2
		first.target_exchange_rate = 2
		first.reference_no = f"URY-USD-{random_string(6)}"
		first.reference_date = nowdate()
		first.insert(ignore_permissions=True)
		self.assertEqual(first.base_paid_amount, 15000)
		self.assertEqual(
			json.loads(self._payment_request(first).approval_plan)[-1]["approver_role"],
			"Restaurant Manager",
		)
		self._approve(self._payment_request(first))
		first.submit()
		frappe.db.commit()

		second = self._linked_payment(invoice, 7500, 7500)
		second.paid_from = accounts["bank"].name
		second.paid_to = accounts["payable"].name
		second.paid_from_account_currency = "USD"
		second.paid_to_account_currency = "USD"
		second.party_account_currency = "USD"
		second.source_exchange_rate = 2
		second.target_exchange_rate = 2
		second.reference_no = f"URY-USD-{random_string(6)}"
		second.reference_date = nowdate()
		second.insert(ignore_permissions=True)
		request = self._payment_request(second)
		self.assertEqual(json.loads(request.approval_plan)[-1]["approver_role"], "Finance Head")
		exposure = json.loads(request.details)["invoice_exposures"][0]
		self.assertEqual(exposure["existing_submitted_amount"], 15000)
		self.assertEqual(exposure["current_allocated_amount"], 15000)
		self.assertEqual(exposure["cumulative_amount"], 30000)

	def test_mode_specific_payment_rules_take_precedence(self):
		self._configure_payment_branch(self.branch, 100000)
		mode = frappe.get_doc(
			{
				"doctype": "Mode of Payment",
				"mode_of_payment": f"URY Test Bank {random_string(6)}",
				"type": "Bank",
				"enabled": 1,
			}
		).insert(ignore_permissions=True)
		self.branch.append(
			"custom_ury_payment_approval_levels",
			{
				"level": 1,
				"payment_type": "Bank",
				"mode_of_payment": mode.name,
				"threshold": 20000,
				"approver_role": "Finance Head",
			},
		)
		self.branch.save(ignore_permissions=True)
		payment = self._persisted_bank_payment(20000, mode_of_payment=mode.name)
		self.assertEqual(
			json.loads(self._payment_request(payment).approval_plan)[-1]["approver_role"],
			"Finance Head",
		)

	def test_mixed_branch_is_blocked_before_request(self):
		self._configure("payment")
		doc = self._source()
		doc.cost_center = self.other_cost_center
		payments.validate(doc)
		self.assertFalse(frappe.db.exists("URY Approval Request", {"reference_name": doc.name}))
		with self.assertRaises(frappe.ValidationError):
			payments.before_submit(doc)

	def test_branch_requires_expense_roles_when_control_enabled(self):
		self.branch.custom_ury_enable_expense_approval = 1
		self.branch.custom_ury_expense_up_to_budget_approval = ""
		self.branch.custom_ury_expense_above_budget_approval = ""
		with self.assertRaisesRegex(frappe.ValidationError, "Expense Up to Budget Approval role is required"):
			validate_branch(self.branch)
		self.branch.custom_ury_expense_up_to_budget_approval = "Restaurant Manager"
		with self.assertRaisesRegex(frappe.ValidationError, "Expense Above Budget Approval role is required"):
			validate_branch(self.branch)
		self.branch.custom_ury_expense_above_budget_approval = "Finance Head"
		validate_branch(self.branch)

	def test_backdated_approval_roles_require_at_least_one_role(self):
		self.branch.custom_ury_enable_backdated_control = 1
		self.branch.set("custom_ury_backdated_approval_roles", [])
		with self.assertRaisesRegex(
			frappe.ValidationError, "At least one Backdated Exception Approval Role is required"
		):
			validate_branch(self.branch)

	def test_backdated_approval_roles_reject_duplicates(self):
		self.branch.custom_ury_enable_backdated_control = 1
		self.branch.set("custom_ury_backdated_approval_roles", [])
		self.branch.append("custom_ury_backdated_approval_roles", {"role": "Finance Head"})
		self.branch.append("custom_ury_backdated_approval_roles", {"role": "Finance Head"})
		with self.assertRaisesRegex(frappe.ValidationError, "Duplicate role"):
			validate_branch(self.branch)

	def test_backdated_approval_roles_accept_multiple_distinct_roles(self):
		self.branch.custom_ury_enable_backdated_control = 1
		self.branch.set("custom_ury_backdated_approval_roles", [])
		self.branch.append("custom_ury_backdated_approval_roles", {"role": "Restaurant Manager"})
		self.branch.append("custom_ury_backdated_approval_roles", {"role": "Finance Head"})
		validate_branch(self.branch)

	def test_payment_level_sequences_are_independent_per_rule_group(self):
		self.branch.custom_ury_enable_payment_approval = 1
		self.branch.set("custom_ury_payment_approval_levels", [])
		for level, payment_type, threshold in ((1, "Bank", 1000), (2, "Bank", 2000), (1, "Cash", 1000)):
			self.branch.append(
				"custom_ury_payment_approval_levels",
				{
					"level": level,
					"payment_type": payment_type,
					"threshold": threshold,
					"approver_role": "Finance Head",
				},
			)
		validate_branch(self.branch)

		self.branch.append(
			"custom_ury_payment_approval_levels",
			{"level": 3, "payment_type": "Cash", "threshold": 3000, "approver_role": "Finance Head"},
		)
		with self.assertRaisesRegex(frappe.ValidationError, "Cash levels must start at Level 1.*Found: 1, 3"):
			validate_branch(self.branch)

	def test_approval_level_description_explains_authority_and_routing(self):
		description = frappe.get_meta("URY Approval Level").get_field("level").description
		for text in (
			"without gaps",
			"initial authority",
			"next higher authority",
			"highest applicable level",
		):
			self.assertIn(text, description)
		expense_description = frappe.get_meta("URY Expense Approval Level").get_field("level").description
		self.assertIn("Retained for historical data only", expense_description)

	def test_approval_levels_use_roles_and_context_specific_payment_limits(self):
		meta = frappe.get_meta("URY Approval Level")
		purchase_meta = frappe.get_meta("URY Purchase Approval Level")
		expense_meta = frappe.get_meta("URY Expense Approval Level")
		self.assertIsNone(meta.get_field("approver_user"))
		self.assertIsNone(purchase_meta.get_field("approver_user"))
		self.assertIsNone(expense_meta.get_field("approver_user"))
		self.assertEqual(meta.get_field("threshold").label, "Payment Limit")
		self.assertIn("custom_ury_payment_approval_levels", meta.get_field("threshold").depends_on)
		self.assertIsNone(meta.get_field("payment_limit"))
		self.assertEqual(
			[field.fieldname for field in purchase_meta.fields],
			["level", "payment_limit", "approver_role"],
		)
		self.assertEqual(purchase_meta.get_field("payment_limit").label, "Purchase Limit")
		self.assertEqual([field.fieldname for field in expense_meta.fields], ["level", "approver_role"])
		self.assertTrue(all(field.in_list_view for field in expense_meta.fields))

	def test_branch_approval_fields_use_tabbed_layout_and_descriptions(self):
		fields = get_approval_custom_fields()["Branch"]
		fields_by_name = {field["fieldname"]: field for field in fields}
		purchase_switches = [
			field["fieldname"]
			for field in fields
			if field["fieldname"]
			in {"custom_ury_enable_purchase_approval", "custom_ury_enable_purchase_total_approval"}
		]
		self.assertEqual(purchase_switches, ["custom_ury_enable_purchase_approval"])
		self.assertEqual(
			fields_by_name["custom_ury_purchase_approval_levels"]["options"],
			"URY Purchase Approval Level",
		)
		self.assertEqual(
			fields_by_name["custom_ury_expense_up_to_budget_approval"]["options"],
			"Role",
		)
		self.assertEqual(
			fields_by_name["custom_ury_expense_above_budget_approval"]["options"],
			"Role",
		)
		self.assertNotIn("custom_ury_allow_self_approval", fields_by_name)
		self.assertNotIn("custom_ury_allow_within_budget_self_approval", fields_by_name)
		self.assertNotIn("custom_ury_buying_price_list", fields_by_name)
		tab = fields_by_name["custom_ury_approval_control_tab"]
		self.assertEqual(tab["fieldtype"], "Tab Break")
		self.assertEqual(tab["label"], "URY Approval & Control")
		self.assertEqual(tab["insert_after"], "company")
		for fieldname in (
			"custom_ury_approval_control_section",
			"custom_ury_purchase_approval_section",
			"custom_ury_payment_approval_section",
			"custom_ury_expense_approval_section",
			"custom_ury_backdated_section",
		):
			self.assertEqual(fields_by_name[fieldname]["fieldtype"], "Section Break")
		for field in fields:
			self.assertTrue(field.get("description"), field["fieldname"])

	def test_audit_rejection_remarks_notifications_and_duplicate_action(self):
		self._configure_payment_branch(self.branch, 100000)
		self.requester.add_roles("Accounts User")
		frappe.set_user(self.requester.name)
		try:
			doc = self._persisted_bank_payment(80000)
		finally:
			frappe.set_user("Administrator")
		request = self._payment_request(doc)
		remarks = "Insufficient supporting document"
		frappe.set_user(self.approver.name)
		try:
			decide_approval(request.name, "reject", remarks)
			with self.assertRaises(frappe.ValidationError):
				decide_approval(request.name, "approve")
		finally:
			frappe.set_user("Administrator")
		request.reload()
		self.assertEqual(request.status, "Rejected")
		log = frappe.get_doc("URY Approval Log", {"approval_request": request.name, "action": "reject"})
		self.assertEqual(log.requester, self.requester.name)
		self.assertEqual(log.approver, self.approver.name)
		self.assertEqual(log.remarks, remarks)
		self.assertTrue(log.action_at)
		self.assertTrue(
			frappe.db.exists(
				"Notification Log",
				{
					"document_type": request.reference_doctype,
					"document_name": request.reference_name,
					"for_user": self.requester.name,
					"subject": ["like", "%Rejected%"],
				},
			)
		)
		with self.assertRaises(frappe.PermissionError):
			doc.submit()
		self.assertTrue(
			frappe.db.exists("URY Approval Request", {"name": request.name, "status": "Rejected"})
		)

	def test_audit_branch_change_recalculates_approval(self):
		self._configure_payment_branch(self.branch, 100000)
		self._configure_payment_branch(self.branch2, 50000)
		doc = self._persisted_bank_payment(80000)
		original_request = self._payment_request(doc)
		self._approve(original_request)
		doc.custom_ury_branch = self.branch2.name
		doc.save(ignore_permissions=True)
		original_request.reload()
		self.assertEqual(original_request.status, "Invalidated")
		new_request = self._payment_request(doc)
		self.assertNotEqual(original_request.name, new_request.name)
		self.assertEqual(new_request.branch, self.branch2.name)
		self.assertEqual(json.loads(new_request.approval_plan)[-1]["approver_role"], "Finance Head")
		with self.assertRaises(frappe.PermissionError):
			doc.submit()

	def test_audit_inactive_approver_is_rejected_by_decision_api(self):
		inactive = self._approval_user("ury-inactive-", ["Restaurant Manager"])
		inactive.enabled = 0
		inactive.save(ignore_permissions=True)
		self._configure_payment_branch(self.branch, 100000)
		self.branch.save(ignore_permissions=True)
		doc = self._persisted_bank_payment(80000)
		request = self._payment_request(doc)
		self.assertFalse(
			frappe.db.exists(
				"Notification Log",
				{
					"document_type": request.reference_doctype,
					"document_name": request.reference_name,
					"for_user": inactive.name,
				},
			)
		)
		frappe.set_user(inactive.name)
		try:
			with self.assertRaises(frappe.PermissionError):
				decide_approval(request.name, "approve")
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(request.reload().status, "Pending")

	def test_audit_requester_without_approval_role_receives_rejection_reason(self):
		requester = self._approval_user("ury-plain-requester-", [])
		doc = self._source()
		frappe.set_user(requester.name)
		try:
			request = request_approval(
				doc,
				"payment",
				self.branch.name,
				levels=[{"level": 1, "approver_role": None, "approver_user": self.approver.name}],
				amount=doc.base_paid_amount,
			)
		finally:
			frappe.set_user("Administrator")
		frappe.set_user(self.approver.name)
		try:
			decide_approval(request.name, "reject", "Budget justification is incomplete")
		finally:
			frappe.set_user("Administrator")
		request.reload()
		log = frappe.get_doc("URY Approval Log", {"approval_request": request.name, "action": "reject"})
		self.assertFalse(
			frappe.has_permission("URY Approval Request", "read", doc=request, user=requester.name)
		)
		self.assertFalse(frappe.has_permission("URY Approval Log", "read", doc=log, user=requester.name))
		notification = frappe.get_doc(
			"Notification Log",
			{
				"document_type": request.reference_doctype,
				"document_name": request.reference_name,
				"for_user": requester.name,
				"type": "Alert",
			},
		)
		self.assertIn("Budget justification is incomplete", notification.subject)

	def test_over_budget_routes_to_above_budget_role(self):
		self._configure("expense")
		self._budget()
		self.approver.add_roles("Finance Head")
		doc = self._persisted_advance(10001)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": doc.name, "control_type": "expense"}
		)
		view = next(
			row for row in get_document_approvals(doc.doctype, doc.name) if row["control_type"] == "expense"
		)
		self.assertEqual(view["current_level"], 1)
		self.assertEqual(view["total_levels"], 1)
		self.assertIsNone(view["next_approver_role"])
		plan = json.loads(request.approval_plan)
		self.assertEqual(len(plan), 1)
		self.assertEqual(plan[0]["level"], 1)
		self.assertEqual(plan[0]["approver_role"], "Finance Head")
		frappe.set_user(doc.owner)
		decide_approval(request.name, "approve")
		frappe.set_user("Administrator")
		request.reload()
		self.assertEqual(request.status, "Approved")
		self.assertEqual(request.current_level, 1)

	def test_open_expense_request_re_routes_when_role_changes(self):
		self._configure("expense")
		self._budget()
		doc = self._persisted_advance(10001)
		old_levels = [{"level": 1, "approver_role": "Restaurant Manager", "approver_user": None}]
		request = request_approval(
			doc, "expense", self.branch.name, levels=old_levels, amount=doc.advance_amount
		)
		self.assertEqual(request.current_level, 1)
		new_levels = [{"level": 1, "approver_role": "Finance Head", "approver_user": None}]
		request = request_approval(
			doc, "expense", self.branch.name, levels=new_levels, amount=doc.advance_amount
		)
		self.assertEqual(request.current_level, 1)
		self.assertEqual(request.status, "Pending")
		self.assertEqual(json.loads(request.approval_plan), new_levels)

	def test_no_budget_skips_expense_approval(self):
		self._configure("expense")
		doc = self._persisted_advance(1000)
		budget_control.validate(doc)
		self.assertFalse(doc.flags.ury_expense_approval_required)
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request", {"reference_name": doc.name, "control_type": "expense"}
			)
		)
		# Document should be submittable without expense approval when no budget is configured
		frappe.set_user(self.approver.name)
		try:
			doc.submit()
			self.assertEqual(doc.docstatus, 1)
		finally:
			frappe.set_user("Administrator")

	def test_budget_reservations_change_routing_and_release(self):
		self._configure("expense")
		self._budget()
		self.approver.add_roles("Finance Head")
		first = self._advance(5000)
		budget_control.validate(first)
		first_request = frappe.get_doc(
			"URY Approval Request", {"reference_name": first.name, "control_type": "expense"}
		)
		self.assertEqual(json.loads(first_request.approval_plan)[0]["approver_role"], "Restaurant Manager")
		second = self._advance(6000)
		budget_control.validate(second)
		second_request = frappe.get_doc(
			"URY Approval Request", {"reference_name": second.name, "control_type": "expense"}
		)
		second_plan = json.loads(second_request.approval_plan)
		self.assertEqual(len(second_plan), 1)
		self.assertEqual(second_plan[0]["approver_role"], "Finance Head")
		self.assertEqual(second_request.current_level, 1)
		reservation = frappe.get_doc("URY Budget Reservation", {"reference_name": second.name})
		self.assertEqual(reservation.status, "Reserved")
		frappe.set_user(self.approver.name)
		decide_approval(second_request.name, "reject", "Not needed")
		reservation.reload()
		self.assertEqual(reservation.status, "Released")

	def test_consumed_reservations_do_not_double_count_actuals_or_po_commitments(self):
		budget = self._budget()
		distribution = next(
			row
			for row in budget.budget_distribution
			if getdate(row.start_date) <= getdate(nowdate()) <= getdate(row.end_date)
		)
		doc = self._advance(1000)
		base_values = {
			"doctype": "URY Budget Reservation",
			"budget": budget.name,
			"budget_distribution": distribution.name,
			"branch": self.branch.name,
			"company": self.company,
			"expense_account": self.account,
			"cost_center": self.cost_center,
			"period_start": distribution.start_date,
			"period_end": distribution.end_date,
			"amount": 5000,
			"status": "Consumed",
		}
		frappe.get_doc(
			{**base_values, "reference_doctype": "Purchase Order", "reference_name": "NATIVE-PO"}
		).insert(ignore_permissions=True)
		available = budget_control.available_budget(budget, distribution, doc, self.account, self.cost_center)
		self.assertEqual(available, distribution.amount)
		frappe.get_doc(
			{**base_values, "reference_doctype": "Employee Advance", "reference_name": "CONSUMED-ADVANCE"}
		).insert(ignore_permissions=True)
		available = budget_control.available_budget(budget, distribution, doc, self.account, self.cost_center)
		self.assertEqual(available, distribution.amount - 5000)

	def test_backdated_control_before_lock_day_does_not_require_exception(self):
		self._configure("backdated")
		self.branch.custom_ury_backdated_lock_day = 5
		self.branch.save(ignore_permissions=True)
		posting_date = getdate(add_months(nowdate(), -1))
		with patch("ury.ury.approval.periods.nowdate", return_value=get_first_day(nowdate())):
			payment = self._persisted_bank_payment(100, posting_date=posting_date)
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request", {"reference_name": payment.name, "control_type": "backdated"}
			)
		)

	def test_backdated_period_respects_exact_lock_day_boundary(self):
		self._configure("backdated")
		previous_month = get_first_day(add_months(nowdate(), -1))
		activation_date = add_days(
			get_first_day(add_months(previous_month, 1)), self.branch.custom_ury_backdated_lock_day - 1
		)
		with patch("ury.ury.approval.periods.nowdate", return_value=add_days(activation_date, -1)):
			self.assertFalse(periods._locked_period(self.branch.name, previous_month))
		with patch("ury.ury.approval.periods.nowdate", return_value=activation_date):
			period = periods._locked_period(self.branch.name, previous_month)
			self.assertEqual(getdate(period["start"]), previous_month)
			self.assertEqual(getdate(period["end"]), get_last_day(previous_month))
			self.assertTrue(periods._locked_period(self.branch.name, get_last_day(previous_month)))
			self.assertIsNone(
				periods._locked_period(self.branch.name, get_first_day(add_months(previous_month, 1)))
			)
		with patch("ury.ury.approval.periods.nowdate", return_value=add_days(activation_date, 1)):
			self.assertTrue(periods._locked_period(self.branch.name, previous_month))

	def test_backdated_lock_day_uses_each_branch_configuration(self):
		self._configure("backdated")
		self.branch2.custom_ury_master_approval_control = 1
		self.branch2.custom_ury_enable_backdated_control = 1
		self.branch2.custom_ury_backdated_lock_day = 6
		self.branch2.set("custom_ury_backdated_approval_roles", [])
		self.branch2.append("custom_ury_backdated_approval_roles", {"role": "Finance Head"})
		self.branch2.save(ignore_permissions=True)
		previous_month = get_first_day(add_months(nowdate(), -1))
		first_activation = add_days(get_first_day(add_months(previous_month, 1)), 4)
		second_activation = add_days(get_first_day(add_months(previous_month, 1)), 5)
		with patch("ury.ury.approval.periods.nowdate", return_value=first_activation):
			self.assertTrue(periods._locked_period(self.branch.name, previous_month))
			self.assertIsNone(periods._locked_period(self.branch2.name, previous_month))
		with patch("ury.ury.approval.periods.nowdate", return_value=second_activation):
			self.assertTrue(periods._locked_period(self.branch2.name, previous_month))

	def test_posting_before_locked_month_does_not_require_exception(self):
		self._configure("backdated")
		previous_month = get_first_day(add_months(nowdate(), -1))
		posting_date = add_days(previous_month, -1)
		# The month before previous_month is not locked until the lock day of
		# its following month (i.e. previous_month) arrives.
		activation_date = add_days(
			get_first_day(add_months(posting_date, 1)), self.branch.custom_ury_backdated_lock_day - 1
		)
		with patch("ury.ury.approval.periods.nowdate", return_value=add_days(activation_date, -1)):
			self.assertIsNone(periods._locked_period(self.branch.name, posting_date))

	def test_rejected_backdated_journal_entry_cannot_submit(self):
		self._configure("backdated")
		self.approver.add_roles("Finance Head")
		previous_month = get_first_day(add_months(nowdate(), -1))
		activation_date = add_days(
			get_first_day(add_months(previous_month, 1)), self.branch.custom_ury_backdated_lock_day - 1
		)
		bank = frappe.db.get_value(
			"Account", {"company": self.company, "account_type": "Cash", "is_group": 0}, "name"
		)
		with patch("ury.ury.approval.periods.nowdate", return_value=activation_date):
			doc = frappe.get_doc(
				{
					"doctype": "Journal Entry",
					"voucher_type": "Journal Entry",
					"company": self.company,
					"branch": self.branch.name,
					"posting_date": previous_month,
					"accounts": [
						{
							"account": self.account,
							"cost_center": self.cost_center,
							"debit_in_account_currency": 100,
						},
						{
							"account": bank,
							"cost_center": self.cost_center,
							"credit_in_account_currency": 100,
						},
					],
				}
			).insert(ignore_permissions=True)
			request = frappe.get_doc(
				"URY Approval Request", {"reference_name": doc.name, "control_type": "backdated"}
			)
			frappe.set_user(self.approver.name)
			decide_approval(request.name, "reject", "Rejected backdated journal regression")
			frappe.set_user("Administrator")
			doc.reload()
			with self.assertRaises(frappe.PermissionError):
				doc.submit()

	def test_locked_period_requires_approval_and_alert(self):
		self._configure("backdated")
		previous_month = get_first_day(add_months(nowdate(), -1))
		activation_date = add_days(
			get_first_day(add_months(previous_month, 1)), self.branch.custom_ury_backdated_lock_day - 1
		)
		with patch("ury.ury.approval.periods.nowdate", return_value=activation_date):
			older_month = get_first_day(add_months(previous_month, -1))
			self.assertTrue(periods._locked_period(self.branch.name, older_month))
			doc = self._source()
			doc.posting_date = previous_month
			periods.validate(doc)
			request = frappe.get_doc(
				"URY Approval Request", {"reference_name": doc.name, "control_type": "backdated"}
			)
			self.assertEqual(request.status, "Pending")
			self.assertTrue(
				frappe.db.exists(
					"Notification Log",
					{
						"document_type": request.reference_doctype,
						"document_name": request.reference_name,
						"type": "Alert",
					},
				)
			)
			with self.assertRaises(frappe.PermissionError):
				periods.before_submit(doc)

	def test_real_backdated_payment_requires_exception_approval(self):
		self._configure("backdated")
		self.branch.set("custom_ury_backdated_approval_roles", [])
		self.branch.append(
			"custom_ury_backdated_approval_roles",
			{"role": "Restaurant Manager"},
		)
		self.branch.save(ignore_permissions=True)
		previous_month = getdate(add_months(nowdate(), -1))
		activation_date = add_days(
			get_first_day(add_months(previous_month, 1)), self.branch.custom_ury_backdated_lock_day - 1
		)
		with patch("ury.ury.approval.periods.nowdate", return_value=activation_date):
			doc = self._persisted_bank_payment(1000, posting_date=previous_month)
			request = frappe.get_doc(
				"URY Approval Request", {"reference_name": doc.name, "control_type": "backdated"}
			)
			self.assertTrue(
				frappe.db.exists(
					"Notification Log",
					{
						"document_type": request.reference_doctype,
						"document_name": request.reference_name,
						"type": "Alert",
					},
				)
			)
			with self.assertRaises(frappe.PermissionError):
				doc.submit()
			doc.reload()
			frappe.set_user(self.approver.name)
			decide_approval(request.name, "approve")
			frappe.set_user("Administrator")
			doc.submit()
			self.assertEqual(doc.docstatus, 1)

	def test_native_budget_stop_still_blocks(self):
		self._configure("backdated")
		budget = self._budget(action="Stop")
		bank = frappe.db.get_value(
			"Account", {"company": self.company, "account_type": "Cash", "is_group": 0}, "name"
		)
		amount = get_accumulated_monthly_budget(budget.name, nowdate()) + 1
		journal = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"voucher_type": "Journal Entry",
				"company": self.company,
				"branch": self.branch.name,
				"posting_date": nowdate(),
				"accounts": [
					{
						"account": self.account,
						"debit_in_account_currency": amount,
						"cost_center": self.cost_center,
					},
					{"account": bank, "credit_in_account_currency": amount, "cost_center": self.cost_center},
				],
			}
		)
		journal.insert(ignore_permissions=True)
		with self.assertRaises(BudgetError):
			journal.submit()
		budget.load_from_db()

	def test_native_accounting_period_still_blocks(self):
		self._configure("backdated")
		posting_date = add_days(nowdate(), -randint(10000, 20000))
		period = frappe.get_doc(
			{
				"doctype": "Accounting Period",
				"period_name": f"URY Native {random_string(8)}",
				"company": self.company,
				"start_date": posting_date,
				"end_date": posting_date,
				"closed_documents": [{"document_type": "Journal Entry", "closed": 1}],
			}
		).insert(ignore_permissions=True)
		doc = frappe.get_doc(
			{"doctype": "Journal Entry", "company": self.company, "posting_date": posting_date}
		)
		with self.assertRaises(ClosedAccountingPeriod):
			validate_accounting_period_on_doc_save(doc)
		self.assertTrue(period.name)

	def test_approval_records_cannot_be_forged_through_document_api(self):
		doc = self._source()
		doc.set_new_name()
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc(
				{
					"doctype": "URY Approval Request",
					"reference_doctype": doc.doctype,
					"reference_name": doc.name,
					"control_type": "payment",
					"action": "submit",
					"branch": self.branch.name,
					"requester": self.requester.name,
					"status": "Approved",
					"current_level": 1,
					"document_version_hash": "forged",
					"approval_plan": "[]",
					"created_at": nowdate(),
				}
			).insert(ignore_permissions=True)
		request = self._request(doc)
		with self.assertRaises(frappe.PermissionError):
			frappe.get_doc(
				{
					"doctype": "URY Approval Log",
					"approval_request": request.name,
					"requester": self.requester.name,
					"approver": self.approver.name,
					"action": "approve",
					"action_at": nowdate(),
				}
			).insert(ignore_permissions=True)

	def test_approval_log_cannot_be_edited_or_deleted(self):
		request = self._request(self._source())
		log = frappe.get_doc("URY Approval Log", {"approval_request": request.name})
		log.remarks = "Illegal edit"
		with self.assertRaises(frappe.PermissionError):
			log.save()
		log.reload()
		with self.assertRaises(frappe.PermissionError):
			log.delete()

	def test_item_price_control_is_in_pricing_tab(self):
		meta = frappe.get_meta("Item")
		fieldnames = [field.fieldname for field in meta.fields]
		pricing_index = fieldnames.index("pricing_tab")
		next_tab_index = next(
			index
			for index, field in enumerate(meta.fields[pricing_index + 1 :], pricing_index + 1)
			if field.fieldtype == "Tab Break"
		)
		for fieldname in (
			"custom_ury_price_control_section",
			"custom_ury_enable_price_control",
			"custom_ury_price_warning_limits",
			"custom_ury_price_approval_limits",
		):
			self.assertGreater(fieldnames.index(fieldname), pricing_index)
			self.assertLess(fieldnames.index(fieldname), next_tab_index)
		for removed in ("custom_ury_warning_price_limit", "custom_ury_warning_percentage_limit"):
			self.assertNotIn(removed, fieldnames)

	def test_item_price_control_requires_at_least_one_threshold(self):
		item = make_item(is_stock_item=0)
		item.custom_ury_enable_price_control = 1
		with self.assertRaises(frappe.ValidationError):
			item.save(ignore_permissions=True)
		item.reload()
		item.custom_ury_enable_price_control = 1
		item.append(
			"custom_ury_price_warning_limits",
			{"branch": self.branch.name, "warning_price_limit": 10, "enabled": 1},
		)
		item.save(ignore_permissions=True)
		self.assertTrue(item.custom_ury_enable_price_control)
		item.reload()
		item.set("custom_ury_price_warning_limits", [])
		item.append(
			"custom_ury_price_warning_limits",
			{"branch": self.branch.name, "warning_percentage_limit": 10, "enabled": 1},
		)
		item.save(ignore_permissions=True)
		self.assertTrue(item.custom_ury_enable_price_control)
		item.reload()
		item.set("custom_ury_price_warning_limits", [])
		item.append(
			"custom_ury_price_approval_limits",
			{"level": 1, "approval_price_limit": 20, "approver_role": "Restaurant Manager"},
		)
		item.save(ignore_permissions=True)
		self.assertTrue(item.custom_ury_enable_price_control)
		item.reload()
		item.set("custom_ury_price_approval_limits", [])
		item.append(
			"custom_ury_price_approval_limits",
			{"level": 1, "approval_percentage_limit": 20, "approver_role": "Restaurant Manager"},
		)
		item.save(ignore_permissions=True)
		self.assertTrue(item.custom_ury_enable_price_control)
		item.reload()
		item.set("custom_ury_price_approval_limits", [])
		item.append(
			"custom_ury_price_approval_limits",
			{
				"level": 1,
				"approval_price_limit": 0,
				"approval_percentage_limit": 0,
				"approver_role": "Restaurant Manager",
			},
		)
		with self.assertRaises(frappe.ValidationError):
			item.save(ignore_permissions=True)

	def test_purchase_price_warning_and_approval_levels(self):
		item = self._price_control_item()
		within_warning = self._purchase_invoice(item, 105).insert(ignore_permissions=True)
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request",
				{"reference_name": within_warning.name, "control_type": "purchase_price"},
			)
		)
		frappe.message_log = []
		warning = self._purchase_invoice(item, 115).insert(ignore_permissions=True)
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request", {"reference_name": warning.name, "control_type": "purchase_price"}
			)
		)
		self.assertIn("exceeds", str(frappe.message_log))
		approval = self._purchase_invoice(item, 125).insert(ignore_permissions=True)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": approval.name, "control_type": "purchase_price"}
		)
		self.assertEqual(request.current_level, 2)
		self.assertEqual(json.loads(request.approval_plan)[-1]["approver_role"], "Restaurant Manager")

	def test_purchase_price_limit_is_hike_amount_not_final_rate(self):
		item = self._price_control_item()
		# With reference 100 and approval price limit 25, the threshold is rate 125.
		# Rate 120 (hike 20) should not require approval; rate 130 (hike 30) should.
		item.set("custom_ury_price_approval_limits", [])
		item.append(
			"custom_ury_price_approval_limits",
			{"level": 1, "approval_price_limit": 25, "approver_role": "Restaurant Manager"},
		)
		item.append(
			"custom_ury_price_approval_limits",
			{"level": 2, "approval_price_limit": 100, "approver_role": "Finance Head"},
		)
		item.save(ignore_permissions=True)

		within = self._purchase_invoice(item, 120).insert(ignore_permissions=True)
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request",
				{"reference_name": within.name, "control_type": "purchase_price"},
			)
		)
		over = self._purchase_invoice(item, 130).insert(ignore_permissions=True)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": over.name, "control_type": "purchase_price"}
		)
		self.assertTrue(request)

	def test_price_levels_come_from_item_without_branch_levels(self):
		item = self._price_control_item()
		self.branch.set("custom_ury_purchase_approval_levels", [])
		self.branch.save(ignore_permissions=True)
		item.set("custom_ury_price_approval_limits", [])
		for level, limit, role in (
			(1, 5, "Restaurant Manager"),
			(2, 10, "Restaurant Manager"),
			(3, 20, "Finance Head"),
		):
			item.append(
				"custom_ury_price_approval_limits",
				{"level": level, "approval_price_limit": limit, "approver_role": role},
			)
		item.save(ignore_permissions=True)
		for rate, role in ((104, None), (107, "Restaurant Manager"), (115, "Finance Head")):
			invoice = self._purchase_invoice(item, rate).insert(ignore_permissions=True)
			plan = frappe.db.get_value(
				"URY Approval Request",
				{"reference_name": invoice.name, "control_type": "purchase_price"},
				"approval_plan",
			)
			self.assertEqual(json.loads(plan)[0]["approver_role"] if plan else None, role)

	def test_single_item_level_blocks_submit_without_branch_levels(self):
		item = self._price_control_item()
		self.branch.set("custom_ury_purchase_approval_levels", [])
		self.branch.save(ignore_permissions=True)
		item.set("custom_ury_price_approval_limits", [])
		item.append(
			"custom_ury_price_approval_limits",
			{
				"level": 1,
				"entity": self.company,
				"branch": self.branch.name,
				"approval_price_limit": 10,
				"approver_role": "Restaurant Manager",
			},
		)
		item.save(ignore_permissions=True)
		invoice = self._purchase_invoice(item, 112).insert(ignore_permissions=True)
		with self.assertRaises(frappe.PermissionError):
			invoice.submit()
		invoice.reload()
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": invoice.name, "control_type": "purchase_price"}
		)
		self.assertEqual(json.loads(request.approval_plan)[0]["approver_role"], "Restaurant Manager")
		self._approve(request)
		invoice.submit()
		self.assertEqual(invoice.docstatus, 1)

	def test_price_hike_is_checked_when_branch_is_set_after_before_validate(self):
		item = self._price_control_item()
		invoice = self._purchase_invoice(item, 125)
		invoice.custom_ury_branch = None
		invoice.items[0].cost_center = self._cost_center_without_branch()

		def set_branch(doc, method=None):
			doc.custom_ury_branch = self.branch.name

		# Another app can fill the branch after URY's before_validate has run without one.
		with patch.object(purchases, "before_validate", side_effect=set_branch):
			invoice.insert(ignore_permissions=True)
		self.assertTrue(
			frappe.db.exists(
				"URY Approval Request",
				{"reference_name": invoice.name, "control_type": "purchase_price", "status": "Pending"},
			)
		)

	def test_price_controlled_purchase_without_branch_cannot_be_submitted(self):
		item = self._price_control_item()
		cost_center = self._cost_center_without_branch()
		for purchase_item, blocked in ((item, True), (make_item(is_stock_item=0), False)):
			invoice = self._purchase_invoice(purchase_item, 125)
			invoice.custom_ury_branch = None
			invoice.items[0].cost_center = cost_center
			invoice.insert(ignore_permissions=True)
			if blocked:
				with self.assertRaisesRegex(frappe.ValidationError, "Set the URY Branch"):
					invoice.submit()
			else:
				invoice.submit()
				self.assertEqual(invoice.docstatus, 1)

	def _cost_center_without_branch(self):
		name = self._make_cost_center(self.branch)
		frappe.db.set_value("Cost Center", name, "branch", None)
		return name

	def test_purchase_approval_settings_are_hidden(self):
		fields = {field["fieldname"]: field for field in get_approval_custom_fields()["Branch"]}
		for fieldname in (
			"custom_ury_purchase_approval_section",
			"custom_ury_enable_purchase_approval",
			"custom_ury_purchase_approval_levels",
		):
			self.assertEqual(fields[fieldname].get("hidden"), 1)

	def test_purchase_price_percentage_limit_represents_hike_amount(self):
		item = self._price_control_item()
		# With reference 100 and approval percentage 25%, the hike amount is 25 and threshold is rate 125.
		item.set("custom_ury_price_approval_limits", [])
		item.append(
			"custom_ury_price_approval_limits",
			{"level": 1, "approval_percentage_limit": 25, "approver_role": "Restaurant Manager"},
		)
		item.append(
			"custom_ury_price_approval_limits",
			{"level": 2, "approval_percentage_limit": 100, "approver_role": "Finance Head"},
		)
		item.save(ignore_permissions=True)

		within = self._purchase_invoice(item, 120).insert(ignore_permissions=True)
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request",
				{"reference_name": within.name, "control_type": "purchase_price"},
			)
		)
		over = self._purchase_invoice(item, 130).insert(ignore_permissions=True)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": over.name, "control_type": "purchase_price"}
		)
		self.assertTrue(request)

	def test_purchase_price_warning_limit_is_hike_amount(self):
		item = self._price_control_item()
		# With reference 100 and warning price limit 15, warning starts at rate 115.
		item.set("custom_ury_price_warning_limits", [])
		item.append(
			"custom_ury_price_warning_limits",
			{"branch": self.branch.name, "warning_price_limit": 15, "enabled": 1},
		)
		item.save(ignore_permissions=True)

		frappe.message_log = []
		self._purchase_invoice(item, 110).insert(ignore_permissions=True)
		self.assertNotIn("exceeds", str(frappe.message_log))

		frappe.message_log = []
		self._purchase_invoice(item, 120).insert(ignore_permissions=True)
		self.assertIn("exceeds", str(frappe.message_log))

	def test_branch_wise_warning_limits_are_used_per_branch(self):
		item = self._price_control_item()
		# Default branch row: warning price 10 (rate 115 triggers warning)
		# Second branch row: warning price 50 (rate 115 is below warning)
		item.append(
			"custom_ury_price_warning_limits",
			{
				"branch": self.branch2.name,
				"warning_price_limit": 50,
				"enabled": 1,
			},
		)
		item.save(ignore_permissions=True)
		frappe.message_log = []
		branch_invoice = self._purchase_invoice(item, 115).insert(ignore_permissions=True)
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request",
				{"reference_name": branch_invoice.name, "control_type": "purchase_price"},
			)
		)
		# Default branch warning should still trigger for rate 115
		self.assertIn("exceeds", str(frappe.message_log))

		# Second branch invoice should not trigger warning because its limit is higher
		frappe.message_log = []
		other_invoice = self._purchase_invoice(item, 115, self.branch2)
		other_invoice.insert(ignore_permissions=True)
		self.assertNotIn("exceeds", str(frappe.message_log))

	def test_purchase_price_review_details_include_comparison_and_triggers(self):
		item = self._price_control_item()
		doc = self._purchase_invoice(item, 125).insert(ignore_permissions=True)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": doc.name, "control_type": "purchase_price"}
		)
		comparison = json.loads(request.details)[0]
		self.assertEqual(comparison["item_code"], item.name)
		self.assertEqual(comparison["item_name"], item.item_name)
		self.assertEqual(comparison["quantity"], 1)
		self.assertEqual(comparison["uom"], item.stock_uom)
		self.assertEqual(comparison["currency"], doc.currency)
		self.assertEqual(comparison["reference_rate"], 100)
		self.assertEqual(comparison["reference_source"], "Price List")
		self.assertEqual(comparison["price_list_reference_rate"], 100)
		self.assertEqual(comparison["last_purchase_rate"], 0)
		self.assertEqual(comparison["rate"], 125)
		self.assertEqual(comparison["difference"], 25)
		self.assertEqual(comparison["percentage"], 25)
		self.assertEqual(comparison["approval_level"], 2)
		self.assertEqual(comparison["warning_limits"], {"price_limit": 10, "percentage_limit": 0})
		limits = {row["level"]: row for row in comparison["approval_limits"]}
		self.assertTrue(limits[1]["amount_crossed"])
		self.assertFalse(limits[1]["percentage_crossed"])
		self.assertFalse(limits[2]["amount_crossed"])
		self.assertFalse(limits[2]["percentage_crossed"])

		self.approver.add_roles("Finance Head", "Purchase User")
		frappe.set_user(self.approver.name)
		view = get_document_approvals(doc.doctype, doc.name)[0]
		self.assertEqual(view["price_comparisons"], [comparison])
		self.assertEqual(view["branch"], self.branch.name)

	def test_purchase_price_telegram_message_includes_item_details(self):
		item = self._price_control_item()
		doc = self._purchase_invoice(item, 125).insert(ignore_permissions=True)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": doc.name, "control_type": "purchase_price"}
		)
		message = _message(request, "price_hike")
		self.assertIn("PURCHASE PRICE APPROVAL REQUIRED", message)
		self.assertIn(f"Transaction: Purchase Invoice {doc.name}", message)
		self.assertIn(f"Item: {item.name}", message)
		self.assertIn("Reference Price: 100", message)
		self.assertIn("Current Purchase Rate: 125", message)
		self.assertIn("Price Increase: 25.0 (25.00%)", message)
		self.assertIn("Approval Level: Level 2", message)
		self.assertIn("Approver: Restaurant Manager", message)

	def test_purchase_price_telegram_message_for_approved_event(self):
		item = self._price_control_item()
		doc = self._purchase_invoice(item, 125).insert(ignore_permissions=True)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": doc.name, "control_type": "purchase_price"}
		)
		message = _message(request, "approved")
		self.assertIn("PURCHASE PRICE APPROVED", message)
		self.assertIn(f"Transaction: Purchase Invoice {doc.name}", message)
		self.assertIn(f"Item: {item.name}", message)

	def test_order_needs_no_price_approval_and_receipt_is_blocked(self):
		self.approver.add_roles("Finance Head")
		item = self._price_control_item()
		po = self._purchase_order(item, 125).insert(ignore_permissions=True)
		po.submit()
		self.assertEqual(po.docstatus, 1)
		self.assertFalse(frappe.db.exists("URY Approval Request", {"reference_name": po.name}))
		self.assertEqual(frappe.db.get_value("Item", item.name, "last_purchase_rate"), 125)

		pr = make_purchase_receipt_from_order(po.name)
		pr.posting_time = "01:35:00"
		pr.insert(ignore_permissions=True)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": pr.name, "control_type": "purchase_price"}
		)
		comparison = json.loads(request.details)[0]
		self.assertEqual(comparison["reference_rate"], 100)
		self.assertEqual(comparison["difference"], 25)
		with self.assertRaisesRegex(frappe.PermissionError, "Purchase Price approval is required"):
			pr.submit()
		self._approve(request)
		pr.reload()
		pr.submit()
		self.assertEqual(pr.docstatus, 1)

	def test_order_updating_the_price_list_does_not_hide_the_receipt_hike(self):
		item = self._price_control_item()
		self._set_auto_update_item_prices(1)
		self.approver.add_roles("Finance Head")
		po = self._purchase_order(item, 125).insert(ignore_permissions=True)
		po.submit()
		self.assertEqual(frappe.db.get_value("Item Price", self.item_price.name, "price_list_rate"), 125)
		self.assertFalse(frappe.db.exists("URY Approval Request", {"reference_name": po.name}))

		pr = make_purchase_receipt_from_order(po.name)
		pr.posting_time = "01:35:00"
		pr.insert(ignore_permissions=True)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": pr.name, "control_type": "purchase_price"}
		)
		self.assertEqual(json.loads(request.details)[0]["reference_rate"], 100)
		with self.assertRaises(frappe.PermissionError):
			pr.submit()

	def test_order_rate_does_not_replace_the_last_received_rate(self):
		item = self._price_control_item()
		self._purchase_invoice(item, 110).insert(ignore_permissions=True).submit()
		self._purchase_order(item, 135).insert(ignore_permissions=True).submit()
		self.assertEqual(frappe.db.get_value("Item", item.name, "last_purchase_rate"), 135)
		self.assertEqual(purchases.last_bought_rate(item.name), 110)
		self.assertEqual(purchases.get_item_reference_price(item.name), 110)

		pi = self._purchase_invoice(item, 135).insert(ignore_permissions=True)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": pi.name, "control_type": "purchase_price"}
		)
		self.assertEqual(json.loads(request.details)[0]["reference_rate"], 110)

	def test_last_purchase_rate_set_on_item_is_used_without_any_purchase(self):
		item = self._price_control_item()
		frappe.db.set_value("Item", item.name, "last_purchase_rate", 90)
		self.assertEqual(purchases.last_bought_rate(item.name), 90)

	def test_patch_closes_only_waiting_order_price_requests(self):
		from ury.patches.v3_63.close_purchase_order_price_requests import execute

		self.approver.add_roles("Finance Head")
		item = self._price_control_item()
		po = self._purchase_order(item, 125).insert(ignore_permissions=True)
		pi = self._purchase_invoice(item, 125).insert(ignore_permissions=True)
		levels = [{"level": 1, "approver_role": "Restaurant Manager", "approver_user": None}]
		order_request = service.request_approval(po, "purchase_price", self.branch.name, levels=levels)
		invoice_request = frappe.get_doc("URY Approval Request", {"reference_name": pi.name})
		execute()
		execute()
		self.assertEqual(order_request.reload().status, "Invalidated")
		self.assertEqual(invoice_request.reload().status, "Pending")

	def test_reject_needs_remarks(self):
		self.approver.add_roles("Finance Head")
		pi = self._purchase_invoice(self._price_control_item(), 125).insert(ignore_permissions=True)
		request = frappe.get_doc("URY Approval Request", {"reference_name": pi.name})
		frappe.set_user(self.approver.name)
		self.addCleanup(frappe.set_user, "Administrator")
		for remarks in (None, "", "   "):
			with self.assertRaisesRegex(frappe.ValidationError, "Enter remarks"):
				decide_approval(request.name, "reject", remarks)
		self.assertEqual(request.reload().status, "Pending")
		decide_approval(request.name, "reject", "Too expensive")
		self.assertEqual(request.reload().status, "Rejected")

	def test_purchase_price_is_inherited_from_approved_pr_to_pi(self):
		self.approver.add_roles("Finance Head", "Purchase User")
		item = self._price_control_item()
		po = self._purchase_order(item, 125).insert(ignore_permissions=True)
		po.submit()

		pr = make_purchase_receipt_from_order(po.name)
		pr.posting_time = "01:35:00"
		pr.insert(ignore_permissions=True)
		self._approve(
			frappe.get_doc(
				"URY Approval Request", {"reference_name": pr.name, "control_type": "purchase_price"}
			)
		)
		pr.reload()
		pr.submit()

		pi = make_purchase_invoice_from_receipt(pr.name)
		pi.posting_time = "01:40:00"
		pi.insert(ignore_permissions=True)
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request",
				{"reference_name": pi.name, "control_type": "purchase_price"},
			)
		)
		pi.submit()
		self.assertEqual(pi.docstatus, 1)

	def test_purchase_price_no_source_link_requires_new_approval(self):
		self._configure("purchase_price")
		self.approver.add_roles("Finance Head", "Purchase User")
		item = self._price_control_item()
		pi = self._purchase_invoice(item, 135).insert(ignore_permissions=True)
		pi_request = frappe.get_doc(
			"URY Approval Request", {"reference_name": pi.name, "control_type": "purchase_price"}
		)
		self.assertEqual(pi_request.current_level, 2)

	def test_price_hike_prefers_last_purchase_rate_without_price_list_lookup(self):
		item = self._price_control_item()
		item.custom_ury_enable_price_control = 0
		item.save(ignore_permissions=True)
		history = self._purchase_invoice(item, 116).insert(ignore_permissions=True)
		history.submit()
		item.reload()
		self.assertEqual(item.last_purchase_rate, 116)
		item.custom_ury_enable_price_control = 1
		item.save(ignore_permissions=True)

		doc = self._purchase_invoice(item, 137)
		with patch("ury.ury.approval.purchases._price_list_price") as price_list_lookup:
			doc.set_new_name()
			purchases.before_validate(doc)
			doc.insert(ignore_permissions=True)
		purchases.validate(doc)
		price_list_lookup.assert_not_called()
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": doc.name, "control_type": "purchase_price"}
		)
		comparison = json.loads(request.details)[0]
		self.assertEqual(comparison["reference_rate"], 116)
		self.assertEqual(comparison["last_purchase_rate"], 116)
		self.assertEqual(comparison["reference_source"], "Last Purchase Rate")
		self.assertEqual(comparison["price_list_reference_rate"], 0)
		self.assertEqual(comparison["difference"], 21)
		self.assertIn("exceeds the Last Purchase Rate 116", comparison["warning"])

	def test_last_bought_rate_converts_currency_and_uom(self):
		item = self._price_control_item()
		self._purchase_invoice(item, 116).insert(ignore_permissions=True).submit()
		self.assertEqual(purchases.last_bought_rate(item.name, None, 80, 10), 14.5)

	def test_price_hike_uses_document_price_list_and_approvers_with_legacy_item_limits(self):
		item = self._price_control_item()
		currency = frappe.get_cached_value("Company", self.company, "default_currency")
		other_price_list = frappe.get_doc(
			{
				"doctype": "Price List",
				"price_list_name": f"URY Other Buying {random_string(8)}",
				"currency": currency,
				"buying": 1,
				"enabled": 1,
			}
		).insert(ignore_permissions=True)
		self.branch2.custom_ury_master_approval_control = 1
		self.branch2.set("custom_ury_purchase_approval_levels", [])
		self.branch2.append(
			"custom_ury_purchase_approval_levels", {"level": 1, "approver_role": "Finance Head"}
		)
		self.branch2.append(
			"custom_ury_purchase_approval_levels", {"level": 2, "approver_role": "Restaurant Manager"}
		)
		self.branch2.save(ignore_permissions=True)
		frappe.get_doc(
			{
				"doctype": "Item Price",
				"item_code": item.name,
				"price_list": other_price_list.name,
				"buying": 1,
				"currency": currency,
				"uom": item.stock_uom,
				"price_list_rate": 110,
				"valid_from": nowdate(),
			}
		).insert(ignore_permissions=True)

		first_branch_doc = self._purchase_invoice(item, 125).insert(ignore_permissions=True)
		first_request = frappe.get_doc(
			"URY Approval Request",
			{"reference_name": first_branch_doc.name, "control_type": "purchase_price"},
		)
		self.assertEqual(json.loads(first_request.approval_plan)[-1]["approver_role"], "Restaurant Manager")

		other_branch_doc = self._purchase_invoice(item, 125)
		other_branch_doc.custom_ury_branch = self.branch2.name
		other_branch_doc.buying_price_list = other_price_list.name
		other_branch_doc.items[0].cost_center = self.other_cost_center
		other_branch_doc.insert(ignore_permissions=True)
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request",
				{"reference_name": other_branch_doc.name, "control_type": "purchase_price"},
			)
		)

		other_branch_approval = self._purchase_invoice(item, 140)
		other_branch_approval.custom_ury_branch = self.branch2.name
		other_branch_approval.buying_price_list = other_price_list.name
		other_branch_approval.items[0].cost_center = self.other_cost_center
		other_branch_approval.insert(ignore_permissions=True)
		other_request = frappe.get_doc(
			"URY Approval Request",
			{"reference_name": other_branch_approval.name, "control_type": "purchase_price"},
		)
		self.assertEqual(other_request.current_level, 2)
		self.assertEqual(json.loads(other_request.approval_plan)[-1]["approver_role"], "Restaurant Manager")
		self.assertEqual(len(item.custom_ury_price_approval_limits), 2)

	def test_purchase_price_amount_or_percentage_crossing_routes_higher(self):
		item = self._price_control_item()
		first_limit = item.custom_ury_price_approval_limits[0]
		first_limit.approval_price_limit = 25
		first_limit.approval_percentage_limit = 15
		item.save(ignore_permissions=True)
		percentage_crossing = self._purchase_invoice(item, 120).insert(ignore_permissions=True)
		request = frappe.get_doc(
			"URY Approval Request",
			{"reference_name": percentage_crossing.name, "control_type": "purchase_price"},
		)
		self.assertEqual(request.current_level, 2)
		first_limit.approval_price_limit = 15
		first_limit.approval_percentage_limit = 25
		item.save(ignore_permissions=True)
		amount_crossing = self._purchase_invoice(item, 120).insert(ignore_permissions=True)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": amount_crossing.name, "control_type": "purchase_price"}
		)
		self.assertEqual(request.current_level, 2)

	def test_purchase_price_supports_three_levels_and_mixed_escalation(self):
		item = self._price_control_item()
		item.append(
			"custom_ury_price_approval_limits",
			{
				"level": 3,
				"approval_price_limit": 40,
				"approval_percentage_limit": 40,
				"approver_role": "Finance Head",
			},
		)
		item.save(ignore_permissions=True)
		levels = [
			{"level": 1, "approver_role": "Restaurant Manager", "approver_user": None},
			{"level": 2, "approver_role": "Finance Head", "approver_user": None},
			{"level": 3, "approver_role": "Finance Head", "approver_user": None},
		]
		cases = (
			("amount-only", ((10, 90), (20, 95), (30, 99)), 1015, 1000, 2),
			("percentage-only", ((100, 10), (200, 20), (300, 30)), 1110, 1000, 2),
			("amount-level-1-percentage-level-2", ((10, 99), (20, 1), (30, 2)), 1015, 1000, 3),
			("percentage-level-1-amount-level-2", ((100, 1), (1, 20), (2, 30)), 1015, 1000, 3),
			("all-levels", ((10, 10), (20, 20), (30, 30)), 1310, 1000, 3),
			("below-first-level", ((10, 10), (20, 20), (30, 30)), 1005, 1000, None),
		)
		for name, limits, rate, reference, expected_level in cases:
			with self.subTest(name=name):
				item.set("custom_ury_price_approval_limits", [])
				for level, (amount, percentage) in enumerate(limits, 1):
					item.append(
						"custom_ury_price_approval_limits",
						{
							"level": level,
							"approval_price_limit": amount,
							"approval_percentage_limit": percentage,
							"approver_role": "Restaurant Manager" if level == 1 else "Finance Head",
						},
					)
				result = purchases._evaluate_row(
					frappe._dict(item_code=item.name, rate=rate),
					item,
					levels,
					{
						"reference_rate": reference,
						"reference_source": "Price List",
						"price_list": "Audit Buying",
					},
				)
				self.assertEqual(result.get("approval_level"), expected_level)

	def test_real_purchase_price_approval_blocks_then_allows_submit(self):
		item = self._price_control_item()
		self.approver.add_roles("Finance Head")
		doc = self._purchase_invoice(item, 125).insert(ignore_permissions=True)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": doc.name, "control_type": "purchase_price"}
		)
		self.assertEqual(request.document_version_hash, document_hash(frappe.get_doc(doc.doctype, doc.name)))
		with self.assertRaises(frappe.PermissionError):
			doc.submit()
		doc.reload()
		frappe.set_user(self.approver.name)
		decide_approval(request.name, "approve")
		frappe.set_user("Administrator")
		doc.submit()
		self.assertEqual(doc.docstatus, 1)

	def test_purchase_price_client_submit_ignores_onload_metadata(self):
		item = self._price_control_item()
		self.approver.add_roles("Finance Head")
		doc = self._purchase_invoice(item, 125).insert(ignore_permissions=True)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": doc.name, "control_type": "purchase_price"}
		)
		self._approve(request)
		doc.reload()
		payload = doc.as_dict()
		payload["__onload"] = {"desk_metadata": True}
		payload["in_words"] = ""
		payload["base_in_words"] = ""
		request.reload()
		self.assertEqual(document_hash(frappe.get_doc(payload)), request.document_version_hash)
		client_submit(payload)
		self.assertEqual(frappe.db.get_value("Purchase Invoice", doc.name, "docstatus"), 1)

	def test_native_last_purchase_rate_refresh_keeps_document_hash(self):
		doc = self._purchase_order(self._price_control_item(), 125).insert(ignore_permissions=True)
		doc.reload()
		before = document_hash(doc)
		doc.items[0].last_purchase_rate = (doc.items[0].last_purchase_rate or 0) + 1
		self.assertEqual(document_hash(doc), before)

	def test_purchase_receipt_client_submit_ignores_received_stock_qty_lifecycle(self):
		item = self._price_control_item()
		self.approver.add_roles("Finance Head")
		po = self._purchase_order(item, 125).insert(ignore_permissions=True)
		po.submit()
		pr = make_purchase_receipt_from_order(po.name)
		pr.posting_time = "01:35:00"
		pr.items[0].purchase_order = None
		pr.items[0].purchase_order_item = None
		for fieldname in (
			"rate",
			"base_rate",
			"net_rate",
			"base_net_rate",
			"amount",
			"base_amount",
			"net_amount",
			"base_net_amount",
		):
			pr.items[0].set(fieldname, 150)
		pr.insert(ignore_permissions=True)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": pr.name, "control_type": "purchase_price"}
		)
		comparison = json.loads(request.details)[0]
		self.assertEqual(comparison["reference_rate"], 100)
		self.assertEqual(comparison["reference_source"], "Price List")
		self.assertEqual(comparison["rate"], 150)
		self._approve(request)
		pr.reload()
		payload = pr.as_dict()
		payload["__onload"] = {"desk_metadata": True}
		payload["items"][0]["received_stock_qty"] = 1
		self.assertEqual(document_hash(frappe.get_doc(payload)), request.document_version_hash)
		client_submit(payload)
		self.assertEqual(frappe.db.get_value("Purchase Receipt", pr.name, "docstatus"), 1)

	def test_purchase_approval_survives_native_item_price_auto_update(self):
		item = self._price_control_item()
		self._set_auto_update_item_prices(1)
		self.approver.add_roles("Finance Head")
		doc = self._purchase_invoice(item, 125).insert(ignore_permissions=True)
		self.assertEqual(frappe.db.get_value("Item Price", self.item_price.name, "price_list_rate"), 125)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": doc.name, "control_type": "purchase_price"}
		)
		self.assertEqual(json.loads(request.details)[0]["reference_rate"], 100)
		with self.assertRaises(frappe.PermissionError):
			doc.submit()
		doc.reload()
		frappe.set_user(self.approver.name)
		decide_approval(request.name, "approve")
		frappe.set_user("Administrator")
		doc.submit()
		self.assertEqual(doc.docstatus, 1)

	def test_missing_price_list_price_requires_exception_approval(self):
		item = self._price_control_item()
		self.item_price.delete()
		for row in frappe.get_all("Item Price", filters={"item_code": item.name}, fields=["name"]):
			frappe.delete_doc("Item Price", row.name, force=True, ignore_permissions=True)
		self.approver.add_roles("Finance Head")
		frappe.message_log = []
		doc = self._purchase_invoice(item, 150).insert(ignore_permissions=True)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": doc.name, "control_type": "purchase_price"}
		)
		self.assertEqual(request.current_level, 2)
		self.assertIn("No Last Purchase Rate or Price List price", str(frappe.message_log))
		with self.assertRaises(frappe.PermissionError):
			doc.submit()
		self._approve(request)
		doc.reload()
		doc.submit()
		self.assertEqual(doc.docstatus, 1)

	def test_changed_purchase_rate_invalidates_price_approval(self):
		item = self._price_control_item()
		self.approver.add_roles("Finance Head")
		doc = self._purchase_invoice(item, 125).insert(ignore_permissions=True)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": doc.name, "control_type": "purchase_price"}
		)
		frappe.set_user(self.approver.name)
		decide_approval(request.name, "approve")
		frappe.set_user("Administrator")
		doc.items[0].rate = 126
		doc.save(ignore_permissions=True)
		request.reload()
		new_request = frappe.get_doc(
			"URY Approval Request", {"reference_name": doc.name, "control_type": "purchase_price"}
		)
		self.assertEqual(request.status, "Invalidated")
		self.assertEqual(new_request.status, "Pending")
		self.assertNotEqual(request.name, new_request.name)

	def test_purchase_price_snapshot_cannot_be_forged(self):
		item = self._price_control_item()
		doc = self._purchase_invoice(item, 125).insert(ignore_permissions=True)
		forged = json.loads(doc.custom_ury_price_control_snapshot)
		for snapshot in forged.values():
			snapshot["reference_rate"] = 10000
		doc.custom_ury_price_control_snapshot = json.dumps(forged)
		doc.save(ignore_permissions=True)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": doc.name, "control_type": "purchase_price"}
		)
		self.assertEqual(request.status, "Pending")
		self.assertEqual(json.loads(request.details)[0]["reference_rate"], 100)
		with self.assertRaises(frappe.PermissionError):
			doc.submit()

	def test_item_price_control_does_not_depend_on_branch_purchase_switch(self):
		item = self._price_control_item()
		self.branch.custom_ury_enable_purchase_approval = 0
		self.branch.save(ignore_permissions=True)
		doc = self._purchase_invoice(item, 125).insert(ignore_permissions=True)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": doc.name, "control_type": "purchase_price"}
		)
		self.assertEqual(request.status, "Pending")
		with self.assertRaises(frappe.PermissionError):
			doc.submit()

	def test_real_expense_above_budget_requires_above_budget_role(self):
		self._configure("expense")
		self._budget()
		self.approver.add_roles("Finance Head")
		doc = self._persisted_advance(10001)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": doc.name, "control_type": "expense"}
		)
		plan = json.loads(request.approval_plan)
		self.assertEqual(len(plan), 1)
		self.assertEqual(plan[0]["level"], 1)
		self.assertEqual(plan[0]["approver_role"], "Finance Head")
		self.assertEqual(request.current_level, 1)
		with self.assertRaises(frappe.PermissionError):
			doc.submit()
		doc.reload()
		self._approve(request)
		request.reload()
		self.assertEqual(request.status, "Approved")
		frappe.set_user("Administrator")
		doc.submit()
		self.assertEqual(doc.docstatus, 1)

	def test_audit_expense_budget_boundaries_and_approval_routing(self):
		self.approver.add_roles("Restaurant Manager", "Finance Head")
		for amount, expected_role, expected_remaining in (
			(30000, "Restaurant Manager", 10000),
			(40000, "Restaurant Manager", 0),
			(60000, "Finance Head", -20000),
		):
			with self.subTest(amount=amount):
				self.branch.custom_ury_master_approval_control = 0
				self.branch.custom_ury_enable_expense_approval = 0
				self.branch.save(ignore_permissions=True)
				self.cost_center = self._make_cost_center(self.branch)
				self._budget(budget_amount=150000, distribution_frequency="Yearly")
				self._book_actual_expense(75000)
				item = make_item(is_stock_item=0)
				purchase_order = self._purchase_order(item, 35000).insert(ignore_permissions=True)
				purchase_order.submit()
				self._configure("expense")
				doc = self._persisted_advance(amount)
				request = frappe.get_doc(
					"URY Approval Request",
					{"reference_doctype": doc.doctype, "reference_name": doc.name, "control_type": "expense"},
				)
				plan = json.loads(request.approval_plan)
				self.assertEqual([level["approver_role"] for level in plan], [expected_role])
				details = json.loads(request.details)
				self.assertEqual(details[0]["available"], 40000)
				self.assertEqual(details[0]["amount"], amount)
				self.assertEqual(details[0]["available"] - amount, expected_remaining)
				reservation = frappe.get_doc("URY Budget Reservation", {"reference_name": doc.name})
				self.assertEqual(reservation.status, "Reserved")
				with self.assertRaises(frappe.PermissionError):
					doc.submit()
				doc.reload()
				frappe.set_user(self.approver.name)
				decide_approval(request.name, "approve")
				frappe.set_user("Administrator")
				request.reload()
				self.assertEqual(request.status, "Approved")
				doc.submit()
				self.assertEqual(doc.docstatus, 1)
				self.assertEqual(reservation.reload().status, "Consumed")

	def test_purchase_total_below_first_threshold_need_no_approval(self):
		self._configure_purchase_total()
		doc = self._purchase_invoice(make_item(is_stock_item=0), 99).insert(ignore_permissions=True)
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request",
				{"reference_name": doc.name, "control_type": "purchase_total"},
			)
		)
		doc.submit()
		self.assertEqual(doc.docstatus, 1)

	def test_purchase_total_at_first_threshold_requires_level_one_approval(self):
		self._configure_purchase_total()
		doc = self._purchase_invoice(make_item(is_stock_item=0), 100).insert(ignore_permissions=True)
		request = self._purchase_total_request(doc)
		self.assertEqual(request.current_level, 1)
		self._approve(request)
		doc.submit()
		self.assertEqual(doc.docstatus, 1)

	def test_purchase_total_above_threshold_blocks_until_highest_matching_approval(self):
		self._configure_purchase_total((500, 600))
		self.approver.add_roles("Finance Head")
		doc = self._purchase_invoice(make_item(is_stock_item=0), 600).insert(ignore_permissions=True)
		request = self._purchase_total_request(doc)
		self.assertEqual(request.current_level, 2)
		self.assertEqual(len(json.loads(request.approval_plan)), 1)
		self.assertEqual(request.requested_amount, 600)
		with self.assertRaises(frappe.PermissionError):
			doc.submit()
		doc.reload()
		self._approve(request)
		doc.submit()
		self.assertEqual(doc.docstatus, 1)
		self.assertTrue(
			frappe.db.exists(
				"URY Approval Log",
				{"approval_request": request.name, "action": "approve", "approver": self.approver.name},
			)
		)

	def test_purchase_total_above_highest_threshold_uses_highest_level_only(self):
		self._configure_purchase_total()
		doc = self._purchase_invoice(make_item(is_stock_item=0), 250).insert(ignore_permissions=True)
		request = self._purchase_total_request(doc)
		self.assertEqual(request.current_level, 2)
		self.assertEqual(len(json.loads(request.approval_plan)), 1)

	def test_purchase_total_uses_company_currency_grand_total(self):
		self._configure_purchase_total()
		doc = self._purchase_invoice(make_item(is_stock_item=0), 60)
		doc.grand_total = 60
		doc.base_grand_total = 125
		doc.conversion_rate = 2
		purchase_totals.validate(doc)
		request = self._purchase_total_request(doc)
		details = json.loads(request.details)
		self.assertEqual(request.requested_amount, 125)
		self.assertEqual(details["amount_field"], "base_grand_total")
		self.assertEqual(details["amount"], 125)
		self.assertEqual(details["transaction_grand_total"], 60)
		self.assertEqual(details["conversion_rate"], 2)

	def test_purchase_total_covers_confirmed_purchasing_doctypes(self):
		self._configure_purchase_total()
		for doctype in ("Purchase Invoice", "Purchase Receipt"):
			with self.subTest(doctype=doctype):
				doc = frappe.get_doc(
					{
						"doctype": doctype,
						"name": f"URY-TOTAL-{random_string(8)}",
						"company": self.company,
						"custom_ury_branch": self.branch.name,
						"currency": "INR",
						"conversion_rate": 1,
						"grand_total": 200,
						"base_grand_total": 200,
					}
				)
				purchase_totals.validate(doc)
				request = self._purchase_total_request(doc)
				self.assertEqual(request.reference_doctype, doctype)
				self.assertEqual(request.current_level, 2)
				with self.assertRaises(frappe.PermissionError):
					purchase_totals.before_submit(doc)

	def test_purchase_order_is_excluded_from_purchase_total_approval(self):
		self._configure_purchase_total()
		doc = self._purchase_order(make_item(is_stock_item=0), 200).insert(ignore_permissions=True)
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request",
				{"reference_name": doc.name, "control_type": "purchase_total"},
			)
		)
		doc.submit()
		self.assertEqual(doc.docstatus, 1)

	def test_approved_po_pr_pi_have_independent_approvals_and_cancellation(self):
		self._configure_purchase_total((500, 600))
		self.approver.add_roles("Finance Head")
		po = self._submitted_purchase_order()
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request",
				{"reference_name": po.name, "control_type": "purchase_total"},
			)
		)

		pr = make_purchase_receipt_from_order(po.name)
		pr.posting_time = "01:35:00"
		pr.insert(ignore_permissions=True)
		self.assertEqual(pr.custom_ury_branch, self.branch.name)
		self.assertEqual(pr.items[0].purchase_order, po.name)
		self.assertEqual(pr.items[0].purchase_order_item, po.items[0].name)
		pr_request = self._purchase_total_request(pr)
		self.assertEqual(pr_request.current_level, 2)
		pr.save(ignore_permissions=True)
		self.assertEqual(self._purchase_total_request(pr).name, pr_request.name)
		self._approve(pr_request)
		pr.submit()

		pi = make_purchase_invoice_from_receipt(pr.name)
		pi.posting_time = "01:40:00"
		pi.insert(ignore_permissions=True)
		self.assertEqual(pi.custom_ury_branch, self.branch.name)
		self.assertEqual(pi.items[0].purchase_receipt, pr.name)
		self.assertEqual(pi.items[0].pr_detail, pr.items[0].name)
		self.assertEqual(pi.items[0].purchase_order, po.name)
		self.assertEqual(pi.items[0].po_detail, po.items[0].name)
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request",
				{"reference_name": pi.name, "control_type": "purchase_total"},
			)
		)
		pi.submit()
		self.assertEqual(pi.docstatus, 1)
		self.assertEqual(pr_request.reload().status, "Approved")

		pi.reload().cancel()
		self.assertEqual(pr_request.reload().status, "Approved")
		pr.reload().cancel()
		self.assertEqual(pr_request.reload().status, "Invalidated")
		po.reload().cancel()

	def test_direct_po_to_purchase_invoice_requires_separate_total_approval(self):
		self._configure_purchase_total((500, 600))
		po = self._submitted_purchase_order()
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request",
				{"reference_name": po.name, "control_type": "purchase_total"},
			)
		)
		pi = make_purchase_invoice_from_order(po.name)
		pi.posting_time = "01:55:00"
		pi.insert(ignore_permissions=True)
		self.assertEqual(pi.custom_ury_branch, self.branch.name)
		self.assertEqual(pi.items[0].purchase_order, po.name)
		self.assertEqual(pi.items[0].po_detail, po.items[0].name)
		pi_request = self._purchase_total_request(pi)
		self.assertEqual(pi_request.current_level, 2)
		self._approve(pi_request)
		pi.submit()
		self.assertEqual(pi.docstatus, 1)

	def test_purchase_invoice_changes_reevaluate_total_approval(self):
		self._configure_purchase_total((500, 600))
		po = self._submitted_purchase_order(rate=300, qty=2)
		pi = make_purchase_invoice_from_order(po.name)
		pi.insert(ignore_permissions=True)
		original_request = self._purchase_total_request(pi)
		self._approve(original_request)

		pi.remarks = "Updated supplier reference note"
		pi.save(ignore_permissions=True)
		self.assertEqual(original_request.reload().status, "Approved")
		self.assertEqual(self._purchase_total_request(pi).name, original_request.name)

		pi.items[0].rate = 650
		with self.assertRaisesRegex(frappe.ValidationError, "Rate must be same as Purchase Order"):
			pi.save(ignore_permissions=True)
		pi.reload()
		self.assertEqual(original_request.reload().status, "Approved")

		pi.items[0].qty = 1.75
		pi.save(ignore_permissions=True)
		self.assertEqual(original_request.reload().status, "Invalidated")
		changed_request = self._purchase_total_request(pi)
		self.assertNotEqual(changed_request.name, original_request.name)
		self.assertEqual(changed_request.status, "Pending")
		with self.assertRaises(frappe.PermissionError):
			client_submit(pi.as_dict())
		self.assertEqual(frappe.db.get_value("Purchase Invoice", pi.name, "docstatus"), 0)

		pi.items[0].qty = 1
		pi.save(ignore_permissions=True)
		self.assertEqual(changed_request.reload().status, "Invalidated")
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request",
				{
					"reference_name": pi.name,
					"control_type": "purchase_total",
					"status": ["in", ["Pending", "Approved", "Changes Requested"]],
				},
			)
		)
		pi.submit()
		self.assertEqual(pi.docstatus, 1)

	def test_purchase_receipt_changes_reevaluate_total_approval(self):
		self._configure_purchase_total((500, 600))
		po = self._submitted_purchase_order(rate=300, qty=2)
		pr = make_purchase_receipt_from_order(po.name)
		pr.insert(ignore_permissions=True)
		original_request = self._purchase_total_request(pr)
		self._approve(original_request)
		pr.items[0].qty = 1.75
		pr.items[0].received_qty = 1.75
		pr.save(ignore_permissions=True)
		self.assertEqual(original_request.reload().status, "Invalidated")
		changed_request = self._purchase_total_request(pr)
		self.assertEqual(changed_request.status, "Pending")
		with self.assertRaises(frappe.PermissionError):
			pr.submit()
		pr.reload()
		pr.items[0].qty = 1
		pr.items[0].received_qty = 1
		pr.save(ignore_permissions=True)
		self.assertEqual(changed_request.reload().status, "Invalidated")
		pr.submit()
		self.assertEqual(pr.docstatus, 1)

	def test_purchase_invoice_branch_change_uses_new_branch_roles_and_limits(self):
		self._configure_purchase_total((500, 600))
		self.branch2.custom_ury_master_approval_control = 1
		self.branch2.custom_ury_enable_purchase_approval = 1
		self.branch2.set("custom_ury_purchase_approval_levels", [])
		self.branch2.append(
			"custom_ury_purchase_approval_levels",
			{"level": 1, "approver_role": "Restaurant Manager", "payment_limit": 500},
		)
		self.branch2.append(
			"custom_ury_purchase_approval_levels",
			{"level": 2, "approver_role": "Restaurant Manager", "payment_limit": 600},
		)
		self.branch2.save(ignore_permissions=True)
		po = self._submitted_purchase_order()
		pi = make_purchase_invoice_from_order(po.name)
		pi.insert(ignore_permissions=True)
		original_request = self._purchase_total_request(pi)
		self._approve(original_request)

		pi.custom_ury_branch = self.branch2.name
		pi.items[0].cost_center = self.other_cost_center
		pi.save(ignore_permissions=True)
		self.assertEqual(original_request.reload().status, "Invalidated")
		changed_request = self._purchase_total_request(pi)
		self.assertEqual(changed_request.branch, self.branch2.name)
		self.assertEqual(json.loads(changed_request.approval_plan)[-1]["approver_role"], "Restaurant Manager")
		with self.assertRaises(frappe.PermissionError):
			pi.submit()
		pi.reload()
		self._approve(changed_request)
		pi.submit()
		self.assertEqual(pi.docstatus, 1)

	def test_purchase_invoice_rate_change_reevaluates_price_hike_independently(self):
		item = self._price_control_item()
		self._configure_purchase_total((1000, 2000))
		self.approver.add_roles("Finance Head")
		pi = self._purchase_invoice(item, 125).insert(ignore_permissions=True)
		original_request = frappe.get_doc(
			"URY Approval Request", {"reference_name": pi.name, "control_type": "purchase_price"}
		)
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request", {"reference_name": pi.name, "control_type": "purchase_total"}
			)
		)
		self._approve(original_request)
		pi.items[0].rate = 130
		pi.save(ignore_permissions=True)
		self.assertEqual(original_request.reload().status, "Invalidated")
		changed_request = frappe.get_doc(
			"URY Approval Request", {"reference_name": pi.name, "control_type": "purchase_price"}
		)
		self.assertNotEqual(changed_request.name, original_request.name)
		self.assertEqual(changed_request.status, "Pending")
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request", {"reference_name": pi.name, "control_type": "purchase_total"}
			)
		)
		with self.assertRaises(frappe.PermissionError):
			pi.submit()
		pi.reload()
		self._approve(changed_request)
		pi.submit()
		self.assertEqual(pi.docstatus, 1)

	def test_partial_receipts_and_invoices_are_evaluated_per_document(self):
		self._configure_purchase_total((500, 600))
		po = self._submitted_purchase_order()
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request",
				{"reference_name": po.name, "control_type": "purchase_total"},
			)
		)
		for _ in range(2):
			pr = make_purchase_receipt_from_order(po.name)
			pr.items[0].qty = 0.5
			pr.posting_time = "01:45:00"
			pr.insert(ignore_permissions=True)
			self.assertEqual(pr.base_grand_total, 300)
			self.assertFalse(
				frappe.db.exists(
					"URY Approval Request",
					{"reference_name": pr.name, "control_type": "purchase_total"},
				)
			)
			pr.submit()
			pi = make_purchase_invoice_from_receipt(pr.name)
			pi.posting_time = "01:50:00"
			pi.insert(ignore_permissions=True)
			self.assertEqual(pi.base_grand_total, 300)
			self.assertFalse(
				frappe.db.exists(
					"URY Approval Request",
					{"reference_name": pi.name, "control_type": "purchase_total"},
				)
			)
			pi.submit()

	def test_price_hike_below_payment_limit_stays_independent(self):
		item = self._price_control_item()
		self._configure_purchase_total((1000, 2000))
		doc = self._purchase_invoice(item, 125).insert(ignore_permissions=True)
		self.assertTrue(
			frappe.db.exists(
				"URY Approval Request", {"reference_name": doc.name, "control_type": "purchase_price"}
			)
		)
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request", {"reference_name": doc.name, "control_type": "purchase_total"}
			)
		)

	def test_purchase_total_without_price_hike_stays_independent(self):
		item = self._price_control_item()
		self._configure_purchase_total((50, 200))
		doc = self._purchase_invoice(item, 100)
		doc.items[0].qty = 2
		doc.insert(ignore_permissions=True)
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request", {"reference_name": doc.name, "control_type": "purchase_price"}
			)
		)
		request = self._purchase_total_request(doc)
		self.assertEqual(request.requested_amount, 200)
		self.assertEqual(request.current_level, 2)

	def test_price_hike_and_purchase_total_are_both_enforced(self):
		item = self._price_control_item()
		self._configure_purchase_total((50, 100))
		self.approver.add_roles("Finance Head")
		doc = self._purchase_invoice(item, 125).insert(ignore_permissions=True)
		price_request = frappe.get_doc(
			"URY Approval Request", {"reference_name": doc.name, "control_type": "purchase_price"}
		)
		total_request = self._purchase_total_request(doc)
		self._approve(total_request)
		with self.assertRaises(frappe.PermissionError):
			doc.submit()
		doc.reload()
		self.assertEqual(price_request.reload().status, "Pending")
		self._approve(price_request)
		doc.submit()
		self.assertEqual(doc.docstatus, 1)

	def test_budget_and_purchase_total_are_both_enforced_independently(self):
		self._configure_purchase_total((50, 100))
		self._configure("expense")
		self._budget()
		self.approver.add_roles("Finance Head")
		doc = self._purchase_invoice(make_item(is_stock_item=0), 125).insert(ignore_permissions=True)
		total_request = self._purchase_total_request(doc)
		expense_request = frappe.get_doc(
			"URY Approval Request", {"reference_name": doc.name, "control_type": "expense"}
		)
		self._approve(total_request)
		with self.assertRaises(frappe.PermissionError):
			doc.submit()
		doc.reload()
		self.assertEqual(expense_request.reload().status, "Pending")
		self._approve(expense_request)
		doc.submit()
		self.assertEqual(doc.docstatus, 1)
		reservation = frappe.get_doc("URY Budget Reservation", {"reference_name": doc.name})
		self.assertEqual(reservation.status, "Consumed")

	def test_document_hash_normalizes_time_representations(self):
		doc = self._purchase_invoice(make_item(is_stock_item=0), 100)
		cases = (
			("midnight", ("00:00:00", "0:00:00", time(0), timedelta(0))),
			(
				"microseconds",
				(
					"01:09:08.123456",
					"1:09:08.123456",
					time(1, 9, 8, 123456),
					timedelta(hours=1, minutes=9, seconds=8, microseconds=123456),
				),
			),
			("ten", ("10:00:00", time(10), timedelta(hours=10))),
			(
				"last second",
				(
					"23:59:59.999999",
					time(23, 59, 59, 999999),
					timedelta(hours=23, minutes=59, seconds=59, microseconds=999999),
				),
			),
		)
		for label, values in cases:
			with self.subTest(label=label):
				hashes = set()
				for value in values:
					doc.transaction_time = value
					hashes.add(document_hash(doc))
				self.assertEqual(len(hashes), 1)

	def test_document_hash_ignores_auto_posting_datetime_but_tracks_explicit_values(self):
		doc = frappe.new_doc("Purchase Receipt")
		doc.set_posting_time = 0
		doc.posting_date = "2026-11-26"
		doc.posting_time = "23:59:59"
		auto_hash = document_hash(doc)
		doc.posting_date = "2026-11-27"
		doc.posting_time = "00:00:01"
		self.assertEqual(document_hash(doc), auto_hash)

		doc.set_posting_time = 1
		explicit_hash = document_hash(doc)
		doc.posting_time = "01:00:00"
		self.assertNotEqual(document_hash(doc), explicit_hash)
		doc.posting_date = "2026-11-28"
		self.assertNotEqual(document_hash(doc), explicit_hash)

	def test_changed_purchase_total_invalidates_approval_and_blocks_submit(self):
		self._configure_purchase_total()
		self.approver.add_roles("Finance Head")
		doc = self._purchase_invoice(make_item(is_stock_item=0), 125).insert(ignore_permissions=True)
		old_request = self._purchase_total_request(doc)
		self._approve(old_request)
		doc.items[0].rate = 250
		doc.save(ignore_permissions=True)
		self.assertEqual(old_request.reload().status, "Invalidated")
		new_request = self._purchase_total_request(doc)
		self.assertNotEqual(new_request.name, old_request.name)
		self.assertEqual(new_request.status, "Pending")
		with self.assertRaises(frappe.PermissionError):
			doc.submit()

	def test_purchase_total_direct_client_submit_is_blocked(self):
		self._configure_purchase_total()
		doc = self._purchase_invoice(make_item(is_stock_item=0), 125).insert(ignore_permissions=True)
		with self.assertRaises(frappe.PermissionError):
			client_submit(doc.as_dict())
		self.assertEqual(frappe.db.get_value("Purchase Invoice", doc.name, "docstatus"), 0)

	def test_purchase_total_rejects_unauthorized_approver(self):
		self._configure_purchase_total()
		doc = self._purchase_invoice(make_item(is_stock_item=0), 200).insert(ignore_permissions=True)
		request = self._purchase_total_request(doc)
		frappe.set_user(self.requester.name)
		with self.assertRaises(frappe.PermissionError):
			decide_approval(request.name, "approve")

	def test_purchase_total_allows_self_approval_when_requester_has_approver_role(self):
		self._configure_purchase_total((100,))
		self.branch.custom_ury_enable_purchase_approval = 0
		self.branch.save(ignore_permissions=True)
		doc = self._purchase_invoice(make_item(is_stock_item=0), 125).insert(ignore_permissions=True)
		self.branch.custom_ury_enable_purchase_approval = 1
		self.branch.save(ignore_permissions=True)
		frappe.set_user(self.requester.name)
		purchase_totals.validate(doc)
		request = self._purchase_total_request(doc)
		self.assertEqual(request.requester, self.requester.name)
		decide_approval(request.name, "approve")
		request.reload()
		self.assertEqual(request.status, "Approved")

	def test_purchase_total_repeated_save_does_not_duplicate_request(self):
		self._configure_purchase_total()
		doc = self._purchase_invoice(make_item(is_stock_item=0), 125).insert(ignore_permissions=True)
		request = self._purchase_total_request(doc)
		doc.save(ignore_permissions=True)
		self.assertEqual(self._purchase_total_request(doc).name, request.name)
		self.assertEqual(
			frappe.db.count(
				"URY Approval Request", {"reference_name": doc.name, "control_type": "purchase_total"}
			),
			1,
		)

	def test_rejected_purchase_total_cannot_authorize_submission(self):
		self._configure_purchase_total()
		self.approver.add_roles("Finance Head")
		doc = self._purchase_invoice(make_item(is_stock_item=0), 125).insert(ignore_permissions=True)
		request = self._purchase_total_request(doc)
		frappe.set_user(self.approver.name)
		decide_approval(request.name, "reject", "Not needed")
		frappe.set_user("Administrator")
		doc.reload()
		with self.assertRaises(frappe.PermissionError):
			doc.submit()
		doc.reload()
		self.assertEqual(doc.docstatus, 0)
		self.assertEqual(request.reload().status, "Rejected")
		self.assertEqual(self._purchase_total_request(doc).status, "Pending")

	def test_purchase_total_threshold_matrix(self):
		self._configure_purchase_total((5000, 10000, 20000))
		self.approver.add_roles("Finance Head")
		for amount, expected_level in (
			(4999, None),
			(5000, 1),
			(7000, 1),
			(9999, 1),
			(10000, 2),
			(15000, 2),
			(19999, 2),
			(20000, 3),
			(25000, 3),
		):
			with self.subTest(amount=amount):
				doc = self._purchase_invoice(make_item(is_stock_item=0), amount).insert(
					ignore_permissions=True
				)
				if expected_level is None:
					self.assertFalse(
						frappe.db.exists(
							"URY Approval Request",
							{"reference_name": doc.name, "control_type": "purchase_total"},
						)
					)
				else:
					self.assertEqual(self._purchase_total_request(doc).current_level, expected_level)

	def test_purchase_total_payment_limits_are_mandatory_and_increasing(self):
		self._configure_purchase_total((100, 200, 300))
		rows = self.branch.custom_ury_purchase_approval_levels
		rows[0].payment_limit = None
		with self.assertRaisesRegex(frappe.ValidationError, "positive limit"):
			validate_branch(self.branch)
		rows[0].payment_limit = 200
		rows[1].payment_limit = 100
		with self.assertRaisesRegex(frappe.ValidationError, "limits must increase"):
			validate_branch(self.branch)
		rows[1].payment_limit = 200
		with self.assertRaisesRegex(frappe.ValidationError, "limits must increase"):
			validate_branch(self.branch)

	def test_purchase_total_does_not_use_payment_threshold(self):
		self._configure_purchase_total()
		self.branch.set("custom_ury_payment_approval_levels", [])
		self.branch.append(
			"custom_ury_payment_approval_levels",
			{"level": 1, "payment_type": "Bank", "threshold": 10000, "approver_role": "Finance Head"},
		)
		self.branch.save(ignore_permissions=True)
		doc = self._purchase_invoice(make_item(is_stock_item=0), 200).insert(ignore_permissions=True)
		self.assertEqual(self._purchase_total_request(doc).current_level, 2)

	def test_default_payment_limit_fallback_for_all_types(self):
		self.branch.custom_ury_master_approval_control = 1
		self.branch.custom_ury_enable_payment_approval = 1
		self.branch.set("custom_ury_payment_approval_levels", [])
		self.branch.custom_ury_default_bank_threshold = 5000
		self.branch.custom_ury_cash_approver_role = "Finance Head"
		self.branch.custom_ury_default_payment_approver_role = "Finance Head"
		self.branch.save(ignore_permissions=True)

		cash_mode = frappe.get_doc(
			{
				"doctype": "Mode of Payment",
				"mode_of_payment": f"URY Test Cash {random_string(6)}",
				"type": "Cash",
			}
		).insert(ignore_permissions=True)
		upi_mode = frappe.get_doc(
			{
				"doctype": "Mode of Payment",
				"mode_of_payment": f"URY Test UPI {random_string(6)}",
				"type": "Phone",
			}
		).insert(ignore_permissions=True)

		for mode, payment_type in ((None, "Bank"), (cash_mode.name, "Cash"), (upi_mode.name, "UPI")):
			with self.subTest(payment_type=payment_type):
				below = self._persisted_bank_payment(4000, mode_of_payment=mode)
				self.assertFalse(
					frappe.db.exists(
						"URY Approval Request",
						{"reference_name": below.name, "control_type": "payment"},
					)
				)
				at_limit = self._persisted_bank_payment(5000, mode_of_payment=mode)
				request = self._payment_request(at_limit)
				self.assertEqual(request.current_level, 1)
				self.assertEqual(
					request.approval_plan,
					json.dumps(
						[{"level": 1, "approver_role": "Finance Head", "approver_user": None}], sort_keys=True
					),
				)

	def test_default_payment_limit_uses_specific_rules_when_configured(self):
		self.branch.custom_ury_master_approval_control = 1
		self.branch.custom_ury_enable_payment_approval = 1
		self.branch.custom_ury_default_bank_threshold = 5000
		self.branch.custom_ury_default_payment_approver_role = "Finance Head"
		self.branch.set("custom_ury_payment_approval_levels", [])
		self.branch.append(
			"custom_ury_payment_approval_levels",
			{"level": 1, "payment_type": "Bank", "threshold": 10000, "approver_role": "Restaurant Manager"},
		)
		self.branch.save(ignore_permissions=True)

		below_default = self._persisted_bank_payment(7000)
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request",
				{"reference_name": below_default.name, "control_type": "payment"},
			)
		)
		above_rule = self._persisted_bank_payment(10000)
		request = self._payment_request(above_rule)
		self.assertEqual(request.current_level, 1)
		self.assertEqual(json.loads(request.approval_plan)[0]["approver_role"], "Restaurant Manager")

	def test_employee_advance_uses_default_limit_and_advance_role(self):
		self.branch.custom_ury_master_approval_control = 1
		self.branch.custom_ury_enable_payment_approval = 1
		self.branch.set("custom_ury_payment_approval_levels", [])
		self.branch.custom_ury_default_bank_threshold = 5000
		self.branch.custom_ury_advance_approver_role = "Finance Head"
		self.branch.save(ignore_permissions=True)

		below = self._persisted_advance(4000)
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request",
				{"reference_name": below.name, "control_type": "payment"},
			)
		)
		at_limit = self._persisted_advance(5000)
		request = self._payment_request(at_limit)
		self.assertEqual(request.current_level, 1)
		self.assertEqual(json.loads(request.approval_plan)[0]["approver_role"], "Finance Head")

	def test_purchase_invoice_from_approved_receipt_skips_total_approval(self):
		self._configure_purchase_total((500, 600))
		self.approver.add_roles("Finance Head")
		po = self._submitted_purchase_order()
		pr = make_purchase_receipt_from_order(po.name)
		pr.posting_time = "01:35:00"
		pr.insert(ignore_permissions=True)
		pr_request = self._purchase_total_request(pr)
		self._approve(pr_request)
		pr.submit()

		pi = make_purchase_invoice_from_receipt(pr.name)
		pi.posting_time = "01:40:00"
		pi.insert(ignore_permissions=True)
		self.assertEqual(pi.items[0].purchase_receipt, pr.name)
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request",
				{"reference_name": pi.name, "control_type": "purchase_total"},
			)
		)
		pi.submit()
		self.assertEqual(pi.docstatus, 1)

	def test_purchase_invoice_from_approved_receipt_still_approves_excess(self):
		self._configure_purchase_total((500, 600))
		self.approver.add_roles("Finance Head")
		po = self._submitted_purchase_order()
		pr = make_purchase_receipt_from_order(po.name)
		pr.posting_time = "01:35:00"
		pr.insert(ignore_permissions=True)
		pr_request = self._purchase_total_request(pr)
		self._approve(pr_request)
		pr.submit()

		pi = make_purchase_invoice_from_receipt(pr.name)
		pi.posting_time = "01:40:00"
		extra_item = make_item(is_stock_item=0)
		pi.append(
			"items",
			{
				"item_code": extra_item.name,
				"qty": 1,
				"uom": extra_item.stock_uom,
				"rate": 700,
				"amount": 700,
				"expense_account": self.account,
				"cost_center": self.cost_center,
			},
		)
		pi.insert(ignore_permissions=True)
		request = self._purchase_total_request(pi)
		self.assertEqual(request.current_level, 2)
		details = json.loads(request.details)
		self.assertEqual(details["covered_by_purchase_receipts"], 600)
		self.assertEqual(details["amount_requiring_approval"], 700)


	def test_expense_budget_summary_within_budget(self):
		self._configure("expense")
		self.approver.add_roles("Restaurant Manager")
		self._budget(budget_amount=10000, distribution_frequency="Yearly")
		frappe.set_user(self.requester.name)
		doc = self._persisted_advance(4000)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": doc.name, "control_type": "expense"}
		)
		frappe.set_user(self.approver.name)
		summary = get_expense_budget_summary(request.name)
		self.assertEqual(summary["transaction"], doc.name)
		self.assertEqual(len(summary["budgets"]), 1)
		row = summary["budgets"][0]
		self.assertEqual(flt(row["allocated"]), 10000)
		self.assertEqual(flt(row["amount"]), 4000)
		self.assertEqual(flt(row["excess"]), 0)
		self.assertIsNone(summary["no_budget_warning"])

	def test_expense_budget_summary_exceeds_budget(self):
		self._configure("expense")
		self.approver.add_roles("Finance Head")
		self._budget(budget_amount=10000, distribution_frequency="Yearly")
		frappe.set_user(self.requester.name)
		doc = self._persisted_advance(15000)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": doc.name, "control_type": "expense"}
		)
		frappe.set_user(self.approver.name)
		summary = get_expense_budget_summary(request.name)
		self.assertEqual(len(summary["budgets"]), 1)
		row = summary["budgets"][0]
		self.assertEqual(flt(row["allocated"]), 10000)
		self.assertEqual(flt(row["amount"]), 15000)
		self.assertEqual(flt(row["excess"]), 5000)
		self.assertTrue(any(flt(r["excess"]) > 0 for r in summary["budgets"]))

	def test_expense_budget_summary_no_budget(self):
		self._configure("expense")
		self.approver.add_roles("Finance Head")
		doc = self._persisted_advance(5000)
		# Manually create a legacy expense request to test the summary API for no-budget rows
		request = request_approval(
			doc,
			"expense",
			self.branch.name,
			levels=[{"level": 1, "approver_role": "Finance Head", "approver_user": None}],
			amount=doc.advance_amount,
			details=json.dumps([{"reason": "No applicable budget was found; above-budget approval required"}]),
		)
		frappe.set_user(self.approver.name)
		summary = get_expense_budget_summary(request.name)
		self.assertEqual(len(summary["budgets"]), 0)
		self.assertEqual(len(summary["missing"]), 1)
		self.assertEqual(flt(summary["missing"][0]["amount"]), 5000)
		self.assertIsNotNone(summary["no_budget_warning"])

	def test_expense_budget_summary_unauthorized_user(self):
		self._configure("expense")
		self.branch.custom_ury_expense_up_to_budget_approval = "Finance Head"
		self.branch.save(ignore_permissions=True)
		self._budget(budget_amount=10000, distribution_frequency="Yearly")
		frappe.set_user(self.requester.name)
		doc = self._persisted_advance(4000)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_name": doc.name, "control_type": "expense"}
		)
		frappe.set_user(self.requester.name)
		with self.assertRaises(frappe.PermissionError):
			get_expense_budget_summary(request.name)


	def test_non_expense_purchase_invoice_skips_expense_approval(self):
		self._configure("expense")
		self.approver.add_roles("Finance Head")
		stock_account = frappe.db.get_value(
			"Account", {"company": self.company, "account_type": "Stock", "is_group": 0}, "name"
		)
		if not stock_account:
			self.skipTest("No stock account available for non-expense scenario")
		item = make_item(is_stock_item=0)
		doc = frappe.get_doc(
			{
				"doctype": "Purchase Invoice",
				"company": self.company,
				"supplier": self._supplier().name,
				"posting_date": nowdate(),
				"bill_date": nowdate(),
				"due_date": nowdate(),
				"currency": frappe.get_cached_value("Company", self.company, "default_currency"),
				"conversion_rate": 1,
				"custom_ury_branch": self.branch.name,
				"items": [
					{
						"item_code": item.name,
						"qty": 1,
						"uom": item.stock_uom,
						"rate": 5000,
						"expense_account": stock_account,
						"cost_center": self.cost_center,
					}
				],
			}
		).insert(ignore_permissions=True)
		budget_control.validate(doc)
		self.assertFalse(doc.flags.ury_expense_approval_required)
		self.assertFalse(
			frappe.db.exists(
				"URY Approval Request", {"reference_name": doc.name, "control_type": "expense"}
			)
		)
