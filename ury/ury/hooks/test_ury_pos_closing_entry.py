"""Tests for `populate_pos_transactions` (item-4-cashier-owner-regression).

Mock-based unit tests, matching the established pattern in this package
(`test_ury_pos_closing_reconciliation.py`): the behaviour under test is the
selection/filter control flow, not ERPNext's invoice/closing-entry
machinery.

Pinned here:

  1. An invoice whose owner == doc.user is included.
  2. An invoice whose owner != doc.user (even if some other field, like a
     multi-cashier profile's `cashier`, equals doc.user) is excluded --
     and this must not raise/hard-fail, since core's `get_all` filter now
     enforces owner == doc.user at the query level, so such a row is never
     even returned to iterate over.
  3. An already-consolidated invoice is excluded.
  4. An invoice outside the period window is excluded.
"""

import unittest
from datetime import date, datetime, time
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.hooks.ury_pos_closing_entry import (
	enqueue_stock_corrections,
	get_last_sale_datetime,
	populate_pos_transactions,
	process_stock_correction,
)

MODULE = "ury.ury.hooks.ury_pos_closing_entry"


class _FakeClosingEntry(frappe._dict):
	"""frappe._dict plus the `append`/`get` behaviour real Documents give
	child tables, since `populate_pos_transactions` calls `doc.append(...)`
	directly on the closing entry."""

	def append(self, fieldname, value):
		self.setdefault(fieldname, [])
		self[fieldname].append(value)
		return value


def _closing_entry(user="cashier@ury.test", pos_profile="Profile-1"):
	return _FakeClosingEntry(
		{
			"name": "POS-CLO-1",
			"user": user,
			"pos_profile": pos_profile,
			"period_start_date": "2026-09-01 00:00:00",
			"period_end_date": "2026-09-01 23:59:59",
			"pos_transactions": [],
		}
	)


def _invoice(name, owner, posting_date="2026-09-01", posting_time="12:00:00", consolidated_invoice=None):
	return frappe._dict(
		{
			"name": name,
			"owner": owner,
			"posting_date": posting_date,
			"posting_time": posting_time,
			"customer": "Customer-1",
			"grand_total": 100,
			"net_total": 100,
			"total_qty": 1,
			"consolidated_invoice": consolidated_invoice,
		}
	)


class TestPopulatePosTransactions(FrappeTestCase):
	def _run(self, doc, get_all_return):
		with patch(f"{MODULE}.frappe.get_all", return_value=get_all_return) as get_all:
			populate_pos_transactions(doc, "validate")
		return get_all

	# -- 1. owner == doc.user is included --------------------------------

	def test_invoice_with_matching_owner_is_included(self):
		doc = _closing_entry(user="cashier@ury.test")
		get_all = self._run(doc, [_invoice("POSINV-1", owner="cashier@ury.test")])

		# Selection filter itself now guarantees owner == doc.user.
		_, kwargs = get_all.call_args
		self.assertEqual(kwargs["filters"]["owner"], "cashier@ury.test")
		self.assertNotIn("cashier", kwargs["filters"])

		self.assertEqual(len(doc.pos_transactions), 1)
		self.assertEqual(doc.pos_transactions[0]["pos_invoice"], "POSINV-1")

	# -- 2. owner != doc.user is excluded, without raising ---------------

	def test_invoice_with_different_owner_is_excluded_not_raised(self):
		"""Simulates the regression: an invoice whose custom `cashier` field
		equals doc.user but whose real `owner` (creator) does not. Because
		selection is now by `owner` at the frappe.get_all() level, such a
		row is simply never returned -- so the mocked get_all here returns
		no matching invoice, and the function must complete cleanly with an
		empty pos_transactions (no exception, no dropped-row logging)."""
		doc = _closing_entry(user="closer@ury.test")
		self._run(doc, [])  # owner filter excludes the waiter's invoice upstream

		self.assertEqual(doc.pos_transactions, [])

	def test_populate_never_raises_for_mismatched_ownership(self):
		doc = _closing_entry(user="closer@ury.test")
		try:
			self._run(doc, [])
		except Exception as exc:  # pragma: no cover - defensive
			self.fail(f"populate_pos_transactions raised unexpectedly: {exc}")

	# -- 3. already-consolidated invoice is excluded ----------------------

	def test_already_consolidated_invoice_is_excluded(self):
		doc = _closing_entry(user="cashier@ury.test")
		self._run(
			doc,
			[_invoice("POSINV-2", owner="cashier@ury.test", consolidated_invoice="SINV-1")],
		)
		self.assertEqual(doc.pos_transactions, [])

	# -- 4. invoice outside the period window is excluded ------------------

	def test_invoice_outside_period_window_is_excluded(self):
		doc = _closing_entry(user="cashier@ury.test")
		doc.period_start_date = "2026-09-01 00:00:00"
		doc.period_end_date = "2026-09-01 23:59:59"
		self._run(
			doc,
			[
				_invoice(
					"POSINV-3",
					owner="cashier@ury.test",
					posting_date="2026-09-02",
					posting_time="09:00:00",
				)
			],
		)
		self.assertEqual(doc.pos_transactions, [])

	# -- pos_transactions already populated: never overwritten ------------

	def test_existing_pos_transactions_is_not_overwritten(self):
		doc = _closing_entry(user="cashier@ury.test")
		doc.pos_transactions = [{"pos_invoice": "PRESET-1"}]
		with patch(f"{MODULE}.frappe.get_all") as get_all:
			populate_pos_transactions(doc, "validate")
		self.assertEqual(get_all.call_count, 0)
		self.assertEqual(doc.pos_transactions, [{"pos_invoice": "PRESET-1"}])


class TestWastageClosingCheck(unittest.TestCase):
	"""validate_ported_checks() requires a submitted URY Wastage whose datetime
	falls inside the closing period, regardless of its posting date/time.

	The module-level ``frappe`` reference is replaced with a mock so the check
	runs without a bound site or database."""

	def _profile(self):
		return frappe._dict(
			branch="Branch A",
			warehouse="WH-1",
			validate_stock_correction=0,
			validate_daily_p_and_l=0,
			validate_attendance=0,
			validate_wastage=1,
		)

	def _doc(self):
		return frappe._dict(
			pos_profile="Profile-1",
			period_start_date="2026-10-23 00:00:00",
			period_end_date="2026-10-23 23:59:59",
		)

	def test_passes_when_wastage_datetime_in_period(self):
		from unittest.mock import MagicMock
		from ury.ury.hooks.ury_pos_closing_entry import validate_ported_checks

		fake_frappe = MagicMock()
		fake_frappe.get_doc.return_value = self._profile()
		fake_frappe.db.sql.return_value = [{"name": "WSTG-00001"}]
		with patch(f"{MODULE}.frappe", fake_frappe):
			validate_ported_checks(self._doc(), "before_submit")

		fake_frappe.throw.assert_not_called()
		query = fake_frappe.db.sql.call_args[0][0]
		self.assertIn("`datetime`", query)
		self.assertNotIn("TIMESTAMP(posting_date", query)

	def test_blocks_when_no_wastage_datetime_in_period(self):
		from unittest.mock import MagicMock
		from ury.ury.hooks.ury_pos_closing_entry import validate_ported_checks

		fake_frappe = MagicMock()
		fake_frappe.get_doc.return_value = self._profile()
		fake_frappe.db.sql.return_value = []
		with patch(f"{MODULE}.frappe", fake_frappe):
			validate_ported_checks(self._doc(), "before_submit")

		fake_frappe.throw.assert_called_once()
		self.assertIn("Wastage: No recording for today", fake_frappe.throw.call_args[0][0])


class TestStockCorrectionPostingTime(unittest.TestCase):
	"""The count is made after the sales, so its correction must be posted after them."""

	def post(self, last_sale, wastage_time="23:00:00"):
		"""Post a correction of a shift opened on 23 December; return its posting time."""
		correction = MagicMock()
		fake_frappe = MagicMock()
		fake_frappe.db.get_value.side_effect = [wastage_time, None]
		fake_frappe.get_doc.return_value = correction
		with (
			patch(f"{MODULE}.frappe", fake_frappe),
			patch(f"{MODULE}.get_last_sale_datetime", return_value=last_sale),
		):
			process_stock_correction("CLOSING-1", "CORRECTION-1", "Profile-1", "2026-12-23 17:00:00")
		correction.submit.assert_called_once()
		return datetime.combine(correction.posting_date, correction.posting_time)

	def test_posted_with_the_last_sale_when_the_shift_closes_after_midnight(self):
		last_sale = datetime(2026, 12, 24, 0, 30)
		self.assertEqual(self.post(last_sale), last_sale)

	def test_posted_with_the_last_sale_when_wastage_time_is_earlier_that_day(self):
		last_sale = datetime(2026, 12, 23, 22, 0)
		self.assertEqual(self.post(last_sale, wastage_time="08:00:00"), last_sale)

	def test_keeps_the_configured_time_when_it_is_after_the_last_sale(self):
		self.assertEqual(self.post(datetime(2026, 12, 23, 22, 0)), datetime(2026, 12, 23, 23, 10))

	def test_keeps_the_configured_time_for_a_shift_without_sales(self):
		self.assertEqual(self.post(None), datetime(2026, 12, 23, 23, 10))


class TestLastSaleDatetime(unittest.TestCase):
	def last_sale(self, merge_logs, invoices):
		with patch(f"{MODULE}.frappe.get_all", side_effect=[merge_logs, invoices]):
			return get_last_sale_datetime("CLOSING-1")

	def row(self, day, hour, **links):
		links = {"consolidated_invoice": None, "consolidated_credit_note": None, **links}
		return frappe._dict(posting_date=date(2026, 12, day), posting_time=time(hour), **links)

	def test_uses_the_latest_invoice_and_not_the_time_of_its_log(self):
		logs = [self.row(24, 9, consolidated_invoice="SI-1"), self.row(24, 9, consolidated_invoice="SI-2")]
		invoices = [self.row(22, 23), self.row(23, 23)]
		self.assertEqual(self.last_sale(logs, invoices), datetime(2026, 12, 23, 23))

	def test_uses_the_log_when_it_has_only_returns(self):
		self.assertEqual(self.last_sale([self.row(24, 1)], []), datetime(2026, 12, 24, 1))

	def test_none_without_sales(self):
		self.assertIsNone(self.last_sale([], []))


class TestStockCorrectionWaitsForSales(unittest.TestCase):
	"""With 10 or more bills ERPNext creates the sales in a background job and
	sets the closing's status to Submitted when it is done."""

	def closing(self, status="Submitted", docstatus=1, status_changed=True):
		doc = MagicMock(docstatus=docstatus, status=status, flags=frappe._dict())
		doc.has_value_changed.return_value = status_changed
		doc.get.return_value = [
			frappe._dict(stock_correction="CORRECTION-1"),
			frappe._dict(stock_correction="CORRECTION-2"),
		]
		return doc

	def enqueued(self, doc, times=1, enabled=1):
		with (
			patch(f"{MODULE}.frappe.db", MagicMock(get_value=MagicMock(return_value=enabled))),
			patch(f"{MODULE}.frappe.enqueue") as enqueue,
		):
			for _run in range(times):
				enqueue_stock_corrections(doc)
		return [call.kwargs["stock_correction_name"] for call in enqueue.call_args_list]

	def test_posts_every_correction_once_when_the_sales_are_in(self):
		self.assertEqual(self.enqueued(self.closing(), times=3), ["CORRECTION-1", "CORRECTION-2"])

	def test_waits_while_the_sales_are_queued_or_failed(self):
		self.assertEqual(self.enqueued(self.closing(status="Queued")), [])
		self.assertEqual(self.enqueued(self.closing(status="Failed")), [])

	def test_later_changes_to_the_closing_do_not_post_again(self):
		self.assertEqual(self.enqueued(self.closing(status_changed=False)), [])

	def test_nothing_when_cancelled_or_switched_off(self):
		self.assertEqual(self.enqueued(self.closing(docstatus=2)), [])
		self.assertEqual(self.enqueued(self.closing(), enabled=0), [])
