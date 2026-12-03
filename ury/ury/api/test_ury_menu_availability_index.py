# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# See license.txt

"""Batched component index and the deferred menu availability update job
(tracks/sa-sync-order-performance, Plan v2). Reads site data only."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api import ury_bom_compiler as bc

BC = "ury.ury.api.ury_bom_compiler"


class TestBatchedComponentIndex(FrappeTestCase):
	def _item_sets(self):
		"""(company, items) per branch with active MADE_TO_ORDER items, plus all
		items that have an active BOM per company (covers sub-assembly trees)."""
		sets = []
		for row in frappe.get_all(
			"URY Item Production Configuration",
			filters={"production_policy": "MADE_TO_ORDER", "active": 1},
			fields=["branch", "item"],
		):
			company = frappe.db.get_value("Branch", row.branch, "company") if row.branch else None
			sets.append((company, row.item))
		by_company = {}
		for company, item in sets:
			by_company.setdefault(company, []).append(item)
		for row in frappe.get_all("BOM", filters={"is_active": 1, "docstatus": 1}, fields=["company", "item"]):
			by_company.setdefault(row.company, []).append(row.item)
		return {company: list(dict.fromkeys(items)) for company, items in by_company.items()}

	def test_matches_per_item_index_on_site_data(self):
		item_sets = self._item_sets()
		if not item_sets:
			self.skipTest("no BOM data on this site")
		for company, items in item_sets.items():
			with self.subTest(company=company, items=len(items)):
				expected = bc.compile_shared_component_index(items, company, skip_invalid_items=True)
				self.assertEqual(bc._build_component_index_batched(items, company), expected)

	def test_stop_point_shared_sub_bom_flags_every_root(self):
		lines = {
			"BOM-A": [frappe._dict(parent="BOM-A", item_code="SUB", bom_no="BOM-SUB")],
			"BOM-B": [frappe._dict(parent="BOM-B", item_code="SUB", bom_no="BOM-SUB")],
			"BOM-SUB": [frappe._dict(parent="BOM-SUB", item_code="MASALA", bom_no="BOM-MASALA")],
			"BOM-C": [],
		}

		def get_all(doctype, filters=None, **kwargs):
			if doctype == bc.BOM_ITEM_DOCTYPE:
				return [line for parent in filters["parent"][1] for line in lines.get(parent, [])]
			if doctype == bc.PRODUCTION_CONFIG_DOCTYPE:
				return [item for item in filters["item"][1] if item == "MASALA"]
			return []

		with patch(f"{BC}.frappe.get_all", side_effect=get_all):
			self.assertEqual(bc._roots_with_stop_point(["BOM-A", "BOM-B", "BOM-C"]), {"BOM-A", "BOM-B"})


class TestDeferredMenuAvailabilityJob(FrappeTestCase):
	def test_job_resolves_departments_once_and_dedupes_events(self):
		index = {
			"FLOUR": [{"top_level_item": "MENU-A"}, {"top_level_item": "MENU-B"}],
			"SUGAR": [{"top_level_item": "MENU-A"}],
			"SALT": [],
		}
		groups = [
			{
				"branch": "Branch A",
				"company": "Company A",
				"components": [
					["FLOUR", None, "MENU-A"],
					["FLOUR", None, "MENU-B"],
					["SUGAR", None, "MENU-A"],
					["SALT", None, "MENU-A"],
				],
			}
		]
		with patch(f"{BC}._branch_made_to_order_component_index", return_value=index) as mock_index, patch(
			f"{BC}._departments_by_item", return_value={"MENU-A": "Kitchen", "MENU-B": "Kitchen"}
		) as mock_departments, patch(f"{BC}.frappe.publish_realtime") as publish:
			bc.publish_pending_menu_availability_updates(groups)

		mock_index.assert_called_once_with("Branch A", "Company A")
		mock_departments.assert_called_once()
		payloads = [c.args[1] for c in publish.call_args_list]
		self.assertEqual(
			[(p["component_item"], p["department"], p["affected_items"]) for p in payloads],
			[("FLOUR", "Kitchen", ["MENU-A", "MENU-B"]), ("SUGAR", "Kitchen", ["MENU-A"])],
		)
		self.assertTrue(all(c.args[0] == "menu_availability_update_Branch A" for c in publish.call_args_list))

	def test_departments_by_item_is_one_query(self):
		with patch(
			f"{BC}.frappe.get_all",
			return_value=[frappe._dict(item="MENU-A", department="Kitchen"), frappe._dict(item="MENU-A", department="Bar")],
		) as get_all:
			self.assertEqual(bc._departments_by_item("Branch A", ["MENU-A", "MENU-B", "MENU-A"]), {"MENU-A": "Kitchen"})
		get_all.assert_called_once()
		self.assertEqual(bc._departments_by_item("Branch A", []), {})
