"""A consolidated Sales Invoice is posted on the sale date, one per sale day.

Mock-based, no database writes.
"""

import unittest
from datetime import date, time
from unittest.mock import patch

import frappe

from ury.ury.class_overrides.pos_invoice_merge_log import CustomPOSInvoiceMergeLog

MODULE = "ury.ury.class_overrides.pos_invoice_merge_log"
CLOSING_DAY = date(2026, 12, 23)
SALE_DAY = date(2026, 12, 22)


def make_log(sales, configured=(None, None)):
	log = CustomPOSInvoiceMergeLog({"doctype": "POS Invoice Merge Log", "customer": "Walk In"})
	log.posting_date = CLOSING_DAY
	log.posting_time = time(0, 30)
	for name in sales:
		log.append("pos_invoices", {"pos_invoice": name, "customer": "Walk In"})
	log.get_sales_closing_time_and_date = lambda: configured
	return log


class TestPostingDate(unittest.TestCase):
	def posting(self, sale_day, configured=(None, None)):
		return make_log([], configured).get_posting_date_and_time(frappe._dict(posting_date=sale_day))

	def test_earlier_day_is_posted_at_its_end(self):
		self.assertEqual(self.posting(SALE_DAY), (SALE_DAY, time(23, 59, 59)))

	def test_closing_day_keeps_the_closing_time(self):
		self.assertEqual(self.posting(CLOSING_DAY), (CLOSING_DAY, time(0, 30)))

	def test_configured_time_and_date_win(self):
		self.assertEqual(self.posting(SALE_DAY, (time(22, 0), None)), (SALE_DAY, time(22, 0)))
		self.assertEqual(
			self.posting(CLOSING_DAY, (None, date(2026, 12, 21))), (date(2026, 12, 21), time(0, 30))
		)


class TestOneLogPerSaleDay(unittest.TestCase):
	def split(self, sales, configured=(None, None)):
		log = make_log(sales, configured)
		submitted = []
		with (
			patch(f"{MODULE}.frappe.get_all", return_value=list(sales.items())),
			patch.object(CustomPOSInvoiceMergeLog, "save"),
			patch.object(
				CustomPOSInvoiceMergeLog,
				"submit",
				autospec=True,
				side_effect=lambda doc: submitted.append([row.pos_invoice for row in doc.pos_invoices]),
			),
		):
			log.move_earlier_days_to_own_logs()
		return submitted, [row.pos_invoice for row in log.pos_invoices]

	def test_earlier_days_are_submitted_oldest_first(self):
		sales = {"C": CLOSING_DAY, "B": SALE_DAY, "A": date(2026, 12, 21), "B2": SALE_DAY}
		self.assertEqual(self.split(sales), ([["A"], ["B", "B2"]], ["C"]))

	def test_one_day_stays_in_one_log(self):
		self.assertEqual(self.split({"A": SALE_DAY, "B": SALE_DAY}), ([], ["A", "B"]))

	def test_opening_date_setting_keeps_one_log(self):
		sales = {"A": SALE_DAY, "B": CLOSING_DAY}
		self.assertEqual(self.split(sales, (None, SALE_DAY)), ([], ["A", "B"]))
