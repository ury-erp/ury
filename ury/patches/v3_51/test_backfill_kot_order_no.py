import unittest

import frappe

from ury.patches.v3_51 import backfill_kot_order_no as patch_module


class TestBackfillKotOrderNo(unittest.TestCase):
	"""Rows are inserted without validation and rolled back after each test.

	Plain `unittest.TestCase`: `FrappeTestCase` preloads ERPNext test records,
	which fails on sites with an existing fiscal year.
	"""

	def setUp(self):
		frappe.db.savepoint("test_backfill_kot_order_no")

	def tearDown(self):
		frappe.db.rollback(save_point="test_backfill_kot_order_no")

	def _invoice(self, name, order_number):
		frappe.get_doc(
			{"doctype": "POS Invoice", "name": name, "custom_ury_order_number": order_number}
		).db_insert()

	def _kot(self, name, invoice, order_no=None):
		frappe.get_doc(
			{"doctype": "URY KOT", "name": name, "invoice": invoice, "order_no": order_no}
		).db_insert()

	def test_fills_empty_order_no_only(self):
		self._invoice("TEST-BKO-INV-1", "7")
		self._invoice("TEST-BKO-INV-2", None)
		self._kot("TEST-BKO-KOT-1", "TEST-BKO-INV-1")
		self._kot("TEST-BKO-KOT-2", "TEST-BKO-INV-1", "")
		self._kot("TEST-BKO-KOT-3", "TEST-BKO-INV-1", "99")
		self._kot("TEST-BKO-KOT-4", "TEST-BKO-INV-2")

		patch_module.execute()
		patch_module.execute()

		order_no = lambda kot: frappe.db.get_value("URY KOT", kot, "order_no")
		self.assertEqual(order_no("TEST-BKO-KOT-1"), "7")
		self.assertEqual(order_no("TEST-BKO-KOT-2"), "7")
		self.assertEqual(order_no("TEST-BKO-KOT-3"), "99")
		self.assertFalse(order_no("TEST-BKO-KOT-4"))
