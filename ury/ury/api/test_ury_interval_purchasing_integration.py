# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Real-record tests for Item Buffer Stock % and interval purchasing.

Like ``test_ury_production_plan_integration``, these run against the real site
(real Items, BOMs, Warehouses, Stock Entries, Sales Plans, Production Plans,
Material Requests, Purchase Orders, URY Purchase Schedules) and nothing mocks
``frappe.db``. Fixtures are created per class / per test with random suffixes
and rolled back by ``FrappeTestCase``.

The company, branch and cost center below are looked up from the site instead
of hardcoded, because the older integration module assumes a company ``URY``
that does not exist on every dev site.

The scheduler entry point (``create_due_purchase_cycles``) commits per schedule
and is therefore NOT called here; it is run once by hand against a restorable
site and its pieces (``is_schedule_due`` / ``due_rows``) are asserted below.
"""

from __future__ import annotations

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, flt, getdate, nowdate

from ury.ury.api.test_ury_production_plan_integration import (
	_uniq,
	make_config,
	make_department,
	make_item,
	make_production_unit,
	make_real_sales_plan,
	make_warehouse,
	stock_receipt,
)
from ury.ury.api.ury_production_plan_material_request import (
	generate_purchase_material_request_for_sales_plan,
)
from ury.ury.api.ury_production_transfer import generate_transfer_material_request_for_production_plan
from ury.ury.api.ury_purchase_projection import get_projected_available
from ury.ury.api.ury_purchase_schedule import (
	create_purchase_cycle,
	due_rows,
	is_schedule_due,
	on_material_request_submit,
)
from ury.ury.api.ury_sales_plan import advance_plan_to_approved
from ury.ury.api.ury_sales_plan_production_plan import create_or_get_department_production_plans
from ury.ury.api.ury_supplier_purchase_order import run_material_request_purchase_order_job
from ury.ury.doctype.ury_purchase_schedule.ury_purchase_schedule import get_items_from_item_group


def _site_scope():
	"""(company, branch, cost_center) of a company that already has a branch on this site."""
	row = frappe.db.sql(
		"""
		select b.company, b.name from `tabBranch` b
		inner join `tabCompany` c on c.name = b.company
		where ifnull(b.company, '') != '' and c.cost_center is not null
		order by (c.name = 'Half and Honey') desc, b.creation limit 1
		""",
		as_dict=True,
	)
	if not row:
		raise frappe.DoesNotExistError("No Branch with a Company on this site")
	company = row[0].company
	return company, row[0].name, frappe.db.get_value("Company", company, "cost_center")


def _make_bom(item_code, components, company):
	currency = frappe.db.get_value("Company", company, "default_currency")
	doc = frappe.get_doc(
		{
			"doctype": "BOM",
			"item": item_code,
			"company": company,
			"quantity": 1,
			"currency": currency,
			"conversion_rate": 1,
			"items": [{"item_code": c, "qty": q, "uom": u, "rate": 1} for c, q, u in components],
		}
	)
	doc.insert(ignore_permissions=True)
	doc.submit()
	return doc.name


def _make_supplier(name):
	"""Unique supplier per run so the class does not depend on suppliers already on the site."""
	if not frappe.db.exists("Supplier", name):
		group = frappe.db.get_value("Supplier Group", {"is_group": 0}, "name") or frappe.db.get_value(
			"Supplier Group", {}, "name"
		)
		frappe.get_doc(
			{
				"doctype": "Supplier",
				"supplier_name": name,
				"supplier_group": group,
				"supplier_type": "Company",
			}
		).insert(ignore_permissions=True)
	return name


def _stock_entry(kind, item_code, qty, company, cost_center, posting_date=None, source=None, target=None):
	row = {"item_code": item_code, "qty": qty, "basic_rate": 1, "cost_center": cost_center}
	if source:
		row["s_warehouse"] = source
	if target:
		row["t_warehouse"] = target
	doc = {
		"doctype": "Stock Entry",
		"stock_entry_type": kind,
		"company": company,
		"items": [row],
	}
	if posting_date:
		doc.update(posting_date=posting_date, set_posting_time=1)
	if kind == "Material Issue":
		row["expense_account"] = frappe.db.get_value("Company", company, "stock_adjustment_account")
	entry = frappe.get_doc(doc)
	entry.insert(ignore_permissions=True)
	entry.submit()
	return entry.name


class _SettingsMixin:
	def _set_settings(self, **values):
		self._settings_before = getattr(self, "_settings_before", {})
		for field, value in values.items():
			self._settings_before.setdefault(
				field, frappe.db.get_single_value("URY Production Settings", field)
			)
			frappe.db.set_single_value("URY Production Settings", field, value)

	def _restore_settings(self):
		for field, value in getattr(self, "_settings_before", {}).items():
			frappe.db.set_single_value("URY Production Settings", field, value)
		self._settings_before = {}


class TestBufferStockRealRecords(_SettingsMixin, FrappeTestCase):
	"""RAW is 10 Kg per ITEM; a plan of 4 ITEM needs 40 Kg. At 20% buffer: 8 Kg, 48 Kg in all."""

	def setUp(self):
		frappe.set_user("Administrator")
		self.company, self.branch, self.cost_center = _site_scope()
		self.suffix = _uniq("BUF")
		self.store = make_warehouse(f"{self.suffix} Store", self.company)
		self.dept_wh = make_warehouse(f"{self.suffix} Dept WH", self.company)
		self.department = make_department(
			f"{self.suffix} Dept", self.dept_wh, self.branch, self.company, self.cost_center
		)
		self.unit = make_production_unit(f"{self.suffix} Unit", self.department, self.branch, self.company)
		self.raw = make_item(f"{self.suffix}-RAW")
		self.item = make_item(f"{self.suffix}-ITEM")
		self.bom = _make_bom(self.item, [(self.raw, 10, "Kg")], self.company)
		make_config(self.item, self.department, self.unit, self.bom, branch=self.branch)
		self._set_settings(
			store_warehouse=self.store,
			require_active_menu_for_planning=0,
			purchase_request_warehouse="Department Warehouse",
			use_store_stock_before_purchase=0,
		)

	def tearDown(self):
		self._restore_settings()

	def _buffer(self, pct):
		frappe.db.set_value("Item", self.raw, "custom_ury_buffer_stock_percent", pct)

	def _plan(self, qty=4):
		doc = make_real_sales_plan(
			[
				{
					"item_code": self.item,
					"qty": qty,
					"production_policy": "PRE_PRODUCED",
					"department": self.department,
					"bom": self.bom,
				}
			],
			branch=self.branch,
			company=self.company,
		)
		doc = advance_plan_to_approved(doc)
		result = create_or_get_department_production_plans(doc, submit=True)
		return doc, frappe.get_doc("Production Plan", result["production_plans"][0]["production_plan"])

	def _mrs(self, plan_name, mr_type):
		names = frappe.get_all(
			"Material Request Item",
			filters={"production_plan": plan_name, "docstatus": 1},
			pluck="parent",
			distinct=True,
		)
		mrs = [frappe.get_doc("Material Request", n) for n in sorted(names)]
		return [mr for mr in mrs if mr.material_request_type == mr_type]

	def _raw_rows(self, mrs):
		return [row for mr in mrs for row in mr.items if row.item_code == self.raw]

	def test_bypass_mode_buys_base_demand_plus_buffer(self):
		self._buffer(20)
		sales_plan, plan = self._plan(qty=4)

		rows = self._raw_rows(self._mrs(plan.name, "Purchase"))
		self.assertEqual(len(rows), 1)
		self.assertEqual(flt(rows[0].qty), 48.0)
		self.assertEqual(flt(rows[0].custom_ury_buffer_qty), 8.0)

		plan.reload()
		plan_rows = [r for r in plan.mr_items if r.item_code == self.raw and r.material_request_type == "Purchase"]
		self.assertEqual((flt(plan_rows[0].custom_ury_base_demand_qty), flt(plan_rows[0].custom_ury_buffer_qty)), (40.0, 8.0))
		# Production quantity is untouched by the buffer.
		self.assertEqual([flt(r.planned_qty) for r in plan.po_items if r.item_code == self.item], [4.0])

		# Re-running creates nothing more.
		self.assertEqual(generate_purchase_material_request_for_sales_plan(sales_plan.name)["material_requests"], [])

	def test_no_buffer_keeps_base_demand_only(self):
		sales_plan, plan = self._plan(qty=4)
		rows = self._raw_rows(self._mrs(plan.name, "Purchase"))
		self.assertEqual((flt(rows[0].qty), flt(rows[0].custom_ury_buffer_qty)), (40.0, 0.0))

	def test_department_stock_covering_demand_and_buffer_buys_nothing(self):
		self._buffer(20)
		stock_receipt(self.raw, self.dept_wh, 48, company=self.company)
		sales_plan, plan = self._plan(qty=4)
		self.assertEqual(self._mrs(plan.name, "Purchase"), [])

	def test_department_surplus_does_not_buy_its_own_buffer(self):
		# Demand 10, stock 12, buffer 20% = 2: stock covers it, so nothing is bought or moved.
		self._buffer(20)
		stock_receipt(self.raw, self.dept_wh, 12, company=self.company)
		stock_receipt(self.raw, self.store, 100, company=self.company)
		self._set_settings(use_store_stock_before_purchase=1)
		sales_plan, plan = self._plan(qty=1)
		self.assertEqual(self._mrs(plan.name, "Purchase"), [])
		self.assertIsNone(generate_transfer_material_request_for_production_plan(plan.name)["material_request"])

	def test_store_first_mode_buffer_in_purchase_and_transfer(self):
		self._buffer(20)
		stock_receipt(self.raw, self.store, 20, company=self.company)
		self._set_settings(use_store_stock_before_purchase=1)
		sales_plan, plan = self._plan(qty=4)  # 48 Kg needed with buffer; Store has 20

		purchase = self._raw_rows(self._mrs(plan.name, "Purchase"))
		self.assertEqual([flt(r.qty) for r in purchase], [28.0])

		# The plan's own on_submit hook already raised the Transfer MR; an explicit call finds nothing owed.
		transfer = self._raw_rows(self._mrs(plan.name, "Material Transfer"))
		self.assertEqual([flt(r.qty) for r in transfer], [20.0])
		self.assertEqual(flt(transfer[0].custom_ury_buffer_qty), 8.0)
		self.assertIsNone(generate_transfer_material_request_for_production_plan(plan.name)["material_request"])

	def _save_buffer(self, pct):
		# Fresh document per attempt: a failed save() already stamps the in-memory doc with a
		# new timestamp, so reusing it would fail the stale-timestamp check instead.
		item = frappe.get_doc("Item", self.raw)
		item.custom_ury_buffer_stock_percent = pct
		item.save(ignore_permissions=True)

	def test_item_validation_uses_default_maximum_when_settings_never_saved(self):
		# Frappe reads an unsaved Percent single as 0; that must mean "unset", i.e. 100.
		self._set_settings(max_buffer_stock_percent=0)
		with self.assertRaises(frappe.ValidationError):
			self._save_buffer(150)
		self._save_buffer(20)
		with self.assertRaises(frappe.ValidationError):
			self._save_buffer(-1)

	def test_item_validation_respects_configured_maximum(self):
		self._set_settings(max_buffer_stock_percent=30)
		with self.assertRaises(frappe.ValidationError):
			self._save_buffer(31)
		self._save_buffer(30)


def _setup_interval_fixtures(cls):
	frappe.set_user("Administrator")
	cls.company, cls.branch, cls.cost_center = _site_scope()
	cls.suffix = _uniq("INT")
	if not frappe.db.exists("UOM", "Packet"):
		frappe.get_doc({"doctype": "UOM", "uom_name": "Packet", "must_be_whole_number": 1}).insert(ignore_permissions=True)
	elif not frappe.db.get_value("UOM", "Packet", "must_be_whole_number"):
		frappe.db.set_value("UOM", "Packet", "must_be_whole_number", 1)

	cls.recv = make_warehouse(f"{cls.suffix} Recv", cls.company)
	cls.second = make_warehouse(f"{cls.suffix} Second", cls.company)
	cls.item_a = make_item(f"{cls.suffix}-A")
	cls.item_b = make_item(f"{cls.suffix}-B")
	a = frappe.get_doc("Item", cls.item_a)
	a.purchase_uom = "Packet"
	a.lead_time_days = 2
	a.custom_ury_buffer_stock_percent = 10
	a.append("uoms", {"uom": "Packet", "conversion_factor": 5})
	a.save(ignore_permissions=True)
	b = frappe.get_doc("Item", cls.item_b)
	b.lead_time_days = 2
	if not frappe.db.exists("UOM", "ZZ Lot 2"):
		frappe.get_doc({"doctype": "UOM", "uom_name": "ZZ Lot 2"}).insert(ignore_permissions=True)
	b.append("uoms", {"uom": "ZZ Lot 2", "conversion_factor": 2})
	b.save(ignore_permissions=True)

	today = nowdate()
	for item in (cls.item_a, cls.item_b):
		_stock_entry("Material Receipt", item, 30, cls.company, cls.cost_center, add_days(today, -25), target=cls.recv)
		_stock_entry("Material Transfer", item, 5, cls.company, cls.cost_center, add_days(today, -20), source=cls.recv, target=cls.second)
		_stock_entry("Material Issue", item, 14, cls.company, cls.cost_center, add_days(today, -12), source=cls.recv)
		_stock_entry("Material Issue", item, 11, cls.company, cls.cost_center, add_days(today, -8), source=cls.recv)
		_stock_entry("Material Issue", item, 3, cls.company, cls.cost_center, add_days(today, -6), source=cls.second)

	cls.supplier_a = _make_supplier(f"{cls.suffix} Supplier A")
	cls.supplier_b = _make_supplier(f"{cls.suffix} Supplier B")
	cls.schedule = frappe.get_doc(
		{
			"doctype": "URY Purchase Schedule",
			"schedule_name": f"{cls.suffix} Weekly",
			"enabled": 1,
			"company": cls.company,
			"branch": cls.branch,
			"warehouse": cls.recv,
			"schedule_type": "Weekly",
			"weekday": getdate(today).strftime("%A"),
			"repeat_every_weeks": 1,
			"consumption_lookback_days": 28,
			"stock_scope_warehouses": [{"warehouse": cls.recv}, {"warehouse": cls.second}],
			"items": [
				{"item_code": cls.item_b, "supplier": cls.supplier_b, "uom": "ZZ Lot 2"},
				{"item_code": cls.item_a, "supplier": cls.supplier_a},
			],
		}
	).insert(ignore_permissions=True)


class TestIntervalPurchasingRealRecords(_SettingsMixin, FrappeTestCase):
	"""Weekly schedule over two raw materials with real stock history.

	Scope warehouses: RECV and SECOND. History (lookback 28 days): 30 Kg received
	into RECV; 5 Kg moved RECV -> SECOND (inside the scope, must not count as
	consumption); 14 + 11 Kg issued from RECV and 3 Kg from SECOND (28 Kg consumed,
	1.0 Kg/day). 2 Kg is left in scope.

	Interval 7 days + lead time 2 days = 9 days of cover:
	  A: forecast 9, buffer 10% = 0.9, target 9.9, net 7.9 Kg -> 2 whole Packets (10 Kg)
	  B: forecast 9, no buffer, net 7 Kg, order multiple 2 -> 8 Kg
	"""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_setup_interval_fixtures(cls)

	def setUp(self):
		frappe.set_user("Administrator")

	def test_schedule_defaults_and_sorting(self):
		rows = self.schedule.items
		self.assertEqual([r.item_code for r in rows], [self.item_a, self.item_b])  # sorted
		self.assertEqual([r.lead_time_days for r in rows], [2, 2])  # defaulted from Item
		self.assertEqual(rows[0].item_group, "Products")
		self.assertEqual(self.schedule.interval_days_for(rows[0]), 7)

	def test_get_items_from_item_group_returns_purchase_items(self):
		codes = {row["item_code"] for row in get_items_from_item_group("Products")}
		self.assertTrue({self.item_a, self.item_b} <= codes)

	def test_item_cannot_be_in_two_enabled_schedules_for_same_warehouse(self):
		clash = frappe.get_doc(
			{
				"doctype": "URY Purchase Schedule",
				"schedule_name": f"{self.suffix} Clash",
				"enabled": 1,
				"company": self.company,
				"branch": self.branch,
				"warehouse": self.recv,
				"schedule_type": "Fixed Days",
				"interval_days": 30,
				"items": [{"item_code": self.item_a, "supplier": self.supplier_a}],
			}
		)
		with self.assertRaises(frappe.ValidationError):
			clash.insert(ignore_permissions=True)

	def test_manual_run_refused_when_schedule_disabled(self):
		# F-2: the scheduler skips disabled schedules, so a manual run must be refused too.
		frappe.db.set_value("URY Purchase Schedule", self.schedule.name, "enabled", 0)
		with self.assertRaises(frappe.ValidationError) as ctx:
			create_purchase_cycle(self.schedule.name, nowdate())
		self.assertIn("disabled", str(ctx.exception).lower())
		self.assertFalse(
			frappe.db.exists("Material Request", {"custom_ury_purchase_schedule": self.schedule.name, "docstatus": ("<", 2)})
		)

	def test_manual_run_refused_on_non_due_day(self):
		# F-3: the schedule is weekly on today's weekday, so tomorrow is not due.
		tomorrow = add_days(nowdate(), 1)
		with self.assertRaises(frappe.ValidationError) as ctx:
			create_purchase_cycle(self.schedule.name, tomorrow)
		self.assertIn("not due", str(ctx.exception).lower())
		self.assertIn(str(getdate(add_days(nowdate(), 7))), str(ctx.exception))
		self.assertFalse(
			frappe.db.exists("Material Request", {"custom_ury_purchase_schedule": self.schedule.name, "docstatus": ("<", 2)})
		)

	def test_in_scope_transfer_is_not_supply(self):
		# F-6: an open transfer between two scope warehouses adds indented qty to the target
		# Bin. It moves stock inside the scope, so projected availability must not change.
		baseline = get_projected_available([self.item_a], [self.recv, self.second])[self.item_a]
		transfer = frappe.get_doc(
			{
				"doctype": "Material Request",
				"material_request_type": "Material Transfer",
				"company": self.company,
				"schedule_date": nowdate(),
				"items": [
					{
						"item_code": self.item_a,
						"qty": 3,
						"schedule_date": nowdate(),
						"from_warehouse": self.recv,
						"warehouse": self.second,
					}
				],
			}
		).insert(ignore_permissions=True)
		transfer.submit()

		after = get_projected_available([self.item_a], [self.recv, self.second])[self.item_a]
		self.assertEqual(flt(after["transfer_qty"]), 3.0)
		self.assertEqual(flt(after["projected_available"]), 2.0)
		self.assertEqual(flt(after["projected_available"]), flt(baseline["projected_available"]))

	def test_expired_batch_stock_is_not_available(self):
		# L-6: batch stock past its expiry date in scope is not available to the projection.
		item = make_item(f"{self.suffix}-BATCH")
		item_doc = frappe.get_doc("Item", item)
		item_doc.has_batch_no = 1
		item_doc.has_expiry_date = 1
		item_doc.save(ignore_permissions=True)
		# ERPNext refuses to receive an expired batch, so it is received fresh and expired after.
		expired = frappe.get_doc(
			{"doctype": "Batch", "item": item, "batch_id": f"{self.suffix}-OLD", "expiry_date": add_days(nowdate(), 30)}
		).insert(ignore_permissions=True)
		fresh = frappe.get_doc(
			{"doctype": "Batch", "item": item, "batch_id": f"{self.suffix}-NEW", "expiry_date": add_days(nowdate(), 30)}
		).insert(ignore_permissions=True)
		for batch, qty in ((expired.name, 10), (fresh.name, 4)):
			entry = frappe.get_doc(
				{
					"doctype": "Stock Entry",
					"stock_entry_type": "Material Receipt",
					"company": self.company,
					"items": [
						{
							"item_code": item,
							"qty": qty,
							"basic_rate": 1,
							"cost_center": self.cost_center,
							"t_warehouse": self.recv,
							"batch_no": batch,
						}
					],
				}
			).insert(ignore_permissions=True)
			entry.submit()

		frappe.db.set_value("Batch", expired.name, "expiry_date", add_days(nowdate(), -1))
		row = get_projected_available([item], [self.recv])[item]
		self.assertEqual(flt(row["projected_qty"]), 14.0)
		self.assertEqual(flt(row["expired_qty"]), 10.0)
		self.assertEqual(flt(row["projected_available"]), 4.0)

	def test_purchase_manager_cycle_excludes_expired_batch_stock(self):
		"""System computation: a Purchase Manager without Batch read runs a due-day cycle
		for a batch item. The expired batch is excluded from the projected stock."""
		from ury.patches.v3_57 import grant_purchase_schedule_role_access

		grant_purchase_schedule_role_access.execute()
		today = nowdate()
		item = make_item(f"{self.suffix}-PMB")
		item_doc = frappe.get_doc("Item", item)
		item_doc.has_batch_no = 1
		item_doc.has_expiry_date = 1
		item_doc.save(ignore_permissions=True)
		# The fresh batch is created first and expires first: ERPNext's automatic batch choice
		# for the issue follows that order.
		new = frappe.get_doc(
			{"doctype": "Batch", "item": item, "batch_id": f"{self.suffix}-PMNEW", "expiry_date": add_days(today, 30)}
		).insert(ignore_permissions=True)
		old = frappe.get_doc(
			{"doctype": "Batch", "item": item, "batch_id": f"{self.suffix}-PMOLD", "expiry_date": add_days(today, 60)}
		).insert(ignore_permissions=True)

		def batch_entry(kind, batch, qty, posting, source=None, target=None):
			row = {"item_code": item, "qty": qty, "basic_rate": 1, "cost_center": self.cost_center}
			if batch:
				row["batch_no"] = batch
			if source:
				row["s_warehouse"] = source
			if target:
				row["t_warehouse"] = target
			entry = frappe.get_doc(
				{
					"doctype": "Stock Entry",
					"stock_entry_type": kind,
					"company": self.company,
					"posting_date": posting,
					"set_posting_time": 1,
					"items": [row],
				}
			).insert(ignore_permissions=True)
			entry.submit()

		# 34 fresh and 10 old received; the issue of 28 (27 days ago, 1.0 per day over 28 days)
		# takes the fresh batch, leaving 6 fresh. The old batch expires afterwards.
		batch_entry("Material Receipt", new.name, 34, add_days(today, -30), target=self.recv)
		batch_entry("Material Receipt", old.name, 10, add_days(today, -29), target=self.recv)
		batch_entry("Material Issue", None, 28, add_days(today, -27), source=self.recv)
		frappe.db.set_value("Batch", old.name, "expiry_date", add_days(today, -1))

		schedule = frappe.get_doc(
			{
				"doctype": "URY Purchase Schedule",
				"schedule_name": f"{self.suffix} PM Batch",
				"enabled": 1,
				"company": self.company,
				"branch": self.branch,
				"warehouse": self.recv,
				"schedule_type": "Weekly",
				"weekday": getdate(today).strftime("%A"),
				"repeat_every_weeks": 1,
				"consumption_lookback_days": 28,
				"stock_scope_warehouses": [{"warehouse": self.recv}],
				"items": [{"item_code": item, "supplier": self.supplier_a, "lead_time_days": 2}],
			}
		).insert(ignore_permissions=True)

		# Purchase Manager only: no URY roles, no Batch read.
		user = f"pm-{self.suffix.lower()}@example.com"
		if not frappe.db.exists("User", user):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": user,
					"first_name": "Purchase",
					"send_welcome_email": 0,
					"roles": [{"role": "Purchase Manager"}],
				}
			).insert(ignore_permissions=True)
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user(user)
		self.assertFalse(frappe.has_permission("Batch", "read", user=user))

		result = create_purchase_cycle(schedule.name, today)
		self.assertIsNotNone(result["material_request"], result)
		mr = frappe.get_doc("Material Request", result["material_request"])
		# forecast 1.0 x 9 days = 9; available excluding the expired 10 = 6; net 3.
		self.assertEqual(flt(mr.items[0].qty), 3.0)
		self.assertEqual(flt(mr.items[0].custom_ury_projected_available), 6.0)

	def test_due_rules_on_real_schedule(self):
		today = nowdate()
		schedule = frappe.get_doc("URY Purchase Schedule", self.schedule.name)
		schedule.name = f"{self.suffix} Unsaved"  # no draft Material Requests belong to this name
		schedule.last_cycle_date = None
		self.assertTrue(is_schedule_due(schedule, today))
		self.assertFalse(is_schedule_due(schedule, add_days(today, 1)))  # other weekday
		self.assertEqual(len(due_rows(schedule, today)), 2)
		schedule.last_cycle_date = add_days(today, -3)
		self.assertFalse(is_schedule_due(schedule, today))  # too recent



class TestIntervalPurchaseCycleCommits(_SettingsMixin, FrappeTestCase):
	"""Runs `run_material_request_purchase_order_job`, which commits. It has its own
	fixtures so its committed documents do not change the other interval tests."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		_setup_interval_fixtures(cls)

	def setUp(self):
		frappe.set_user("Administrator")

	def test_cycle_projection_material_request_and_draft_purchase_orders(self):
		today = nowdate()
		projected = get_projected_available([self.item_a, self.item_b], [self.recv, self.second])
		self.assertEqual(flt(projected[self.item_a]["projected_available"]), 2.0)

		# 1. Draft Material Request with the calculation on each row.
		result = create_purchase_cycle(self.schedule.name, today)
		self.assertFalse(result["existing"])
		mr = frappe.get_doc("Material Request", result["material_request"])
		self.assertEqual((mr.docstatus, mr.material_request_type), (0, "Purchase"))
		self.assertEqual(mr.custom_ury_purchase_schedule, self.schedule.name)
		self.assertEqual(getdate(mr.custom_ury_cycle_date), getdate(today))
		rows = {row.item_code: row for row in mr.items}
		self.assertEqual([row.item_code for row in mr.items], [self.item_a, self.item_b])

		a = rows[self.item_a]
		self.assertEqual((flt(a.qty), a.uom, flt(a.conversion_factor)), (2.0, "Packet", 5.0))
		self.assertEqual(flt(a.custom_ury_avg_daily_consumption), 1.0)  # in-scope transfer not counted
		self.assertEqual(a.custom_ury_coverage_days, 9)
		self.assertEqual(flt(a.custom_ury_forecast_qty), 9.0)
		self.assertAlmostEqual(flt(a.custom_ury_buffer_qty), 0.9)
		self.assertEqual(flt(a.custom_ury_projected_available), 2.0)
		b = rows[self.item_b]
		self.assertEqual((flt(b.qty), b.uom, flt(b.stock_qty)), (4.0, "ZZ Lot 2", 8.0))
		self.assertEqual(flt(b.custom_ury_buffer_qty), 0.0)

		schedule = frappe.get_doc("URY Purchase Schedule", self.schedule.name)
		self.assertEqual(getdate(schedule.last_cycle_date), getdate(today))
		self.assertEqual(getdate(schedule.next_cycle_date), getdate(add_days(today, 7)))

		# 2. Same schedule and date again: the existing draft is returned, nothing new.
		again = create_purchase_cycle(self.schedule.name, today)
		self.assertEqual((again["existing"], again["material_request"]), (True, mr.name))
		self.assertEqual(
			frappe.db.count("Material Request", {"custom_ury_purchase_schedule": self.schedule.name, "docstatus": ("<", 2)}), 1
		)

		# 3. Submitting the MR queues the draft Purchase Order job with the schedule's suppliers.
		with patch("ury.ury.api.ury_supplier_purchase_order.frappe.enqueue") as enqueue:
			mr.submit()
		self.assertTrue(enqueue.called)
		kwargs = enqueue.call_args.kwargs
		self.assertIn(mr.name, kwargs["job_id"])
		self.assertEqual(set(kwargs["supplier_overrides"].values()), {self.supplier_a, self.supplier_b})

		# 4. Run the job body: one draft PO per supplier, in packets for A.
		outcome = run_material_request_purchase_order_job(
			mr_names=kwargs["mr_names"],
			supplier_overrides=kwargs["supplier_overrides"],
			context=kwargs.get("context"),
			triggered_by="Administrator",
		)
		self.assertEqual(outcome["failures"], [])
		self.assertEqual(outcome["blocked"], [])
		pos = [frappe.get_doc("Purchase Order", entry["purchase_order"]) for entry in outcome["purchase_orders"]]
		self.assertEqual(sorted(po.supplier for po in pos), sorted([self.supplier_a, self.supplier_b]))
		self.assertTrue(all(po.docstatus == 0 for po in pos))
		po_a = next(po for po in pos if po.supplier == self.supplier_a)
		self.assertEqual((flt(po_a.items[0].qty), po_a.items[0].uom, flt(po_a.items[0].stock_qty)), (2.0, "Packet", 10.0))

		# 5. A second run creates no duplicate PO.
		repeat = run_material_request_purchase_order_job(
			mr_names=kwargs["mr_names"],
			supplier_overrides=kwargs["supplier_overrides"],
			context=kwargs.get("context"),
			triggered_by="Administrator",
		)
		self.assertEqual(repeat["purchase_orders"], [])

		# 6. last_ordered_date is stamped on the schedule rows.
		for row in frappe.get_doc("URY Purchase Schedule", self.schedule.name).items:
			self.assertEqual(getdate(row.last_ordered_date), getdate(today))

		# 7. Next cycle: the submitted MR now counts as incoming supply (indented qty),
		# so projected stock covers the target and no new request is raised.
		later = create_purchase_cycle(self.schedule.name, add_days(today, 7))
		self.assertIsNone(later["material_request"])
		self.assertTrue(later["skipped"])
