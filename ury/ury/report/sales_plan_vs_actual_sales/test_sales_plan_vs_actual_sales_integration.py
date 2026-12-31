# Copyright (c) 2026, Tridz Technologies and contributors
# For license information, please see license.txt

"""Sales Plan vs Actual Sales on real POS Invoices.

Actual sales count every submitted POS Invoice of the branch and date range.
A return is a submitted POS Invoice with is_return = 1 and nets against its
sale with negative qty. The original invoice keeps its submitted docstatus
even when a return makes its status "Credit Note Issued", so it still counts.
Drafts (docstatus 0) and cancelled invoices (docstatus 2) do not count.

Self-contained: every test creates its own branch, warehouse, price list, POS
Profile and submitted POS Opening Entry (dated today) inside a savepoint that
is rolled back in tearDown. No site POS Profile or open entry is used.
"""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt, now_datetime, today

from ury.ury.doctype.ury_order.ury_order import cancel_order
from ury.ury.report.sales_plan_vs_actual_sales.sales_plan_vs_actual_sales import execute
from ury.ury.tests import batch_fixtures as fx
from ury.ury.tests.factories import make_branch, make_user

TEST_CASHIER = "fx16-cashier@example.com"
TEST_BRANCH = "_Test FX16 Branch"
TEST_WAREHOUSE = "FX16 Test Store"  # warehouse_name; company abbreviation is appended
TEST_PRICE_LIST = "_Test FX16 Price List"
TEST_POS_PROFILE = "_Test FX16 POS Profile"
TEST_CUSTOMER = "_Test FX16 Customer"
MODE_OF_PAYMENT = "Cash"


class TestSalesPlanVsActualPosInvoices(IntegrationTestCase):
	def setUp(self):
		frappe.db.savepoint("fx16_sales_report")
		# addCleanup runs even when setUp fails part-way, so a failed setup cannot leak rows into later tests.
		self.addCleanup(self._rollback)
		self.company = frappe.db.get_value("Company", {}, "name")
		self.currency = frappe.db.get_value("Company", self.company, "default_currency")
		# Accounts Manager gives read on Account, which ERPNext needs to resolve the customer's receivable.
		self.cashier = make_user(TEST_CASHIER, roles=["System Manager", "Accounts Manager"]).name
		# ERPNext checks the customer's receivable account against the user's company permission.
		frappe.get_doc(
			{"doctype": "User Permission", "user": self.cashier, "allow": "Company",
			 "for_value": self.company, "apply_to_all_doctypes": 1}
		).insert(ignore_permissions=True)
		frappe.set_user(self.cashier)
		self.branch = make_branch(branch=TEST_BRANCH)
		self.warehouse = self._make_warehouse()
		self.price_list = self._make_price_list()
		self.customer = self._make_customer()
		self.session = self._make_pos_session()

	def _rollback(self):
		frappe.db.rollback(save_point="fx16_sales_report")
		frappe.set_user("Administrator")
		frappe.clear_cache()

	# Fixtures created inside the test transaction

	def _make_warehouse(self):
		name = f"{TEST_WAREHOUSE} - {frappe.get_cached_value('Company', self.company, 'abbr')}"
		if not frappe.db.exists("Warehouse", name):
			frappe.get_doc(
				{"doctype": "Warehouse", "warehouse_name": TEST_WAREHOUSE, "company": self.company, "is_group": 0}
			).insert(ignore_permissions=True)
		return name

	def _make_price_list(self):
		if frappe.db.exists("Price List", TEST_PRICE_LIST):
			return TEST_PRICE_LIST
		return frappe.get_doc(
			{"doctype": "Price List", "price_list_name": TEST_PRICE_LIST, "selling": 1,
			 "currency": self.currency, "enabled": 1}
		).insert(ignore_permissions=True).name

	def _make_customer(self):
		if frappe.db.exists("Customer", TEST_CUSTOMER):
			return TEST_CUSTOMER
		return frappe.get_doc(
			{"doctype": "Customer", "customer_name": TEST_CUSTOMER, "customer_type": "Individual",
			 "mobile_no": "9999999999", "mobile_number": "9999999999"}
		).insert(ignore_permissions=True).name

	def _account(self, account_type, name_like):
		return (
			frappe.db.get_value(
				"Account", {"company": self.company, "account_type": account_type, "is_group": 0}, "name"
			)
			or frappe.db.get_value("Account", {"company": self.company, "name": ["like", name_like]}, "name")
		)

	def _make_pos_session(self):
		cost_center = frappe.db.get_value("Cost Center", {"company": self.company, "is_group": 0}, "name")
		profile = frappe.get_doc(
			{
				"doctype": "POS Profile",
				"name": TEST_POS_PROFILE,
				"company": self.company,
				"currency": self.currency,
				"warehouse": self.warehouse,
				"branch": self.branch.name,
				"cost_center": cost_center,
				"write_off_cost_center": cost_center,
				"income_account": self._account("Income Account", "Sales%"),
				"expense_account": self._account("Cost of Goods Sold", "%Expense%"),
				"write_off_account": self._account("Write Off", "%Write Off%"),
				"selling_price_list": self.price_list,
			}
		)
		profile.append("payments", {"mode_of_payment": MODE_OF_PAYMENT, "default": 1})
		# Dedicated cashier: the site's Administrator already has an open POS Opening Entry.
		profile.append("applicable_for_users", {"user": self.cashier})
		profile.insert(ignore_permissions=True)

		opening = frappe.new_doc("POS Opening Entry")
		opening.pos_profile = profile.name
		opening.user = self.cashier
		opening.company = self.company
		opening.branch = self.branch.name
		opening.period_start_date = now_datetime()
		opening.set("balance_details", [{"mode_of_payment": MODE_OF_PAYMENT}])
		opening.insert(ignore_permissions=True)
		opening.submit()

		return {
			"profile": profile.name,
			"warehouse": self.warehouse,
			"branch": self.branch.name,
			"mop": MODE_OF_PAYMENT,
		}

	def _receive(self, item, qty):
		"""Material Receipt of ``qty`` into the test warehouse, on the test company."""
		doc = frappe.get_doc(
			{"doctype": "Stock Entry", "company": self.company, "stock_entry_type": "Material Receipt",
			 "purpose": "Material Receipt",
			 "items": [{"item_code": item, "qty": qty, "t_warehouse": self.warehouse, "basic_rate": 5}]}
		)
		doc.insert(ignore_permissions=True)
		doc.submit()

	def _pos_invoice(self, item, qty, return_against=None, submit=True):
		"""Create a POS Invoice; submit it unless ``submit`` is False. Returns use a negative qty."""
		doc = {
			"doctype": "POS Invoice",
			"pos_profile": self.session["profile"],
			"customer": self.customer,
			"company": self.company,
			"branch": self.session["branch"],
			"is_pos": 1,
			"items": [{"item_code": item, "qty": qty, "rate": 10, "warehouse": self.session["warehouse"]}],
			"payments": [{"mode_of_payment": self.session["mop"], "amount": 10 * qty}],
		}
		if return_against:
			doc["is_return"] = 1
			doc["return_against"] = return_against
		inv = frappe.get_doc(doc)
		inv.insert(ignore_permissions=True)
		if submit:
			inv.submit()
		inv.reload()
		return inv

	def new_item(self, code, stock_qty=50):
		item = fx.make_item(code).name
		self._receive(item, stock_qty)
		return item

	def actual_for(self, item):
		"""Return the actual_qty of the report row for ``item`` on the test date."""
		filters = frappe._dict({
			"company": self.company, "branch": self.branch.name,
			"from_date": str(today()), "to_date": str(today()), "item_code": item,
		})
		_cols, rows = execute(filters)
		mine = [row for row in rows if row.get("item_code") == item]
		self.assertLessEqual(len(mine), 1, "report should give one row per item and date without blocks")
		return flt(mine[0]["actual_qty"]) if mine else 0.0

	def test_paid_sale_counts_in_actual(self):
		item = self.new_item("FX16-PAID")
		sale = self._pos_invoice(item, 8)
		self.assertEqual(sale.status, "Paid")
		self.assertEqual(self.actual_for(item), 8)

	def test_sale_with_return_nets_against_sale(self):
		item = self.new_item("FX16-RET")
		sale = self._pos_invoice(item, 8)
		self._pos_invoice(item, -2, return_against=sale.name)
		# The original invoice becomes "Credit Note Issued" but stays submitted, so it still counts: 8 - 2.
		self.assertEqual(frappe.db.get_value("POS Invoice", sale.name, "status"), "Credit Note Issued")
		self.assertEqual(self.actual_for(item), 6)

	def test_consolidated_invoice_counts_once(self):
		item = self.new_item("FX16-CONS")
		sale = self._pos_invoice(item, 8)
		# Consolidation sets the POS Invoice status to "Consolidated" and creates a Sales Invoice.
		# The report reads POS Invoice only, so the Sales Invoice side must not add a second count.
		frappe.db.set_value("POS Invoice", sale.name, "status", "Consolidated")
		self.assertEqual(self.actual_for(item), 8)

	def test_draft_invoice_is_not_counted(self):
		item = self.new_item("FX16-DRAFT")
		self._pos_invoice(item, 8, submit=False)
		self.assertEqual(self.actual_for(item), 0)

	def test_cancelled_invoice_is_not_counted(self):
		item = self.new_item("FX16-CANCEL")
		sale = self._pos_invoice(item, 8)
		frappe.set_user("Administrator")
		cancel_order(sale.name, "Wrong order")
		self.assertEqual(frappe.db.get_value("POS Invoice", sale.name, "docstatus"), 2)
		self.assertEqual(self.actual_for(item), 0)
