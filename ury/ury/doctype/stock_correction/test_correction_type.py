# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Raw and Processed stock corrections with real items and production configurations.

Uses ``unittest.TestCase`` for the reason given in ``test_ury_department_stock_entry``.
Everything is rolled back.
"""

import unittest
from unittest.mock import patch

import frappe
from frappe.utils import today

from ury.ury.api.ury_department_stock_entry import list_stock_corrections
from ury.ury.doctype.stock_correction import stock_correction
from ury.ury.hooks.ury_pos_closing_entry import process_stock_correction

ITEMS = {
	"ZZ-TYPE-PRE": "PRE_PRODUCED",
	"ZZ-TYPE-MTO": "MADE_TO_ORDER",
	"ZZ-TYPE-RETAIL": "DIRECT_RETAIL",
	"ZZ-TYPE-BUNDLE": "BUNDLE",
	"ZZ-TYPE-FLOUR": None,
}
PROCESSED = {"ZZ-TYPE-PRE", "ZZ-TYPE-MTO"}


class TestCorrectionType(unittest.TestCase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		frappe.set_user("Administrator")
		self.company = frappe.get_all(
			"Company", filters={"stock_adjustment_account": ["is", "set"]}, pluck="name", limit=1
		)[0]
		self.branch = self._branch("ZZ Type Branch")
		self.warehouse = self._insert("Warehouse", warehouse_name="ZZ Type Stock", company=self.company)
		item_group = frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0]
		for item, policy in ITEMS.items():
			self._insert(
				"Item", item_code=item, item_name=item, item_group=item_group, stock_uom="Kg", is_stock_item=1
			)
			if policy:
				self._configure(item, policy)

	def _insert(self, doctype, **values):
		doc = frappe.get_doc({"doctype": doctype, **values})
		return doc.insert(ignore_permissions=True, ignore_mandatory=True).name

	def _branch(self, name):
		return self._insert("Branch", branch=name, company=self.company)

	def _configure(self, item, policy, branch=None, active=1):
		doc = frappe.get_doc(
			{
				"doctype": "URY Item Production Configuration",
				"item": item,
				"branch": branch or self.branch,
				"production_policy": policy,
				"active": active,
			}
		)
		# The recipe and bundle a policy needs do not matter here.
		doc.flags.ignore_validate = True
		doc.insert(ignore_permissions=True, ignore_mandatory=True)

	def _correction(self, item, correction_type=None, posting_time="10:00:00"):
		return frappe.get_doc(
			{
				"doctype": "Stock Correction",
				"company": self.company,
				"branch": self.branch,
				"correction_type": correction_type,
				"posting_date": today(),
				"posting_time": posting_time,
				"edit_posting_date": 1,
				"items": [{"item_code": item, "warehouse": self.warehouse, "qty": 2, "valuation_rate": 10}],
			}
		)

	def _pick(self, correction_type, branch=None):
		rows = stock_correction.correction_item_query(
			"Item", "ZZ-TYPE", "name", 0, 20, {"correction_type": correction_type, "branch": branch or self.branch}
		)
		return {row[0] for row in rows}

	def test_only_prepared_items_are_processed(self):
		self.assertEqual(set(stock_correction.get_processed_items(self.branch)), PROCESSED)

	def test_inactive_and_other_branch_configurations_do_not_count(self):
		other_branch = self._branch("ZZ Type Other Branch")
		self._configure("ZZ-TYPE-FLOUR", "PRE_PRODUCED", branch=other_branch, active=0)
		self._configure("ZZ-TYPE-RETAIL", "PRE_PRODUCED", branch=other_branch)
		self.assertEqual(stock_correction.get_processed_items(other_branch), ["ZZ-TYPE-RETAIL"])
		self.assertEqual(set(stock_correction.get_processed_items(self.branch)), PROCESSED)

	def test_picker_offers_items_of_the_type(self):
		self.assertEqual(self._pick("Processed"), PROCESSED)
		self.assertEqual(self._pick("Raw"), set(ITEMS) - PROCESSED)
		self.assertEqual(self._pick(""), set(ITEMS))

	def test_picker_for_a_branch_without_configurations(self):
		branch = self._branch("ZZ Type Empty Branch")
		self.assertEqual(self._pick("Processed", branch), set())
		self.assertEqual(self._pick("Raw", branch), set(ITEMS))

	def test_rows_of_the_type_are_saved(self):
		self._correction("ZZ-TYPE-PRE", "Processed").insert()
		self._correction("ZZ-TYPE-RETAIL", "Raw").insert()

	def test_rows_of_the_other_type_are_refused(self):
		for item, correction_type in (("ZZ-TYPE-FLOUR", "Processed"), ("ZZ-TYPE-PRE", "Raw")):
			with self.subTest(correction_type), self.assertRaisesRegex(frappe.ValidationError, item):
				self._correction(item, correction_type).insert()

	def test_untyped_correction_takes_any_item(self):
		doc = self._correction("ZZ-TYPE-FLOUR")
		doc.append("items", {"item_code": "ZZ-TYPE-PRE", "warehouse": self.warehouse, "qty": 1, "valuation_rate": 5})
		doc.insert()

	def test_amended_correction_keeps_the_type(self):
		self.assertEqual(frappe.copy_doc(self._correction("ZZ-TYPE-PRE", "Processed")).correction_type, "Processed")

	def test_failed_submit_at_pos_closing_is_recorded(self):
		doc = self._correction("ZZ-TYPE-MTO", "Processed").insert()
		frappe.db.set_value(
			"URY Item Production Configuration", {"item": "ZZ-TYPE-MTO", "branch": self.branch}, "active", 0
		)
		with patch.object(frappe.db, "commit"), patch.object(frappe.db, "rollback"):
			process_stock_correction("ZZ-CLOSING", doc.name, None, today())
		doc.reload()
		self.assertEqual((doc.docstatus, doc.status), (0, "Failed"))
		self.assertEqual(
			doc.error, "These items do not belong to a Processed correction:\nRow #1: ZZ-TYPE-MTO"
		)

	def test_dashboard_list_includes_the_type(self):
		name = self._correction("ZZ-TYPE-PRE", "Processed").insert().name
		self.assertEqual(
			[(row.name, row.correction_type) for row in list_stock_corrections(self.branch)], [(name, "Processed")]
		)

	def test_report_filters_by_type_and_shows_the_latest(self):
		self._correction("ZZ-TYPE-FLOUR", posting_time="08:00:00").insert().submit()
		self._correction("ZZ-TYPE-FLOUR", "Raw", posting_time="09:00:00").insert().submit()
		self._correction("ZZ-TYPE-PRE", "Processed").insert().submit()
		self.assertEqual(self._report(""), {"ZZ-TYPE-FLOUR": "Raw", "ZZ-TYPE-PRE": "Processed"})
		self.assertEqual(self._report("Raw"), {"ZZ-TYPE-FLOUR": "Raw"})
		self.assertEqual(self._report("Processed"), {"ZZ-TYPE-PRE": "Processed"})

	def _report(self, correction_type):
		filters = {"date": today(), "branch": self.branch, "warehouse": self.warehouse}
		if correction_type:
			filters["correction_type"] = correction_type
		columns, rows = frappe.get_doc("Report", "Stock Correction Report").execute_query_report(filters)
		type_index = [column.split(":")[0] for column in columns].index("Correction Type")
		return {row[0]: row[type_index] for row in rows}
