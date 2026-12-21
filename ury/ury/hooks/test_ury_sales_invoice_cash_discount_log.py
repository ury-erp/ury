import unittest
from types import SimpleNamespace
from unittest.mock import patch

from ury.ury.hooks import ury_sales_invoice as hook


def _invoice(**values):
	defaults = {
		"name": "ACC-SINV-1",
		"doctype": "Sales Invoice",
		"is_pos": 1,
		"rounded_total": 166,
		"grand_total": 166,
		"paid_amount": 161,
		"pos_profile": "URY",
		"debit_to": "Debtors - T",
	}
	return SimpleNamespace(**{**defaults, **values})


def _db(account):
	return SimpleNamespace(get_value=lambda *args, **kwargs: account)


class TestCashDiscountSkipIsLogged(unittest.TestCase):
	def _run(self, doc, account):
		with patch.object(hook.frappe, "db", new=_db(account)), patch.object(
			hook.frappe, "log_error"
		) as log_error:
			hook.round_off_journal_entry(doc)
		return log_error

	def test_logs_when_a_difference_has_no_cash_discount_account_to_go_to(self):
		log_error = self._run(_invoice(), account=None)
		log_error.assert_called_once()
		self.assertEqual(log_error.call_args.kwargs["reference_name"], "ACC-SINV-1")
		self.assertIn("no Cash Discount Account", log_error.call_args.kwargs["message"])

	def test_logs_when_the_difference_is_more_than_ten_percent(self):
		log_error = self._run(_invoice(paid_amount=100), account="Cash Discount - T")
		log_error.assert_called_once()
		self.assertIn("10%", log_error.call_args.kwargs["message"])

	def test_stays_quiet_when_there_is_no_difference(self):
		self.assertFalse(self._run(_invoice(paid_amount=166), account=None).called)

	def test_stays_quiet_when_rounding_is_disabled(self):
		self.assertFalse(self._run(_invoice(rounded_total=0), account=None).called)
