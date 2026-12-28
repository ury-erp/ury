# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Independent verification tests for V686 (F-2, F-3, F-6, L-3, L-6).

Real records on the site, rolled back by FrappeTestCase. Nothing here changes
application code.
"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, flt, getdate, nowdate

from ury.ury.api import ury_purchase_schedule as ps
from ury.ury.api.test_ury_production_plan_integration import _uniq, make_item
from ury.ury.api.ury_purchase_projection import (
	_expired_batch_qty_by_item,
	_in_scope_transfer_qty_by_item,
	get_projected_available,
)


def _company_and_cost_center():
	row = frappe.get_all(
		"Branch",
		filters={"company": ["is", "set"]},
		fields=["company", "name"],
		order_by="creation asc",
		limit=1,
	)
	if not row:
		raise frappe.DoesNotExistError("No Branch with a Company on this site")
	company = row[0].company
	return company, row[0].name, frappe.db.get_value("Company", company, "cost_center")


def _warehouse(company, hint):
	return frappe.get_doc(
		{"doctype": "Warehouse", "warehouse_name": _uniq(hint), "company": company}
	).insert(ignore_permissions=True).name


def _batch_item(prefix):
	item = make_item(_uniq(prefix))
	doc = frappe.get_doc("Item", item)
	doc.has_batch_no = 1
	doc.has_expiry_date = 1
	doc.save(ignore_permissions=True)
	return item


def _stock_entry(kind, company, cost_center, row):
	row.setdefault("basic_rate", 1)
	row.setdefault("cost_center", cost_center)
	doc = frappe.get_doc(
		{"doctype": "Stock Entry", "stock_entry_type": kind, "company": company, "items": [row]}
	).insert(ignore_permissions=True)
	doc.submit()
	return doc


class TestV686ExpiredBatch(FrappeTestCase):
	"""L-6: receive 10 into batch A (expiry yesterday), issue 4 from it -> expired_qty 6."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company, cls.branch, cls.cost_center = _company_and_cost_center()
		cls.recv = _warehouse(cls.company, "V686 Recv")
		cls.other = _warehouse(cls.company, "V686 Other")

	def setUp(self):
		frappe.set_user("Administrator")

	def _batch(self, item, suffix, expiry):
		return frappe.get_doc(
			{"doctype": "Batch", "item": item, "batch_id": _uniq(suffix), "expiry_date": expiry}
		).insert(ignore_permissions=True)

	def test_receive_10_issue_4_expired_6(self):
		item = _batch_item("V686BATCH")
		batch = self._batch(item, "V686A", add_days(nowdate(), 30))
		_stock_entry(
			"Material Receipt",
			self.company,
			self.cost_center,
			{"item_code": item, "qty": 10, "t_warehouse": self.recv, "batch_no": batch.name},
		)
		_stock_entry(
			"Material Issue",
			self.company,
			self.cost_center,
			{"item_code": item, "qty": 4, "s_warehouse": self.recv, "batch_no": batch.name},
		)
		# ERPNext refuses an expired receipt or issue, so expiry is moved after the movements.
		frappe.db.set_value("Batch", batch.name, "expiry_date", add_days(nowdate(), -1))

		self.assertEqual(flt(_expired_batch_qty_by_item([item], [self.recv], getdate(nowdate())).get(item)), 6.0)

		row = get_projected_available([item], [self.recv])[item]
		self.assertEqual(flt(row["projected_qty"]), 6.0)
		self.assertEqual(flt(row["expired_qty"]), 6.0)
		self.assertEqual(flt(row["projected_available"]), 0.0)

	def test_expiry_equal_to_as_of_date_is_not_expired(self):
		item = _batch_item("V686EQ")
		batch = self._batch(item, "V686EQ", add_days(nowdate(), 30))
		_stock_entry(
			"Material Receipt",
			self.company,
			self.cost_center,
			{"item_code": item, "qty": 5, "t_warehouse": self.recv, "batch_no": batch.name},
		)
		frappe.db.set_value("Batch", batch.name, "expiry_date", nowdate())
		today = getdate(nowdate())
		# expiry_date < as_of_date: expiry on the as-of day is still usable.
		self.assertFalse(_expired_batch_qty_by_item([item], [self.recv], today))
		self.assertEqual(
			flt(_expired_batch_qty_by_item([item], [self.recv], getdate(add_days(nowdate(), 1))).get(item)), 5.0
		)

	def test_warehouse_outside_scope_not_counted(self):
		item = _batch_item("V686SCOPE")
		batch = self._batch(item, "V686SCOPE", add_days(nowdate(), 30))
		_stock_entry(
			"Material Receipt",
			self.company,
			self.cost_center,
			{"item_code": item, "qty": 7, "t_warehouse": self.recv, "batch_no": batch.name},
		)
		frappe.db.set_value("Batch", batch.name, "expiry_date", add_days(nowdate(), -1))
		self.assertEqual(flt(_expired_batch_qty_by_item([item], [self.recv], getdate(nowdate())).get(item)), 7.0)
		self.assertFalse(_expired_batch_qty_by_item([item], [self.other], getdate(nowdate())))

	def test_cancelled_entry_not_counted(self):
		item = _batch_item("V686CANCEL")
		batch = self._batch(item, "V686CANCEL", add_days(nowdate(), 30))
		entry = _stock_entry(
			"Material Receipt",
			self.company,
			self.cost_center,
			{"item_code": item, "qty": 9, "t_warehouse": self.recv, "batch_no": batch.name},
		)
		entry.cancel()
		frappe.db.set_value("Batch", batch.name, "expiry_date", add_days(nowdate(), -1))
		self.assertFalse(_expired_batch_qty_by_item([item], [self.recv], getdate(nowdate())))

	def test_batch_without_expiry_never_expired(self):
		item = _batch_item("V686NOEXP")
		batch = self._batch(item, "V686NOEXP", add_days(nowdate(), 30))
		_stock_entry(
			"Material Receipt",
			self.company,
			self.cost_center,
			{"item_code": item, "qty": 3, "t_warehouse": self.recv, "batch_no": batch.name},
		)
		frappe.db.set_value("Batch", batch.name, "expiry_date", None)
		self.assertFalse(_expired_batch_qty_by_item([item], [self.recv], getdate(add_days(nowdate(), 3650))))


class TestV686TransferScope(FrappeTestCase):
	"""F-6: only Material Transfer MRs with source AND target in scope are excluded."""

	def setUp(self):
		frappe.set_user("Administrator")
		# Per-class commits persist across tests, so each test gets its own fixtures.
		self.company, self.branch, self.cost_center = _company_and_cost_center()
		self.a = _warehouse(self.company, "V686 TA")
		self.b = _warehouse(self.company, "V686 TB")
		self.out = _warehouse(self.company, "V686 TOut")
		self.item = make_item(_uniq("V686TR"))

	def _transfer(self, source, target, qty=3):
		doc = frappe.get_doc(
			{
				"doctype": "Material Request",
				"material_request_type": "Material Transfer",
				"company": self.company,
				"schedule_date": nowdate(),
				"items": [
					{
						"item_code": self.item,
						"qty": qty,
						"schedule_date": nowdate(),
						"from_warehouse": source,
						"warehouse": target,
					}
				],
			}
		).insert(ignore_permissions=True)
		doc.submit()
		return doc

	def test_out_to_in_scope_counts_as_supply(self):
		self._transfer(self.out, self.a)
		self.assertEqual(flt(_in_scope_transfer_qty_by_item([self.item], [self.a, self.b]).get(self.item)), 0.0)
		self.assertEqual(flt(get_projected_available([self.item], [self.a, self.b])[self.item]["transfer_qty"]), 0.0)

	def test_in_scope_to_outside_not_excluded(self):
		self._transfer(self.a, self.out)
		self.assertEqual(flt(_in_scope_transfer_qty_by_item([self.item], [self.a]).get(self.item)), 0.0)

	def test_in_to_in_excluded(self):
		self._transfer(self.a, self.b, qty=3)
		self.assertEqual(flt(_in_scope_transfer_qty_by_item([self.item], [self.a, self.b]).get(self.item)), 3.0)


class TestV686CycleGuards(FrappeTestCase):
	"""F-2 / F-3 / L-3 with real records."""

	def setUp(self):
		frappe.set_user("Administrator")
		self.company, self.branch, self.cost_center = _company_and_cost_center()
		self.recv = _warehouse(self.company, "V686 Guard")
		self.item = make_item(_uniq("V686G"))

	def _schedule(self, enabled=1, weekday=None):
		weekday = weekday or getdate(nowdate()).strftime("%A")
		return frappe.get_doc(
			{
				"doctype": "URY Purchase Schedule",
				"schedule_name": _uniq("V686S"),
				"enabled": enabled,
				"company": self.company,
				"branch": self.branch,
				"warehouse": self.recv,
				"schedule_type": "Weekly",
				"weekday": weekday,
				"repeat_every_weeks": 1,
				"items": [{"item_code": self.item, "lead_time_days": 2}],
			}
		).insert(ignore_permissions=True)

	def test_disabled_schedule_refused(self):
		s = self._schedule(enabled=0)
		with self.assertRaises(frappe.ValidationError):
			ps.create_purchase_cycle(s.name)

	def test_non_due_day_refused(self):
		other = [d for d in ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
			if d != getdate(nowdate()).strftime("%A")][0]
		s = self._schedule(weekday=other)
		with self.assertRaises(frappe.ValidationError) as ctx:
			ps.create_purchase_cycle(s.name)
		self.assertIn("not due", str(ctx.exception).lower())

	def test_repeat_click_on_due_day_returns_existing_draft(self):
		s = self._schedule()
		fake = {"material_request": "MR-FAKE-1", "skipped": [], "existing": False}
		with patch.object(ps, "_existing_cycle_material_request", return_value=None), patch.object(
			ps, "_create_cycle", return_value=fake
		):
			first = ps.create_purchase_cycle(s.name)
		self.assertEqual(first["material_request"], "MR-FAKE-1")
		# Second click: the existing check returns the draft without reaching the cycle.
		with patch.object(ps, "_existing_cycle_material_request", return_value="MR-FAKE-1"), patch.object(
			ps, "_create_cycle"
		) as create:
			second = ps.create_purchase_cycle(s.name)
		create.assert_not_called()
		self.assertEqual(second, {"material_request": "MR-FAKE-1", "skipped": [], "existing": True})

	def test_no_mr_created_does_not_stamp_last_cycle_date(self):
		s = self._schedule()
		projection = [
			{"item_code": self.item, "suggested_qty": 0.0, "blocker": None, "reason": "Projected stock covers the target"}
		]
		with patch.object(ps, "build_projection", return_value=projection), patch.object(
			ps, "_stamp_schedule_dates"
		) as stamp:
			result = ps._create_cycle(s, getdate(nowdate()), list(s.items))
		self.assertIsNone(result["material_request"])
		stamp.assert_not_called()
		self.assertFalse(frappe.db.get_value("URY Purchase Schedule", s.name, "last_cycle_date"))

	def test_mr_created_stamps_last_cycle_date(self):
		s = self._schedule()
		projection = [
			{
				"item_code": self.item,
				"suggested_qty": 5.0,
				"stock_uom": "Nos",
				"purchase_uom": "Nos",
				"conversion_factor": 1.0,
				"avg_daily_consumption": 1.0,
				"coverage_days": 9,
				"forecast_qty": 9.0,
				"buffer_qty": 0.0,
				"projected_available": 0.0,
				"blocker": None,
			}
		]
		with patch.object(ps, "build_projection", return_value=projection):
			result = ps._create_cycle(s, getdate(nowdate()), list(s.items))
		self.assertTrue(result["material_request"])
		self.assertEqual(
			getdate(frappe.db.get_value("URY Purchase Schedule", s.name, "last_cycle_date")), getdate(nowdate())
		)
