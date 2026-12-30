# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Department wastage and stock corrections with real users, stock and Stock Entries.

Uses ``unittest.TestCase`` because ``bench run-tests`` cannot preload ERPNext test
records on the dev site (Fiscal Year overlap). Everything is rolled back.
"""

import unittest
from unittest.mock import patch

import frappe
from erpnext.stock.utils import get_stock_balance
from frappe.utils import add_days, today

from ury.patches.v3_63 import grant_department_stock_entry_permissions
from ury.ury.api import ury_department_stock_entry as api
from ury.ury.api.ury_wastage import approve_wastage, list_wastage, reject_wastage, submit_wastage
from ury.ury.doctype.stock_correction import stock_correction as correction_module
from ury.ury.tests.factories import make_user
from ury.ury.utils.department_scope import (
	department_query,
	get_managed_departments,
	is_department_restricted,
)

HEAD = "URY Department Head"
WASTAGE = "URY Wastage"
CORRECTION = "Stock Correction"


def _user(*roles, **overrides):
	email = f"dept-{frappe.generate_hash(length=8)}@example.com"
	return make_user(email=email, roles=list(roles), first_name="Dept", **overrides).name


class TestDepartmentStockEntry(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		frappe.set_user("Administrator")
		grant_department_stock_entry_permissions.execute()
		cls.company = frappe.get_all(
			"Company", filters={"stock_adjustment_account": ["is", "set"]}, pluck="name", limit=1
		)[0]
		cls.cost_center = frappe.get_all(
			"Cost Center", filters={"is_group": 0, "company": cls.company}, pluck="name", limit=1
		)[0]
		cls.branch = frappe.get_all("Branch", filters={"company": cls.company}, pluck="name", limit=1)[0]
		cls.head = _user(HEAD)
		cls.other_head = _user(HEAD)
		cls.manager = _user("URY Manager")
		cls.kitchen_warehouse = cls._warehouse("ZZ Kitchen Stock")
		cls.bar_warehouse = cls._warehouse("ZZ Bar Stock")
		cls.kitchen = cls._department("ZZ Kitchen", cls.kitchen_warehouse, cls.head)
		cls.bar = cls._department("ZZ Bar", cls.bar_warehouse, cls.other_head)
		cls.rice = cls._item("ZZ-RICE")
		cls.oil = cls._item("ZZ-OIL")
		cls.gin = cls._item("ZZ-GIN")
		cls._receive(cls.rice, cls.kitchen_warehouse, 10)
		cls._receive(cls.oil, cls.kitchen_warehouse, 4)
		cls._receive(cls.gin, cls.bar_warehouse, 6)

	@classmethod
	def tearDownClass(cls):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.savepoint("department_stock_test")

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="department_stock_test")

	@classmethod
	def _warehouse(cls, name):
		return (
			frappe.get_doc({"doctype": "Warehouse", "warehouse_name": name, "company": cls.company})
			.insert(ignore_permissions=True)
			.name
		)

	@classmethod
	def _department(cls, name, warehouse, manager, **overrides):
		return (
			frappe.get_doc(
				{
					"doctype": "URY Production Department",
					"department_name": name,
					"enabled": 1,
					"company": cls.company,
					"branch": cls.branch,
					"department_warehouse": warehouse,
					"department_manager": manager,
					"cost_center": cls.cost_center,
					**overrides,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	@classmethod
	def _item(cls, code):
		return (
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": code,
					"item_name": code,
					"item_group": frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0],
					"stock_uom": "Kg",
					"is_stock_item": 1,
				}
			)
			.insert(ignore_permissions=True, ignore_mandatory=True)
			.name
		)

	@classmethod
	def _receive(cls, item, warehouse, qty, rate=20):
		entry = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Receipt",
				"company": cls.company,
				"branch": cls.branch,
				"items": [{"item_code": item, "t_warehouse": warehouse, "qty": qty, "basic_rate": rate}],
			}
		)
		entry.insert(ignore_permissions=True)
		entry.submit()

	def _balance(self, item, warehouse=None):
		return get_stock_balance(item, warehouse or self.kitchen_warehouse)

	def _wastage(self, qty=1, submit=0, **kwargs):
		result = api.save_wastage(self.kitchen, [{"item_code": self.rice, "qty": qty}], "Spoilage", **kwargs)
		return self._submit(result["name"]) if submit else result

	def _submit(self, name):
		approve_wastage(name)
		return submit_wastage(name).as_dict()

	def _correction(self, qty, submit=0, item=None, **kwargs):
		return api.save_stock_correction(
			self.kitchen, [{"item_code": item or self.rice, "qty": qty}], submit=submit, **kwargs
		)

	# --- who may use which department

	def test_head_manages_only_their_departments(self):
		self.assertEqual(get_managed_departments(self.head), [self.kitchen])
		self.assertIsNone(get_managed_departments(self.manager))

	def test_role_and_assignment_are_both_required(self):
		role_only = _user(HEAD)
		assigned_only = _user("URY Cashier")
		frappe.db.set_value("URY Production Department", self.bar, "department_manager", assigned_only)
		self.assertEqual(get_managed_departments(role_only), [])
		self.assertEqual(get_managed_departments(assigned_only), [])
		frappe.set_user(role_only)
		self.assertEqual(api.get_departments()["departments"], [])
		frappe.set_user(assigned_only)
		self.assertRaises(frappe.PermissionError, api.get_departments)

	def test_disabled_user_or_department_gets_nothing(self):
		frappe.db.set_value("User", self.head, "enabled", 0)
		frappe.clear_document_cache("User", self.head)
		self.assertEqual(get_managed_departments(self.head), [])
		frappe.db.set_value("URY Production Department", self.bar, "enabled", 0)
		self.assertEqual(get_managed_departments(self.other_head), [])
		frappe.db.set_value("User", self.head, "enabled", 1)
		frappe.clear_document_cache("User", self.head)

	def test_department_list_per_user(self):
		frappe.set_user(self.head)
		result = api.get_departments()
		self.assertTrue(result["restricted"])
		self.assertEqual([row.name for row in result["departments"]], [self.kitchen])
		frappe.set_user(self.manager)
		result = api.get_departments(self.branch)
		self.assertFalse(result["restricted"])
		self.assertTrue({self.kitchen, self.bar} <= {row.name for row in result["departments"]})

	def test_items_come_from_the_department_warehouse(self):
		frappe.set_user(self.head)
		self._correction(0, submit=1)
		items = {row.item_code: row.current_qty for row in api.get_department_items(self.kitchen)}
		self.assertEqual(items, {self.rice: 0, self.oil: 4})
		self.assertRaises(frappe.PermissionError, api.get_department_items, self.bar)

	def test_estimate_of_a_made_item_matches_the_saved_wastage(self):
		bom = frappe.get_doc(
			{
				"doctype": "BOM",
				"item": self.rice,
				"company": self.company,
				"quantity": 1,
				"items": [{"item_code": self.oil, "qty": 3, "rate": 7}],
			}
		).insert(ignore_permissions=True)
		bom.submit()
		bom.db_set("total_cost", 21)
		frappe.set_user(self.head)
		items = {row.item_code: row for row in api.get_department_items(self.kitchen)}
		saved = frappe.get_doc(WASTAGE, self._wastage(2)["name"])
		self.assertEqual(items[self.rice].wastage_rate, 21)
		self.assertEqual(saved.items[0].rate, items[self.rice].wastage_rate)
		self.assertNotIn("wastage_rate", items[self.oil])

	def test_items_as_of_a_past_date(self):
		frappe.set_user(self.head)
		items = {
			row.item_code: row.current_qty for row in api.get_department_items(self.kitchen, add_days(today(), -1))
		}
		self.assertEqual(items, {self.rice: 0, self.oil: 0})

	def test_department_list_reports_allowed_actions(self):
		frappe.set_user(self.head)
		allowed = {"create": True, "submit": True, "cancel": True}
		self.assertEqual(api.get_departments()["permissions"], {WASTAGE: allowed, CORRECTION: allowed})

	# --- wastage

	def test_head_cannot_submit_wastage(self):
		frappe.set_user(self.head)
		self.assertRaises(frappe.PermissionError, self._wastage, qty=0.5, submit=1)

	def test_approver_submits_and_cancels_wastage(self):
		frappe.set_user(self.manager)
		result = self._wastage(qty=0.5, submit=1)
		self.assertEqual((result["docstatus"], result["status"]), (1, "Submitted"))
		self.assertEqual(self._balance(self.rice), 9.5)
		self.assertEqual(api.cancel_entry(WASTAGE, result["name"])["docstatus"], 2)
		self.assertEqual(self._balance(self.rice), 10)

	def test_wastage_uses_the_department_cost_center(self):
		other_company = frappe.get_all("Company", filters={"name": ["!=", self.company]}, pluck="name", limit=1)
		if other_company:
			parent = frappe.get_all("Cost Center", {"company": other_company[0], "is_group": 1}, pluck="name", limit=1)
			frappe.get_doc(
				{
					"doctype": "Cost Center",
					"cost_center_name": "ZZ Other Company",
					"company": other_company[0],
					"parent_cost_center": parent[0],
					"branch": self.branch,
				}
			).insert(ignore_permissions=True)
		frappe.set_user(self.manager)
		wastage = frappe.get_doc(WASTAGE, self._wastage(submit=1)["name"])
		entry = frappe.get_doc("Stock Entry", wastage.stock_entry)
		self.assertEqual(entry.items[0].cost_center, self.cost_center)

	def test_draft_wastage_can_be_updated_but_submitted_cannot(self):
		frappe.set_user(self.manager)
		draft = self._wastage(qty=1)
		self.assertEqual(self._balance(self.rice), 10)
		self._wastage(qty=3, name=draft["name"], submit=1)
		self.assertEqual(self._balance(self.rice), 7)
		self.assertRaises(frappe.ValidationError, self._wastage, qty=5, name=draft["name"])

	def test_insufficient_stock_is_refused(self):
		frappe.set_user(self.manager)
		self.assertRaises(frappe.ValidationError, self._wastage, qty=999, submit=1)

	def test_invalid_input_is_refused(self):
		frappe.set_user(self.head)
		bad_items = (
			[],
			[{"item_code": self.gin, "qty": 1}],
			[{"item_code": self.rice, "qty": 0}],
			[{"item_code": self.rice, "qty": -1}],
			[{"item_code": self.rice, "qty": None}],
			[{"item_code": self.rice, "qty": float("nan")}],
			[{"item_code": ["!=", ""], "qty": 1}],
			[{"item_code": self.rice, "qty": 1}, {"item_code": self.rice, "qty": 1}],
		)
		for items in bad_items:
			with self.subTest(items=items), self.assertRaises(frappe.ValidationError):
				api.save_wastage(self.kitchen, items, "Spoilage")
		with self.assertRaises(frappe.ValidationError):
			api.save_wastage(self.kitchen, [{"item_code": self.rice, "qty": 1}], "Nonsense")

	# --- stock correction

	def test_correction_up_down_and_to_zero(self):
		frappe.set_user(self.head)
		for counted in (12.5, 3.25, 0):
			with self.subTest(counted=counted):
				result = self._correction(counted, submit=1)
				self.assertEqual((result["docstatus"], result["status"]), (1, "Submitted"))
				self.assertEqual(self._balance(self.rice), counted)
				api.cancel_entry(CORRECTION, result["name"])
				self.assertEqual(self._balance(self.rice), 10)

	def test_correction_values_fractions(self):
		frappe.set_user(self.head)
		name = self._correction(10.5, submit=1)["name"]
		doc = frappe.get_doc(CORRECTION, name)
		self.assertEqual((doc.items[0].current_qty, doc.items[0].amount_difference), (10, 10))
		entry = frappe.get_doc("Stock Entry", doc.correction_stock_entries[0].stock_entry)
		self.assertEqual((entry.items[0].qty, entry.items[0].basic_amount), (0.5, 10))

	def test_matching_count_creates_no_stock_entry(self):
		frappe.set_user(self.head)
		doc = frappe.get_doc(CORRECTION, self._correction(10, submit=1)["name"])
		self.assertEqual((doc.status, doc.correction_stock_entries), ("Submitted", []))

	def test_blank_count_is_refused(self):
		frappe.set_user(self.head)
		self.assertRaises(frappe.ValidationError, self._correction, None)

	def test_future_posting_is_refused(self):
		frappe.set_user(self.head)
		self.assertRaises(frappe.ValidationError, self._correction, 5, posting_date=add_days(today(), 1))

	def test_failed_posting_raises_once_and_leaves_no_stock_entry(self):
		frappe.set_user(self.head)
		before = frappe.db.count("Stock Entry")
		with patch.object(
			correction_module.StockCorrection, "make_stock_entry", side_effect=frappe.ValidationError("no")
		) as post:
			self.assertRaises(frappe.ValidationError, self._correction, 5, submit=1)
		self.assertEqual(post.call_count, 1)
		self.assertEqual(frappe.db.count("Stock Entry"), before)

	def test_failed_cancel_is_raised(self):
		frappe.set_user(self.head)
		name = self._correction(5, submit=1)["name"]
		with patch(
			"erpnext.stock.doctype.stock_entry.stock_entry.StockEntry.on_cancel",
			side_effect=frappe.ValidationError("locked"),
		):
			self.assertRaises(frappe.ValidationError, api.cancel_entry, CORRECTION, name)

	def test_large_correction_is_queued_then_posted(self):
		frappe.set_user(self.head)
		with patch.object(correction_module, "BACKGROUND_ROW_COUNT", 1), patch.object(
			correction_module, "enqueue_stock_entries"
		) as enqueue:
			name = self._correction(5, submit=1)["name"]
			enqueue.assert_called_once_with(name)
			self.assertEqual(frappe.db.get_value(CORRECTION, name, "status"), "Queued")
			with patch.object(correction_module, "is_job_enqueued", return_value=True):
				self.assertRaises(frappe.ValidationError, api.cancel_entry, CORRECTION, name)
			correction_module.create_stock_entries_job(name)
		self.assertEqual(frappe.db.get_value(CORRECTION, name, "status"), "Submitted")
		self.assertEqual(self._balance(self.rice), 5)

	def test_queued_correction_whose_job_was_lost_can_be_cancelled(self):
		frappe.set_user(self.head)
		with patch.object(correction_module, "BACKGROUND_ROW_COUNT", 1), patch.object(
			correction_module, "enqueue_stock_entries"
		):
			name = self._correction(5, submit=1)["name"]
		self.assertEqual(api.cancel_entry(CORRECTION, name)["status"], "Cancelled")
		self.assertEqual(self._balance(self.rice), 10)

	def test_queued_job_retries_only_lock_conflicts(self):
		doc = frappe._dict(docstatus=1, status="Queued", log_error=lambda *a: None)
		for error, attempt, retried in (
			(frappe.QueryDeadlockError(), 1, True),
			(frappe.QueryDeadlockError(), correction_module.MAX_POSTING_ATTEMPTS, False),
			(frappe.ValidationError("no stock"), 1, False),
		):
			def fail(error=error):
				raise error

			doc.create_stock_entries = fail
			with self.subTest(error=error, attempt=attempt), patch.object(
				correction_module.frappe, "get_doc", return_value=doc
			), patch.object(correction_module.frappe.db, "rollback"), patch.object(
				correction_module.frappe.db, "set_value"
			) as set_value, patch.object(correction_module, "enqueue_stock_entries") as enqueue:
				correction_module.create_stock_entries_job("SC-1", attempt)
				self.assertEqual(enqueue.called, retried)
				self.assertEqual(set_value.called, not retried)

	# --- another department stays out of reach

	def test_other_department_is_refused_everywhere(self):
		frappe.set_user(self.manager)
		wastage = api.save_wastage(self.bar, [{"item_code": self.gin, "qty": 1}], "Expired")["name"]
		correction = api.save_stock_correction(self.bar, [{"item_code": self.gin, "qty": 5}])["name"]

		frappe.set_user(self.head)
		with self.assertRaises(frappe.PermissionError):
			api.save_wastage(self.bar, [{"item_code": self.gin, "qty": 1}], "Expired")
		self.assertRaises(frappe.PermissionError, list_wastage, self.branch, self.bar)
		self.assertRaises(frappe.PermissionError, api.list_stock_corrections, self.branch, self.bar)
		self.assertNotIn(wastage, [row.name for row in list_wastage(self.branch)])
		self.assertNotIn(correction, [row.name for row in api.list_stock_corrections(self.branch)])
		for doctype, name in ((WASTAGE, wastage), (CORRECTION, correction)):
			with self.subTest(doctype=doctype):
				self.assertNotIn(name, frappe.get_list(doctype, pluck="name", limit=0))
				self.assertFalse(frappe.has_permission(doctype, "read", name))
				self.assertRaises(frappe.PermissionError, api.cancel_entry, doctype, name)
				# Taking over the draft by editing its department must fail too.
				doc = frappe.get_doc(doctype, name)
				doc.department = self.kitchen
				self.assertRaises(frappe.PermissionError, doc.save)

	def test_other_warehouse_is_refused_in_desk(self):
		frappe.set_user(self.head)
		doc = frappe.get_doc(CORRECTION, self._correction(5)["name"])
		doc.items[0].warehouse = self.bar_warehouse
		self.assertRaises(frappe.ValidationError, doc.save)

	def test_desk_department_list_is_limited_to_own_departments(self):
		def options(txt=""):
			return [row[0] for row in department_query("URY Production Department", txt, "name", 0, 500)]

		frappe.set_user(self.head)
		self.assertEqual(options(), [self.kitchen])
		self.assertEqual(options("ZZ Bar"), [])
		frappe.set_user(self.manager)
		self.assertEqual(options("ZZ "), [self.bar, self.kitchen])
		# Roles a site adds itself keep the list their own permissions allow.
		with patch("ury.ury.utils.department_scope.frappe.get_roles", return_value=["Site Role"]):
			self.assertEqual(options("ZZ "), [self.bar, self.kitchen])

	def test_desk_correction_takes_the_department_cost_center(self):
		frappe.set_user(self.head)
		doc = frappe.get_doc(
			{
				"doctype": CORRECTION,
				"company": self.company,
				"department": self.kitchen,
				"set_warehouse": self.kitchen_warehouse,
				"items": [{"item_code": self.rice, "warehouse": self.kitchen_warehouse, "qty": 9}],
			}
		).insert()
		self.assertEqual(doc.cost_center, self.cost_center)

	def test_manager_records_for_any_department(self):
		frappe.set_user(self.manager)
		for department, item in ((self.kitchen, self.rice), (self.bar, self.gin)):
			with self.subTest(department=department):
				draft = api.save_wastage(department, [{"item_code": item, "qty": 1}], "Expired")
				result = self._submit(draft["name"])
				self.assertEqual(result["docstatus"], 1)
				api.cancel_entry(WASTAGE, result["name"])

	def test_lists_filter_by_department(self):
		frappe.set_user(self.manager)
		kitchen = self._wastage()["name"]
		bar = api.save_wastage(self.bar, [{"item_code": self.gin, "qty": 1}], "Expired")["name"]
		everything = {row.name for row in list_wastage(self.branch, from_date=today(), to_date=today())}
		self.assertTrue({kitchen, bar} <= everything)
		self.assertEqual({row.name for row in list_wastage(self.branch, self.kitchen)}, {kitchen})

	def test_head_cannot_approve_as_someone_else(self):
		frappe.set_user(self.head)
		draft = self._wastage()["name"]
		self.assertRaises(frappe.PermissionError, approve_wastage, draft)
		self.assertRaises(frappe.PermissionError, approve_wastage, draft, "Administrator")

	def _desk_rate(self, warehouse):
		return correction_module.get_rate_for(self.rice, warehouse, today(), "23:59:59", self.company, 1)

	def _limit_to_bar_warehouse(self, user):
		frappe.set_user("Administrator")
		frappe.get_doc(
			{
				"doctype": "User Permission",
				"user": user,
				"allow": "Warehouse",
				"for_value": self.bar_warehouse,
				"apply_to_all_doctypes": 1,
			}
		).insert(ignore_permissions=True)
		self.addCleanup(frappe.clear_cache, user=user)

	def test_warehouse_limited_manager_records_in_every_warehouse(self):
		self._limit_to_bar_warehouse(self.manager)
		frappe.set_user(self.manager)
		self.assertIn(self.rice, [row.item_code for row in api.get_department_items(self.kitchen)])
		self.assertIn([self.kitchen], [list(row) for row in department_query("URY Production Department", self.kitchen, "name", 0, 20)])
		self.assertEqual(self._desk_rate(self.kitchen_warehouse), 20)
		for doctype, name in (
			(CORRECTION, self._correction(7, submit=1)["name"]),
			(WASTAGE, self._wastage(submit=1)["name"]),
		):
			with self.subTest(doctype):
				self.assertIn(name, frappe.get_list(doctype, pluck="name", limit=0))
				self.assertEqual(api.cancel_entry(doctype, name)["docstatus"], 2)
		frappe.set_user("Administrator")
		self.assertEqual(self._balance(self.rice), 10)

	def test_warehouse_limit_still_holds_for_other_roles(self):
		correction = self._correction(7)["name"]
		wastage = self._wastage()["name"]
		stock_manager = make_user("zz-dept-limited@example.com", ["Stock Manager"]).name
		for limited in (False, True):
			if limited:
				self._limit_to_bar_warehouse(stock_manager)
			frappe.set_user(stock_manager)
			for doctype, name in ((CORRECTION, correction), (WASTAGE, wastage)):
				with self.subTest(doctype, limited=limited):
					self.assertEqual(name in frappe.get_list(doctype, pluck="name", limit=0), not limited)
					self.assertEqual(frappe.get_doc(doctype, name).has_permission("read"), not limited)
		self.assertRaises(frappe.PermissionError, self._correction, 7)
		self.assertRaises(frappe.PermissionError, self._desk_rate, self.kitchen_warehouse)

	def test_manager_rejects_a_draft_without_a_warehouse(self):
		frappe.set_user(self.head)
		draft = self._wastage()["name"]
		frappe.db.set_value(WASTAGE, draft, "warehouse", None)
		frappe.set_user(self.manager)
		self.assertRaises(frappe.ValidationError, approve_wastage, draft)
		reject_wastage(draft)
		self.assertEqual(frappe.db.get_value(WASTAGE, draft, "status"), "Rejected")
		self.assertEqual(self._balance(self.rice), 10)

	def test_head_with_a_stock_role_is_not_restricted(self):
		self.assertTrue(is_department_restricted(self.head))
		self.assertFalse(is_department_restricted(_user(HEAD, "Stock Manager")))

	def test_granted_permissions(self):
		def granted(doctype, role):
			row = frappe.db.get_value("Custom DocPerm", {"parent": doctype, "role": role, "permlevel": 0}, "*")
			return {p for p in ("read", "write", "create", "submit", "cancel", "delete", "amend") if row.get(p)}

		record = {"read", "write", "create", "submit", "cancel"}
		self.assertEqual(granted(WASTAGE, HEAD), record)
		self.assertEqual(granted(CORRECTION, HEAD), record)
		self.assertTrue(record <= granted(WASTAGE, "URY Manager"))
