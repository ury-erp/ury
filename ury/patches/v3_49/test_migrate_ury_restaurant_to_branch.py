"""Tests for ury.patches.v3_49.migrate_ury_restaurant_to_branch.

The decision-logic classes use pure data / mocks and run anywhere. The DB
class is skipped until the Branch "Restaurant Details" fields exist on the
site. Uses unittest.TestCase (FrappeTestCase preloads ERPNext records).
"""

import unittest
from unittest.mock import patch

import frappe

from ury.patches.v3_49 import migrate_ury_restaurant_to_branch as mig

MODULE = "ury.patches.v3_49.migrate_ury_restaurant_to_branch"


class FillOnlyEmptyTest(unittest.TestCase):
	def test_copies_into_empty_branch(self):
		restaurant = frappe._dict(
			company="Co", invoice_series_prefix="INV-", active_menu="Menu A", room_wise_menu=1
		)
		updates = mig.get_branch_updates(restaurant, {})
		self.assertEqual(
			updates,
			{
				"company": "Co",
				"custom_invoice_series_prefix": "INV-",
				"custom_active_menu": "Menu A",
				"custom_room_wise_menu": 1,
			},
		)

	def test_existing_branch_values_not_overwritten(self):
		restaurant = frappe._dict(company="Co", invoice_series_prefix="INV-", active_menu="Menu A")
		branch = {"company": "Other", "custom_invoice_series_prefix": "X-", "custom_active_menu": None}
		self.assertEqual(mig.get_branch_updates(restaurant, branch), {"custom_active_menu": "Menu A"})

	def test_empty_restaurant_values_skipped(self):
		restaurant = frappe._dict(company="", invoice_series_prefix=None, room_wise_menu=0)
		self.assertEqual(mig.get_branch_updates(restaurant, {}), {})

	def test_zero_branch_check_is_treated_as_empty(self):
		restaurant = frappe._dict(room_wise_menu=1)
		self.assertEqual(
			mig.get_branch_updates(restaurant, {"custom_room_wise_menu": 0}), {"custom_room_wise_menu": 1}
		)


class ShouldMigrateTest(unittest.TestCase):
	def _check(self, restaurant, seen=None, exists=True):
		with patch(f"{MODULE}._log") as log:
			result = mig.should_migrate(frappe._dict(restaurant), seen or set(), exists)
		return result, log

	def test_valid_restaurant(self):
		result, log = self._check({"name": "R1", "branch": "B1"})
		self.assertTrue(result)
		log.assert_not_called()

	def test_missing_branch_skipped(self):
		result, log = self._check({"name": "R1", "branch": None})
		self.assertFalse(result)
		log.assert_called_once()

	def test_nonexistent_branch_skipped(self):
		result, log = self._check({"name": "R1", "branch": "Gone"}, exists=False)
		self.assertFalse(result)
		log.assert_called_once()

	def test_duplicate_branch_first_wins(self):
		result, log = self._check({"name": "R2", "branch": "B1"}, seen={"B1"})
		self.assertFalse(result)
		log.assert_called_once()


class ExecuteFlowTest(unittest.TestCase):
	"""execute() wiring with every DB boundary mocked."""

	def _run(self, restaurants, existing_branches):
		migrated = []
		with (
			patch(f"{MODULE}._apply_custom_fields"),
			patch(f"{MODULE}._apply_deprecation_properties"),
			patch(f"{MODULE}._clear_caches"),
			patch(f"{MODULE}._log"),
			patch(f"{MODULE}.frappe.db.table_exists", return_value=True),
			patch(f"{MODULE}.frappe.get_all", return_value=restaurants),
			patch(
				f"{MODULE}.frappe.db.exists", side_effect=lambda dt, name: name in existing_branches
			),
			patch(f"{MODULE}._migrate_restaurant", side_effect=lambda r: migrated.append(r.name)),
		):
			mig.execute()
		return migrated

	def test_missing_branch_skipped_without_error(self):
		restaurants = [
			frappe._dict(name="R1", branch=None),
			frappe._dict(name="R2", branch="B1"),
		]
		self.assertEqual(self._run(restaurants, {"B1"}), ["R2"])

	def test_two_restaurants_one_branch_first_wins(self):
		restaurants = [frappe._dict(name="R1", branch="B1"), frappe._dict(name="R2", branch="B1")]
		self.assertEqual(self._run(restaurants, {"B1"}), ["R1"])

	def test_returns_early_without_restaurant_table(self):
		with (
			patch(f"{MODULE}._apply_custom_fields"),
			patch(f"{MODULE}._apply_deprecation_properties"),
			patch(f"{MODULE}._clear_caches") as clear,
			patch(f"{MODULE}.frappe.db.table_exists", return_value=False),
			patch(f"{MODULE}.frappe.get_all") as get_all,
		):
			mig.execute()
		get_all.assert_not_called()
		clear.assert_called_once()


class ChildRowsTest(unittest.TestCase):
	def test_build_child_rows_sequential_idx(self):
		rows = mig.build_child_rows(
			[{"menu": "M1", "room": "R1"}, {"menu": "M2", "room": "R2"}],
			("menu", "room"),
			"B1",
			"custom_menu_for_room",
			"Menu for Room",
		)
		self.assertEqual([r["idx"] for r in rows], [1, 2])
		self.assertEqual(rows[0]["parent"], "B1")
		self.assertEqual(rows[0]["parenttype"], "Branch")
		self.assertEqual(rows[0]["parentfield"], "custom_menu_for_room")
		self.assertEqual(rows[1]["room"], "R2")

	def test_copy_skipped_when_branch_has_rows(self):
		with (
			patch(f"{MODULE}.frappe.db.count", return_value=2),
			patch(f"{MODULE}.frappe.get_all") as get_all,
		):
			mig._copy_child_rows(
				"R1", "B1", "menu_for_room", "custom_menu_for_room", "Menu for Room", ("menu", "room")
			)
		get_all.assert_not_called()

	def test_copy_inserts_when_branch_empty(self):
		source = [frappe._dict(menu="M1", room="Rm")]
		with (
			patch(f"{MODULE}.frappe.db.count", return_value=0),
			patch(f"{MODULE}.frappe.get_all", return_value=source),
			patch(f"{MODULE}.frappe.get_doc") as get_doc,
		):
			mig._copy_child_rows(
				"R1", "B1", "menu_for_room", "custom_menu_for_room", "Menu for Room", ("menu", "room")
			)
		get_doc.return_value.db_insert.assert_called_once()
		self.assertEqual(get_doc.call_args.args[0]["parent"], "B1")


class PosProfileAddressTest(unittest.TestCase):
	def test_address_set_only_when_empty(self):
		profiles = [
			frappe._dict(name="P1", company="C1", company_address=None),
			frappe._dict(name="P2", company="C1", company_address="Existing"),
		]
		restaurant = frappe._dict(name="R1", branch="B1", address="Addr")
		with (
			patch(f"{MODULE}.frappe.get_all", return_value=profiles),
			patch(f"{MODULE}._address_belongs_to_company", return_value=True),
			patch(f"{MODULE}.frappe.db.set_value") as set_value,
		):
			mig._set_pos_profile_address(restaurant)
		set_value.assert_called_once_with(
			"POS Profile", "P1", "company_address", "Addr", update_modified=False
		)

	def test_address_not_linked_to_company_is_logged_not_set(self):
		profiles = [frappe._dict(name="P1", company="C1", company_address=None)]
		restaurant = frappe._dict(name="R1", branch="B1", address="Addr")
		with (
			patch(f"{MODULE}.frappe.get_all", return_value=profiles),
			patch(f"{MODULE}._address_belongs_to_company", return_value=False),
			patch(f"{MODULE}.frappe.db.set_value") as set_value,
			patch(f"{MODULE}._log") as log,
		):
			mig._set_pos_profile_address(restaurant)
		set_value.assert_not_called()
		log.assert_called_once()
		self.assertIn("not linked to company C1", log.call_args.args[0])

	def test_address_belongs_to_company_checks_dynamic_link(self):
		with patch(f"{MODULE}.frappe.db.exists", return_value="DL1") as exists:
			self.assertTrue(mig._address_belongs_to_company("Addr", "C1"))
		exists.assert_called_once_with(
			"Dynamic Link", {"parent": "Addr", "parenttype": "Address", "link_doctype": "Company", "link_name": "C1"}
		)
		self.assertFalse(mig._address_belongs_to_company("Addr", None))

	def test_no_address_is_noop(self):
		with patch(f"{MODULE}.frappe.get_all") as get_all:
			mig._set_pos_profile_address(frappe._dict(name="R1", branch="B1", address=None))
		get_all.assert_not_called()


class MigrationDBTest(unittest.TestCase):
	"""Real records; skipped until the Branch fields are migrated on the site."""

	@classmethod
	def setUpClass(cls):
		if not frappe.get_meta("Branch").has_field("custom_active_menu"):
			raise unittest.SkipTest("Branch Restaurant Details fields not migrated on this site")

	def setUp(self):
		from ury.ury.tests.factories import make_branch

		self.branch = make_branch(branch="ZZ Migration Test Branch").name
		self.menus = frappe.get_all("URY Menu", pluck="name", limit=2)
		if len(self.menus) < 2:
			self.skipTest("needs at least two URY Menu records")

	def test_copy_and_rerun_is_noop(self):
		restaurant = frappe._dict(name="ZZ-R", branch=self.branch, address=None, active_menu=self.menus[0])
		mig._migrate_restaurant(restaurant)
		self.assertEqual(frappe.db.get_value("Branch", self.branch, "custom_active_menu"), self.menus[0])
		# existing value is not overwritten on a second restaurant/run
		restaurant.active_menu = self.menus[1]
		mig._migrate_restaurant(restaurant)
		self.assertEqual(frappe.db.get_value("Branch", self.branch, "custom_active_menu"), self.menus[0])
