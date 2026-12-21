import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from ury.patches.v3_55 import copy_grillax_cash_discount_fields as patch_module


def _db(columns, existing_fields=()):
	return SimpleNamespace(
		has_column=lambda doctype, column: (doctype, column) in columns,
		exists=lambda doctype, name: name in existing_fields,
		sql=MagicMock(),
	)


ALL_COLUMNS = {
	("POS Profile", "custom_cash_discount_account"),
	("POS Profile", "cash_discount_account"),
	("Sales Invoice", "custom_cash_discount_journal_entry"),
	("Sales Invoice", "cash_discount_journal_entry"),
}


class TestCopyGrillaxCashDiscountFields(unittest.TestCase):
	def test_does_nothing_on_a_site_that_never_had_grillax(self):
		db = _db(columns={("POS Profile", "cash_discount_account"), ("Sales Invoice", "cash_discount_journal_entry")})
		with patch.object(patch_module.frappe, "db", new=db):
			patch_module.execute()
		db.sql.assert_not_called()

	def test_copies_account_and_journal_entry_links_into_the_empty_ury_fields(self):
		db = _db(columns=ALL_COLUMNS, existing_fields={
			"POS Profile-cash_discount_account", "Sales Invoice-cash_discount_journal_entry"})
		with patch.object(patch_module.frappe, "db", new=db):
			patch_module.execute()
		self.assertEqual(db.sql.call_count, 2)
		account_sql, je_sql = (call.args[0] for call in db.sql.call_args_list)
		self.assertIn("SET t.`cash_discount_account` = t.`custom_cash_discount_account`", account_sql)
		self.assertIn("IFNULL(t.`cash_discount_account`, '') = ''", account_sql)
		self.assertIn("SET t.`cash_discount_journal_entry` = t.`custom_cash_discount_journal_entry`", je_sql)
		# a link is only copied when the Journal Entry still exists
		self.assertIn("`tabJournal Entry`", je_sql)

	def test_creates_the_ury_field_first_when_fixtures_have_not_synced_yet(self):
		db = _db(columns=ALL_COLUMNS, existing_fields=set())
		with patch.object(patch_module.frappe, "db", new=db), patch.object(
			patch_module, "create_custom_field"
		) as create_field:
			patch_module.execute()
		created = [(c.args[0], c.args[1]["fieldname"]) for c in create_field.call_args_list]
		self.assertIn(("POS Profile", "cash_discount_account"), created)
		self.assertIn(("Sales Invoice", "cash_discount_journal_entry"), created)

	def test_skips_a_field_whose_column_still_does_not_exist(self):
		db = _db(columns={("POS Profile", "custom_cash_discount_account")})
		with patch.object(patch_module.frappe, "db", new=db), patch.object(patch_module, "create_custom_field"):
			patch_module.execute()
		db.sql.assert_not_called()
