import unittest
from types import SimpleNamespace
from unittest.mock import patch

from ury.patches.v3_55 import copy_grillax_cash_discount_fields as patch_module


def _db(columns, existing_fields=()):
	return SimpleNamespace(
		has_column=lambda doctype, column: (doctype, column) in columns,
		exists=lambda doctype, name: name in existing_fields,
	)


ALL_COLUMNS = {
	("POS Profile", "custom_cash_discount_account"),
	("POS Profile", "cash_discount_account"),
	("Sales Invoice", "custom_cash_discount_journal_entry"),
	("Sales Invoice", "cash_discount_journal_entry"),
}


class TestCopyGrillaxCashDiscountFields(unittest.TestCase):
	def _execute(self, db):
		with patch.object(patch_module.frappe, "db", new=db), patch.object(
			patch_module, "create_custom_field"
		) as create_field, patch.object(patch_module, "copy_query") as copy_query:
			patch_module.execute()
		return create_field, copy_query

	def test_does_nothing_on_a_site_that_never_had_grillax(self):
		_create_field, copy_query = self._execute(
			_db(columns={("POS Profile", "cash_discount_account"), ("Sales Invoice", "cash_discount_journal_entry")})
		)
		copy_query.assert_not_called()

	def test_copies_account_and_journal_entry_links_into_the_ury_fields(self):
		_create_field, copy_query = self._execute(
			_db(columns=ALL_COLUMNS, existing_fields={
				"POS Profile-cash_discount_account", "Sales Invoice-cash_discount_journal_entry"})
		)
		self.assertEqual(
			[c.args for c in copy_query.call_args_list],
			[
				("POS Profile", "custom_cash_discount_account", "cash_discount_account", "Account"),
				("Sales Invoice", "custom_cash_discount_journal_entry", "cash_discount_journal_entry", "Journal Entry"),
			],
		)
		self.assertEqual(copy_query.return_value.run.call_count, 2)

	def test_creates_the_ury_field_first_when_fixtures_have_not_synced_yet(self):
		create_field, _copy_query = self._execute(_db(columns=ALL_COLUMNS))
		created = [(c.args[0], c.args[1]["fieldname"]) for c in create_field.call_args_list]
		self.assertIn(("POS Profile", "cash_discount_account"), created)
		self.assertIn(("Sales Invoice", "cash_discount_journal_entry"), created)

	def test_skips_a_field_whose_column_still_does_not_exist(self):
		_create_field, copy_query = self._execute(_db(columns={("POS Profile", "custom_cash_discount_account")}))
		copy_query.assert_not_called()

	def test_copy_query_fills_only_empty_fields_from_records_that_still_exist(self):
		sql = patch_module.copy_query(
			"Sales Invoice", "custom_cash_discount_journal_entry", "cash_discount_journal_entry", "Journal Entry"
		).get_sql()
		self.assertIn("UPDATE `tabSales Invoice` SET `cash_discount_journal_entry`=`custom_cash_discount_journal_entry`", sql)
		self.assertIn("IFNULL(`cash_discount_journal_entry`,'')=''", sql)
		self.assertIn("IFNULL(`custom_cash_discount_journal_entry`,'')<>''", sql)
		self.assertIn("IN (SELECT `name` FROM `tabJournal Entry`)", sql)
