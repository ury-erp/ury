import unittest
from unittest.mock import patch

import frappe

from ury.patches.v3_53 import repair_moved_doctype_schema as patch_module


class TestRepairMovedDoctypeSchema(unittest.TestCase):
	"""Plain `unittest.TestCase`: `FrappeTestCase` preloads ERPNext test records,
	which fails on sites with an existing fiscal year."""

	def test_reloads_and_updates_every_moved_doctype(self):
		with patch.object(frappe, "reload_doc") as reload_doc, patch.object(frappe.db, "updatedb") as updatedb:
			patch_module.execute()
		self.assertEqual(
			[c.args[2] for c in reload_doc.call_args_list],
			["ury_production_unit", "ury_report_settings", "ury_kot", "ury_daily_p_and_l"],
		)
		self.assertTrue(all(c.kwargs.get("force") for c in reload_doc.call_args_list))
		self.assertEqual([c.args[0] for c in updatedb.call_args_list], list(patch_module.MOVED_DOCTYPES))

	def test_skips_a_doctype_that_does_not_exist(self):
		real_exists = frappe.db.exists
		with (
			patch.object(frappe.db, "exists", lambda dt, name=None, *a, **k: False if name == "URY KOT" else real_exists(dt, name, *a, **k)),
			patch.object(frappe, "reload_doc") as reload_doc,
			patch.object(frappe.db, "updatedb") as updatedb,
		):
			patch_module.execute()
		self.assertNotIn("URY KOT", [c.args[0] for c in updatedb.call_args_list])
		self.assertEqual(reload_doc.call_count, 3)

	def test_real_run_leaves_table_matching_doctype(self):
		patch_module.execute()
		meta = frappe.get_meta("URY KOT")
		self.assertIn("validation_dedup_key", frappe.db.get_table_columns("URY KOT"))
		self.assertTrue(meta.has_field("validation_dedup_key"))
