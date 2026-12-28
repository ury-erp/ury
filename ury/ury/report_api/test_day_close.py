import unittest
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, getdate

from ury.ury.report_api.day_close import _count_open_work_orders, get_close_day_checklist


def _get_all_by_doctype(fulfilment_rows):
	def get_all(doctype, *args, **kwargs):
		if doctype == "POS Profile":
			return []
		if doctype == "URY Fulfilment Record":
			return fulfilment_rows
		if doctype in ("URY Fulfilment Posting Intent", "URY Stock Reservation"):
			return []
		return []
	return get_all


class TestDayCloseFulfilmentBlocker(unittest.TestCase):
	@patch("ury.ury.report_api.day_close.require_manager")
	@patch("ury.ury.report_api.day_close.frappe.get_all")
	@patch("ury.ury.report_api.day_close.frappe.db.get_value", return_value="URY Co")
	@patch("ury.ury.report_api.day_close.frappe.db.count", return_value=0)
	def test_unposted_fulfilment_is_a_blocker(self, _count, _value, get_all, _manager):
		get_all.side_effect = _get_all_by_doctype(
			[{"name": "FR-1", "posted_to_erpnext": 0, "posting_reference": None}]
		)
		result = get_close_day_checklist("BR-1", "2026-09-04")
		item = next(row for row in result["items"] if row["key"] == "fulfilment_posting")
		self.assertTrue(item["blocking"])
		self.assertEqual(item["count"], 1)

	@patch("ury.ury.report_api.day_close.require_manager")
	@patch("ury.ury.report_api.day_close.frappe.get_all")
	@patch("ury.ury.report_api.day_close.frappe.db.get_value", return_value="URY Co")
	@patch("ury.ury.report_api.day_close.frappe.db.count", return_value=0)
	def test_posted_fulfilment_does_not_block(self, _count, _value, get_all, _manager):
		get_all.side_effect = _get_all_by_doctype(
			[{"name": "FR-1", "posted_to_erpnext": 1, "posting_reference": "STE-1"}]
		)
		result = get_close_day_checklist("BR-1", "2026-09-04")
		item = next(row for row in result["items"] if row["key"] == "fulfilment_posting")
		self.assertFalse(item["blocking"])


class TestOpenWorkOrderCount(FrappeTestCase):
	"""Rows are inserted without validation: only the columns the count reads matter."""

	DAY = "2026-09-04"

	def setUp(self):
		# Unique names, so rows from another test are never counted.
		key = frappe.generate_hash(length=8)
		self.branch, self.other_branch = f"BR-1-{key}", f"BR-2-{key}"
		self.warehouse, self.other_warehouse = f"WH-1-{key}", f"WH-2-{key}"
		self.add_department(self.branch, self.warehouse)
		self.add_department(self.other_branch, self.other_warehouse)

	def tearDown(self):
		frappe.db.rollback()

	def insert(self, doctype, **values):
		doc = frappe.get_doc({"doctype": doctype, "name": frappe.generate_hash(length=12), **values})
		doc.db_insert()
		return doc.name

	def add_department(self, branch, warehouse, enabled=1):
		self.insert("URY Production Department", branch=branch, department_warehouse=warehouse, enabled=enabled)

	def add_work_order(self, warehouse=None, status="Not Started", docstatus=1, created="2026-09-04 23:30:00"):
		name = self.insert("Work Order", fg_warehouse=warehouse or self.warehouse, status=status, docstatus=docstatus)
		frappe.db.set_value("Work Order", name, "creation", created, update_modified=False)

	def count(self, branch=None, day=DAY):
		return _count_open_work_orders(branch or self.branch, getdate(day))

	def test_each_branch_counts_its_own(self):
		self.add_work_order()
		self.add_work_order(status="In Process")
		self.add_work_order(self.other_warehouse)
		self.assertEqual((self.count(), self.count(self.other_branch)), (2, 1))

	def test_finished_and_unsubmitted_work_orders_are_not_counted(self):
		for status in ("Completed", "Stopped", "Closed"):
			self.add_work_order(status=status)
		self.add_work_order(status="Draft", docstatus=0)
		self.add_work_order(status="Cancelled", docstatus=2)
		self.assertEqual(self.count(), 0)

	def test_work_orders_created_after_the_day_are_not_counted(self):
		self.add_work_order(created="2026-08-01 10:00:00")
		self.add_work_order(created="2026-09-05 00:00:00")
		self.assertEqual(self.count(), 1)
		self.assertEqual(self.count(day=add_days(self.DAY, 1)), 2)

	def test_all_departments_of_the_branch_count_even_when_disabled(self):
		bar = f"{self.warehouse}-BAR"
		self.add_department(self.branch, bar, enabled=0)
		self.add_work_order()
		self.add_work_order(bar)
		self.assertEqual(self.count(), 2)

	def test_branch_without_departments_has_none(self):
		self.add_work_order()
		self.assertEqual(self.count("BR-NONE"), 0)

	@patch("ury.ury.report_api.day_close.require_manager")
	def test_checklist_row_is_labelled_as_branch_data(self, _manager):
		self.add_work_order()
		result = get_close_day_checklist(self.branch, self.DAY)
		row = next(item for item in result["items"] if item["key"] == "unposted_production")
		self.assertEqual((row["count"], row["blocking"]), (1, True))
		self.assertNotIn("scope_note", row)
