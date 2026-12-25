import json
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import random_string

from ury.ury.approval import budget, purchases
from ury.ury.approval.config import get_payment_levels
from ury.ury.tests.factories import make_branch, make_item, make_user


class TestApprovalScreenshotMatrix(IntegrationTestCase):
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
		self.branch = make_branch(
			branch=f"URY Screenshot {random_string(8)}",
			company=self.company,
			custom_ury_master_approval_control=1,
		)
		settings = frappe.get_doc("URY Approval Settings")
		settings.default_approval_branch = self.branch.name
		settings.enable_master_data_approval = 1
		settings.enable_stock_approval = 1
		settings.enable_cancellation_approval = 1
		settings.save(ignore_permissions=True)
		self.addCleanup(self._disable_approval_settings)

	def _disable_approval_settings(self):
		settings = frappe.get_doc("URY Approval Settings")
		settings.enable_master_data_approval = 0
		settings.enable_stock_approval = 0
		settings.enable_cancellation_approval = 0
		settings.save(ignore_permissions=True)

	def _purchase_levels(self):
		return [
			{"level": 1, "approver_role": "Branch Limit", "approver_user": None},
			{"level": 2, "approver_role": "Restaurant Manager", "approver_user": None},
			{"level": 3, "approver_role": "Area Manager", "approver_user": None},
		]

	def _purchase_item(self):
		return frappe._dict(
			name="SCREENSHOT-ITEM",
			item_name="Screenshot Item",
			custom_ury_enable_price_control=1,
			custom_ury_price_warning_limits=[],
			custom_ury_price_approval_limits=[
				frappe._dict(
					level=level,
					approval_price_limit=limit,
					approval_percentage_limit=0,
					approver_role=f"Screenshot Level {level}",
				)
				for level, limit in ((1, 100), (2, 500), (3, 1000))
			],
		)

	def _purchase_snapshot(self):
		return {
			"reference_rate": 1000,
			"reference_source": "Price List",
			"price_list": "Screenshot Buying",
			"price_list_rate": 1000,
			"price_list_reference_rate": 1000,
			"last_purchase_rate": 0,
		}

	def _payment_config(self, payment_type="Bank"):
		return frappe._dict(
			name=self.branch.name,
			custom_ury_default_bank_threshold=100000,
			custom_ury_payment_approval_levels=[
				frappe._dict(
					level=1,
					payment_type=payment_type,
					mode_of_payment=None,
					threshold=1000 if payment_type == "Bank" else 1,
					approver_role="Restaurant Manager" if payment_type == "Bank" else "Finance Head",
				),
				frappe._dict(
					level=2,
					payment_type=payment_type,
					mode_of_payment=None,
					threshold=100000 if payment_type == "Bank" else 2,
					approver_role="Finance Head",
				),
			],
		)

	def _payment_doc(self, amount, payment_type="Bank"):
		return frappe._dict(
			doctype="Payment Entry",
			name=f"ACC-PAY-SCREENSHOT-{amount}",
			company=self.company,
			payment_type="Pay",
			base_paid_amount=amount,
			paid_amount=amount,
			custom_ury_payment_category=payment_type if payment_type != "Bank" else None,
			mode_of_payment=None,
			references=[],
		)

	def _payment_roles(self, amount, payment_type="Bank"):
		with (
			patch("ury.ury.approval.config._invoice_exposures", return_value=[]),
			patch("ury.ury.approval.config._set_payment_exposure_snapshot"),
		):
			levels = get_payment_levels(
				self._payment_config(payment_type), self._payment_doc(amount, payment_type)
			)
		return [level["approver_role"] for level in levels]

	def _expense_roles(self, amount, available):
		self.branch.custom_ury_expense_up_to_budget_approval = "Restaurant Manager"
		self.branch.custom_ury_expense_above_budget_approval = "Area Manager"
		self.branch.save(ignore_permissions=True)
		doc = frappe._dict(
			doctype="Employee Advance",
			name="HR-EAD-SCREENSHOT",
			company=self.company,
			flags=frappe._dict(),
		)
		row = frappe._dict(expense_account="Expense Account", cost_center="Cost Center", amount=amount)
		with (
			patch("ury.ury.approval.budget.approval_branch", return_value=self.branch.name),
			patch("ury.ury.approval.budget.control_enabled", return_value=True),
			patch("ury.ury.approval.budget.expense_rows", return_value=[row]),
			patch(
				"ury.ury.approval.budget._find_budget",
				return_value=(frappe._dict(name="BUDGET"), frappe._dict(name="DISTRIBUTION"), ("cost_center", "Cost Center")),
			),
			patch("ury.ury.approval.budget._release_stale_reservations"),
			patch("ury.ury.approval.budget._lock_budget"),
			patch("ury.ury.approval.budget.available_budget", return_value=available),
			patch("ury.ury.approval.budget._upsert_reservation"),
			patch("ury.ury.approval.budget.request_approval") as request,
			patch("frappe.db.get_value", return_value="Expense"),
		):
			budget.validate(doc)
		return [level["approver_role"] for level in request.call_args.kwargs["levels"]]

	def _request_roles(self, doc):
		rows = frappe.get_all(
			"URY Approval Request",
			filters={"reference_doctype": doc.doctype, "reference_name": doc.name},
			order_by="creation desc",
			limit=1,
		)
		self.assertTrue(rows, f"No approval request was created for {doc.doctype} {doc.name}")
		request = frappe.get_doc("URY Approval Request", rows[0].name)
		return [level["approver_role"] for level in json.loads(request.approval_plan)]

	def _approve_latest_request(self, doc, control_type, action="submit"):
		from ury.ury.approval.service import decide_approval

		request = frappe.get_doc(
			"URY Approval Request",
			{
				"reference_doctype": doc.doctype,
				"reference_name": doc.name,
				"control_type": control_type,
				"action": action,
			},
		)
		approver = make_user(f"ury-finance-{random_string(6)}@example.com", ["Finance Head"])
		frappe.set_user(approver.name)
		decide_approval(request.name, "approve")
		frappe.set_user("Administrator")
		return request

	def _make_active_item(self, **overrides):
		frappe.flags.ury_master_data_apply = True
		try:
			return make_item(**overrides)
		finally:
			frappe.flags.ury_master_data_apply = False

	def _stock_entry(self):
		item = self._make_active_item(is_stock_item=1)
		warehouse = frappe.db.get_value("Warehouse", {"company": self.company, "is_group": 0}, "name")
		return frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Receipt",
				"company": self.company,
				"branch": self.branch.name,
				"items": [
					{
						"item_code": item.name,
						"qty": 1,
						"uom": item.stock_uom,
						"stock_uom": item.stock_uom,
						"conversion_factor": 1,
						"basic_rate": 10,
						"t_warehouse": warehouse,
					}
				],
			}
		).insert(ignore_permissions=True)

	def test_purchase_within_branch_limit_needs_no_approval(self):
		result = purchases._evaluate_row(
			frappe._dict(item_code="SCREENSHOT-ITEM", rate=1050),
			self._purchase_item(),
			self._purchase_levels(),
			self._purchase_snapshot(),
		)
		self.assertIsNone(result.get("approval_level"))

	def test_purchase_above_branch_limit_routes_to_rm(self):
		result = purchases._evaluate_row(
			frappe._dict(item_code="SCREENSHOT-ITEM", rate=1200),
			self._purchase_item(),
			self._purchase_levels(),
			self._purchase_snapshot(),
		)
		self.assertEqual(result["approval_level"], 2)

	def test_item_limits_use_branch_and_company_overrides(self):
		item = self._purchase_item()
		item.custom_ury_price_approval_limits.extend(
			[
				frappe._dict(
					level=1,
					entity=self.company,
					approval_price_limit=200,
					approval_percentage_limit=200,
					approver_role="Company Override Approver",
				),
				frappe._dict(
					level=1,
					branch=self.branch.name,
					approval_price_limit=300,
					approval_percentage_limit=300,
					approver_role="Branch Override Approver",
				),
			]
		)
		levels = self._purchase_levels()
		branch_limits = purchases._approval_limits_for_context(item, levels, self.branch.name, self.company)
		company_limits = purchases._approval_limits_for_context(item, levels, "Other Branch", self.company)
		global_limits = purchases._approval_limits_for_context(item, levels, "Other Branch", "Other Company")
		self.assertEqual(branch_limits[1].approval_price_limit, 300)
		self.assertEqual(company_limits[1].approval_price_limit, 200)
		self.assertEqual(global_limits[1].approval_price_limit, 100)

	def test_purchase_above_crucial_limit_routes_to_area_manager(self):
		item = self._purchase_item()
		row = frappe._dict(
			name="ROW-1", item_code=item.name, item_name=item.item_name, rate=1600, qty=1, uom="Nos"
		)
		doc = frappe._dict(
			doctype="Purchase Receipt",
			name="MAT-PRE-SCREENSHOT",
			company=self.company,
			currency="INR",
			base_grand_total=1600,
			items=[row],
			flags=frappe._dict(ury_purchase_price_snapshot={row.name: self._purchase_snapshot()}),
		)
		with (
			patch("ury.ury.approval.purchases.approval_branch", return_value=self.branch.name),
			patch("ury.ury.approval.purchases.control_enabled", return_value=True),
			patch("ury.ury.approval.purchases.get_approval_levels", return_value=self._purchase_levels()),
			patch("frappe.get_cached_doc", return_value=item),
			patch("ury.ury.approval.purchases.request_approval") as request,
			patch("ury.ury.approval.notifications.send_approval_event"),
		):
			purchases.validate(doc)
		self.assertEqual(
			[level["approver_role"] for level in request.call_args.kwargs["levels"]],
			["Screenshot Level 3"],
		)

	def test_price_increase_is_rounded_for_text_and_limits(self):
		item = frappe._dict(
			custom_ury_price_warning_limits=[],
			custom_ury_price_approval_limits=[
				frappe._dict(level=1, approval_price_limit=10, approver_role="Restaurant Manager")
			]
		)
		levels = [{"level": 1, "approver_role": "Restaurant Manager"}]

		def evaluate(rate, reference_rate):
			return purchases._evaluate_row(
				frappe._dict(name="ROW-1", item_code="SCREENSHOT-ITEM", rate=rate),
				item,
				levels,
				{"reference_rate": reference_rate, "reference_source": "Last Purchase Rate"},
			)

		self.assertLess(20.08 - 10.08, 10)
		at_limit = evaluate(20.08, 10.08)
		self.assertEqual(at_limit["difference"], 10)
		self.assertEqual(at_limit["approval_level"], 1)
		self.assertIn("rate 20.08 exceeds the Last Purchase Rate 10.08 by 10.00 (", at_limit["warning"])
		self.assertEqual(evaluate(91.99, 82), {})
		self.assertIn("by 10.01 (", evaluate(92.01, 82)["warning"])

	def test_missing_purchase_reference_requires_exception_approval(self):
		result = purchases._evaluate_row(
			frappe._dict(item_code="SCREENSHOT-ITEM", rate=1200),
			self._purchase_item(),
			self._purchase_levels(),
			{"reference_rate": 0, "price_list": "Screenshot Buying"},
		)
		self.assertTrue(result["missing_reference"])
		self.assertEqual(result["approval_level"], 3)

	def test_payment_at_rm_limit_routes_to_rm(self):
		self.assertEqual(self._payment_roles(1000), ["Restaurant Manager"])

	def test_payment_above_rm_limit_routes_to_rm(self):
		self.assertEqual(self._payment_roles(1001), ["Restaurant Manager"])

	def test_statutory_payment_routes_to_finance_head(self):
		self.assertEqual(self._payment_roles(100, "Electricity"), ["Finance Head"])

	def test_expense_at_budget_boundary_routes_to_rm(self):
		self.assertEqual(self._expense_roles(100, 100), ["Restaurant Manager"])

	def test_expense_above_budget_routes_to_area_manager(self):
		self.assertEqual(self._expense_roles(101, 100), ["Area Manager"])

	def test_missing_budget_skips_expense_approval(self):
		"""When no applicable budget exists, expense approval is skipped rather than
		routed to an exception approver."""
		self.branch.custom_ury_expense_up_to_budget_approval = "Restaurant Manager"
		self.branch.custom_ury_expense_above_budget_approval = "Area Manager"
		self.branch.save(ignore_permissions=True)
		doc = frappe._dict(
			doctype="Employee Advance",
			name="HR-EAD-NO-BUDGET",
			advance_amount=100,
			flags=frappe._dict(),
		)
		with (
			patch("ury.ury.approval.budget.approval_branch", return_value=self.branch.name),
			patch("ury.ury.approval.budget.control_enabled", return_value=True),
			patch("ury.ury.approval.budget.expense_rows", return_value=[]),
			patch("ury.ury.approval.budget.release_reservations") as release,
			patch("ury.ury.approval.budget.invalidate_requests") as invalidate,
			patch("ury.ury.approval.budget.request_approval") as request,
		):
			budget.validate(doc)
		request.assert_not_called()
		invalidate.assert_called_once()
		release.assert_called_once()
		self.assertFalse(doc.flags.ury_expense_approval_required)

	def test_item_creation_requires_finance_head_approval(self):
		item = make_item(is_stock_item=0)
		self.assertEqual(self._request_roles(item), ["Finance Head"])

	def test_item_update_requires_finance_head_approval(self):
		item = make_item(is_stock_item=0)
		item.item_name = f"Updated {item.item_name}"
		item.save(ignore_permissions=True)
		self.assertEqual(self._request_roles(item), ["Finance Head"])

	def test_supplier_creation_requires_finance_head_approval(self):
		supplier_group = frappe.db.get_value("Supplier Group", {"is_group": 0}, "name")
		supplier = frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_name": f"URY Screenshot {random_string(8)}",
				"supplier_group": supplier_group,
			}
		).insert(ignore_permissions=True)
		self.assertEqual(self._request_roles(supplier), ["Finance Head"])

	def test_master_data_approval_activates_item(self):
		from ury.ury.approval.service import decide_approval

		item = make_item(is_stock_item=0)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_doctype": "Item", "reference_name": item.name}
		)
		approver = make_user(f"ury-finance-{random_string(6)}@example.com", ["Finance Head"])
		frappe.set_user(approver.name)
		decide_approval(request.name, "approve")
		self.assertEqual(item.reload().disabled, 0)
		change = frappe.get_doc("URY Master Data Change", {"approval_request": request.name})
		self.assertEqual(change.status, "Applied")

	def test_master_data_rejection_keeps_item_disabled(self):
		from ury.ury.approval.service import decide_approval

		item = make_item(is_stock_item=0)
		request = frappe.get_doc(
			"URY Approval Request", {"reference_doctype": "Item", "reference_name": item.name}
		)
		approver = make_user(f"ury-finance-{random_string(6)}@example.com", ["Finance Head"])
		frappe.set_user(approver.name)
		decide_approval(request.name, "reject", "Incomplete master data")
		self.assertEqual(item.reload().disabled, 1)
		change = frappe.get_doc("URY Master Data Change", {"approval_request": request.name})
		self.assertEqual(change.status, "Rejected")

	def test_bom_submission_requires_finance_head_approval(self):
		finished = self._make_active_item(is_stock_item=1)
		component = self._make_active_item(is_stock_item=1)
		bom = frappe.get_doc(
			{
				"doctype": "BOM",
				"item": finished.name,
				"company": self.company,
				"quantity": 1,
				"items": [
					{
						"item_code": component.name,
						"qty": 1,
						"uom": component.stock_uom,
						"stock_uom": component.stock_uom,
						"rate": 10,
					}
				],
			}
		).insert(ignore_permissions=True)
		with self.assertRaises(frappe.PermissionError):
			bom.submit()

	def test_stock_submission_requires_finance_head_approval(self):
		doc = self._stock_entry()
		with self.assertRaises(frappe.PermissionError):
			doc.submit()

	def test_stock_approval_allows_native_submission(self):
		doc = self._stock_entry()
		self._approve_latest_request(doc, "stock")
		doc.submit()
		self.assertEqual(doc.docstatus, 1)

	def test_stock_cancellation_requires_finance_head_approval(self):
		doc = self._stock_entry()
		self._approve_latest_request(doc, "stock")
		doc.submit()
		with self.assertRaises(frappe.PermissionError):
			doc.cancel()

	def test_cancellation_approval_allows_native_cancellation(self):
		from ury.ury.approval.cancellations import request_cancellation

		doc = self._stock_entry()
		self._approve_latest_request(doc, "stock")
		doc.submit()
		request = request_cancellation(doc.doctype, doc.name)
		self.assertEqual(request.action, "cancel")
		self._approve_latest_request(doc, "cancellation", action="cancel")
		doc.cancel()
		self.assertEqual(doc.docstatus, 2)
