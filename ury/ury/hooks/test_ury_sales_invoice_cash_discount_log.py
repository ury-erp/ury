import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from ury.ury.hooks import ury_sales_invoice as hook


def _invoice(**values):
	defaults = {
		"name": "ACC-SINV-1",
		"doctype": "Sales Invoice",
		"company": "T",
		"posting_date": "2026-12-22",
		"customer": "Walk-in",
		"cost_center": "Main - T",
		"is_pos": 1,
		"rounded_total": 166,
		"grand_total": 166,
		"paid_amount": 161,
		"change_amount": 0,
		"outstanding_amount": 5,
		"pos_profile": "URY",
		"debit_to": "Debtors - T",
		"db_set": MagicMock(),
	}
	return SimpleNamespace(**{**defaults, **values})


def _db(account):
	return SimpleNamespace(
		get_value=lambda *args, **kwargs: account,
		savepoint=MagicMock(),
		rollback=MagicMock(),
	)


class TestCashDiscountJournalEntry(unittest.TestCase):
	def _run(self, doc, account):
		with patch.object(hook.frappe, "db", new=_db(account)), patch.object(
			hook.frappe, "log_error"
		) as log_error, patch.object(hook.frappe, "get_doc") as get_doc:
			hook.round_off_journal_entry(doc)
		return log_error, get_doc

	def _journal_lines(self, get_doc):
		get_doc.assert_called_once()
		return {line["account"]: line for line in get_doc.call_args.args[0]["accounts"]}

	def test_books_the_cash_discount_left_outstanding(self):
		log_error, get_doc = self._run(_invoice(), account="Cash Discount - T")
		lines = self._journal_lines(get_doc)
		self.assertEqual(lines["Debtors - T"]["credit_in_account_currency"], 5)
		self.assertEqual(lines["Debtors - T"]["reference_name"], "ACC-SINV-1")
		self.assertEqual(lines["Cash Discount - T"]["debit_in_account_currency"], 5)
		log_error.assert_not_called()

	def test_change_given_back_is_not_booked(self):
		# Bill 160, cash 200, change 40: paid_amount includes the change, nothing is owed.
		doc = _invoice(rounded_total=160, grand_total=160, paid_amount=200, change_amount=40, outstanding_amount=0)
		log_error, get_doc = self._run(doc, account="Cash Discount - T")
		get_doc.assert_not_called()
		log_error.assert_not_called()

	def test_books_a_rounding_overpayment_with_no_change_back(self):
		doc = _invoice(rounded_total=183, grand_total=183.44, paid_amount=183.44, outstanding_amount=-0.44)
		_log_error, get_doc = self._run(doc, account="Cash Discount - T")
		lines = self._journal_lines(get_doc)
		self.assertEqual(lines["Debtors - T"]["debit_in_account_currency"], 0.44)
		self.assertEqual(lines["Cash Discount - T"]["credit_in_account_currency"], 0.44)

	def test_books_the_shortfall_when_rounding_is_disabled(self):
		doc = _invoice(rounded_total=0, grand_total=165.72, paid_amount=160.72, outstanding_amount=5)
		_log_error, get_doc = self._run(doc, account="Cash Discount - T")
		self.assertEqual(self._journal_lines(get_doc)["Debtors - T"]["credit_in_account_currency"], 5)

	def test_logs_when_a_difference_has_no_cash_discount_account_to_go_to(self):
		log_error, get_doc = self._run(_invoice(), account=None)
		get_doc.assert_not_called()
		log_error.assert_called_once()
		self.assertEqual(log_error.call_args.kwargs["reference_name"], "ACC-SINV-1")
		self.assertIn("no Cash Discount Account", log_error.call_args.kwargs["message"])

	def test_logs_when_the_difference_is_more_than_ten_percent(self):
		log_error, get_doc = self._run(
			_invoice(paid_amount=100, outstanding_amount=66), account="Cash Discount - T"
		)
		get_doc.assert_not_called()
		log_error.assert_called_once()
		self.assertIn("10%", log_error.call_args.kwargs["message"])

	def test_stays_quiet_when_there_is_no_difference(self):
		log_error, get_doc = self._run(_invoice(paid_amount=166, outstanding_amount=0), account=None)
		self.assertFalse(log_error.called or get_doc.called)
