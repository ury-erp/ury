# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Role access for URY Purchase Schedule (PR #686, F-4, F-5).

Each test runs as a user holding only the roles under test, with real records:
the schedule, Branch, Warehouse and Item links are validated against the user's
permissions. The patch grants are applied in setUpClass (idempotent).
"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, getdate, nowdate

from ury.patches.v3_57 import grant_purchase_schedule_role_access as grant

SCHEDULE = "URY Purchase Schedule"
CONSUMPTION = "ury.ury.api.ury_purchase_projection.get_avg_daily_consumption"


def _user(email, roles):
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": email.split("@")[0],
				"send_welcome_email": 0,
				"roles": [{"role": role} for role in roles],
			}
		).insert(ignore_permissions=True)
	return email


class TestPurchaseScheduleRoles(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		grant.execute()
		frappe.clear_cache()

		suffix = frappe.generate_hash(length=6)
		cls.company = frappe.get_all("Company", pluck="name", limit=1)[0]
		root = frappe.db.get_value("Warehouse", {"company": cls.company, "is_group": 1, "parent_warehouse": ["is", "not set"]}, "name")
		cls.branch = frappe.get_doc({
					"doctype": "Branch",
					"branch": f"UT686 Branch {suffix}",
					"user": [{"user": "Administrator", "branch": f"UT686 Branch {suffix}"}],
				}).insert(ignore_permissions=True).name
		cls.warehouse = (
			frappe.get_doc(
				{
					"doctype": "Warehouse",
					"warehouse_name": f"UT686 Receiving {suffix}",
					"company": cls.company,
					"parent_warehouse": root,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)
		cls.supplier = (
			frappe.get_doc({"doctype": "Supplier", "supplier_name": f"UT686 Supplier {suffix}", "supplier_group": frappe.db.get_value("Supplier Group", {"is_group": 0}, "name") or "All Supplier Groups"})
			.insert(ignore_permissions=True)
			.name
		)
		cls.pm = _user(f"ut686-pm-{suffix}@example.com", ["Purchase Manager"])
		cls.ury_manager = _user(f"ut686-urym-{suffix}@example.com", ["URY Manager"])
		cls.purchase_user = _user(f"ut686-pu-{suffix}@example.com", ["Purchase User", "Stock Manager"])

	def tearDown(self):
		frappe.set_user("Administrator")
		super().tearDown()

	def _make_item(self):
		# A fresh item per schedule: an item may sit in one enabled schedule per warehouse.
		code = f"UT686-ITEM-{frappe.generate_hash(length=6)}"
		return (
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": code,
					"item_name": code,
					"item_group": "All Item Groups",
					"stock_uom": "Nos",
					"is_stock_item": 1,
					"maintain_stock": 1,
				}
			)
			.insert(ignore_permissions=True)
			.name
		)

	def _schedule_payload(self, weekday=None):
		item = self._make_item()
		return {
			"doctype": SCHEDULE,
			"schedule_name": f"UT686 Schedule {frappe.generate_hash(length=6)}",
			"enabled": 1,
			"company": self.company,
			"branch": self.branch,
			"warehouse": self.warehouse,
			"schedule_type": "Weekly",
			"weekday": weekday or getdate(nowdate()).strftime("%A"),
			"repeat_every_weeks": 1,
			"consumption_lookback_days": 28,
			"stock_scope_warehouses": [{"warehouse": self.warehouse}],
			"items": [{"item_code": item, "supplier": self.supplier, "lead_time_days": 2}],
		}

	def _save_schedule_as(self, user, **overrides):
		payload = self._schedule_payload()
		payload.update(overrides)
		frappe.set_user(user)
		try:
			return frappe.get_doc(payload).insert()
		finally:
			frappe.set_user("Administrator")

	def test_purchase_manager_saves_schedule_with_branch_and_warehouse(self):
		doc = self._save_schedule_as(self.pm)
		self.assertTrue(frappe.db.exists(SCHEDULE, doc.name))
		self.assertEqual(doc.branch, self.branch)
		self.assertEqual(doc.warehouse, self.warehouse)

	def test_ury_manager_saves_schedule_with_branch_and_warehouse(self):
		doc = self._save_schedule_as(self.ury_manager)
		self.assertTrue(frappe.db.exists(SCHEDULE, doc.name))

	def test_ury_manager_has_full_schedule_access(self):
		for ptype in ("select", "read", "write", "create", "delete", "report", "export", "print"):
			with self.subTest(ptype=ptype):
				self.assertTrue(frappe.has_permission(SCHEDULE, ptype, user=self.ury_manager), ptype)

	def test_purchase_user_and_stock_manager_can_read_branch(self):
		self.assertTrue(frappe.has_permission("Branch", "read", user=self.purchase_user))
		self.assertTrue(frappe.has_permission("Branch", "select", user=self.purchase_user))

	def test_purchase_manager_can_read_warehouse(self):
		self.assertTrue(frappe.has_permission("Warehouse", "read", user=self.pm))
		self.assertTrue(frappe.has_permission("Warehouse", "select", user=self.pm))

	def test_ury_manager_due_day_cycle_creates_draft_material_request(self):
		doc = self._save_schedule_as(self.ury_manager)
		item = doc.items[0].item_code
		# Consumption is the only mocked input; projection, MR creation and permissions are real.
		with patch(CONSUMPTION, return_value={item: 5.0}):
			frappe.set_user(self.ury_manager)
			try:
				from ury.ury.api.ury_purchase_schedule import create_purchase_cycle

				result = create_purchase_cycle(doc.name, cycle_date=nowdate())
			finally:
				frappe.set_user("Administrator")

		self.assertTrue(result["material_request"], result)
		mr = frappe.get_doc("Material Request", result["material_request"])
		self.assertEqual(mr.docstatus, 0)
		self.assertEqual(mr.custom_ury_purchase_schedule, doc.name)
		self.assertEqual([row.item_code for row in mr.items], [item])

	def test_grant_is_idempotent(self):
		grant.execute()
		grant.execute()
		rows = frappe.get_all(
			"Custom DocPerm",
			filters={"parent": SCHEDULE, "role": "URY Manager", "permlevel": 0, "if_owner": 0},
		)
		self.assertEqual(len(rows), 1)
