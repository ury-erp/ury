# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Tests for ``ury.ury.utils.branch_settings``.

``BranchMenuPrecedenceTest`` and ``BranchSeriesPrefixTest`` mock the two DB
reads at the helper boundary, so they run before the Branch custom fields
exist on a site. ``BranchSettingsDBTest`` uses real records and is skipped
until the "Restaurant Details" fields are migrated. Uses
``unittest.TestCase`` (see ``test_department_scope.py`` for why); records are
created inside the test transaction and rolled back by the runner.
"""

import unittest
from unittest.mock import patch

import frappe

from ury.ury.utils import branch_settings
from ury.ury.utils.branch_settings import (
	get_branch_menu,
	get_branch_order_type_menu,
	get_branch_room_menu,
	get_branch_series_prefix,
	get_branch_settings,
)

MODULE = "ury.ury.utils.branch_settings"


def _settings(**overrides):
	base = {
		"company": "Test Co",
		"custom_invoice_series_prefix": "INV-",
		"custom_aggregator_series_prefix": None,
		"custom_active_menu": "Default Menu",
		"custom_default_tax_template": None,
		"custom_default_room": None,
		"custom_room_wise_menu": 0,
		"custom_order_type_wise_menu": 0,
	}
	base.update(overrides)
	return frappe._dict(base)


class BranchMenuPrecedenceTest(unittest.TestCase):
	def _menu(self, settings, child_menu=None, **kwargs):
		with (
			patch(f"{MODULE}.get_branch_settings", return_value=settings),
			patch(f"{MODULE}._get_child_menu", return_value=child_menu) as child,
		):
			return get_branch_menu("B1", **kwargs), child

	def test_default_menu_without_room_or_order_type(self):
		menu, child = self._menu(_settings())
		self.assertEqual(menu, "Default Menu")
		child.assert_not_called()

	def test_room_wise_menu_hit(self):
		menu, child = self._menu(_settings(custom_room_wise_menu=1), "Room Menu", room="AC")
		self.assertEqual(menu, "Room Menu")
		child.assert_called_once_with("B1", "Menu for Room", "custom_menu_for_room", {"room": "AC"})

	def test_room_wise_menu_miss_falls_back_to_default(self):
		menu, _ = self._menu(_settings(custom_room_wise_menu=1), None, room="AC")
		self.assertEqual(menu, "Default Menu")

	def test_room_given_but_room_wise_off_uses_default(self):
		menu, child = self._menu(_settings(), "Room Menu", room="AC")
		self.assertEqual(menu, "Default Menu")
		child.assert_not_called()

	def test_room_takes_precedence_over_order_type(self):
		menu, child = self._menu(
			_settings(custom_room_wise_menu=1, custom_order_type_wise_menu=1),
			"Room Menu",
			room="AC",
			order_type="Take Away",
			cashier=True,
		)
		self.assertEqual(menu, "Room Menu")
		self.assertEqual(child.call_args.args[1], "Menu for Room")

	def test_order_type_menu_hit_for_cashier(self):
		menu, child = self._menu(
			_settings(custom_order_type_wise_menu=1), "TA Menu", order_type="Take Away", cashier=True
		)
		self.assertEqual(menu, "TA Menu")
		child.assert_called_once_with(
			"B1", "Order Type Menu", "custom_order_type_menu", {"order_type": "Take Away"}
		)

	def test_order_type_menu_miss_falls_back_to_default(self):
		menu, _ = self._menu(
			_settings(custom_order_type_wise_menu=1), None, order_type="Delivery", cashier=True
		)
		self.assertEqual(menu, "Default Menu")

	def test_order_type_ignored_for_non_cashier(self):
		menu, child = self._menu(
			_settings(custom_order_type_wise_menu=1), "TA Menu", order_type="Take Away", cashier=False
		)
		self.assertEqual(menu, "Default Menu")
		child.assert_not_called()

	def test_nothing_configured_returns_none(self):
		menu, _ = self._menu(_settings(custom_active_menu=None))
		self.assertIsNone(menu)

	def test_unknown_branch_returns_none(self):
		menu, _ = self._menu(frappe._dict())
		self.assertIsNone(menu)


class BranchRawRowMenuTest(unittest.TestCase):
	def test_room_row_ignores_switch_and_has_no_fallback(self):
		with patch(f"{MODULE}._get_child_menu", return_value=None) as child:
			self.assertIsNone(get_branch_room_menu("B1", "AC"))
		child.assert_called_once_with("B1", "Menu for Room", "custom_menu_for_room", {"room": "AC"})

	def test_order_type_row(self):
		with patch(f"{MODULE}._get_child_menu", return_value="TA") as child:
			self.assertEqual(get_branch_order_type_menu("B1", "Take Away"), "TA")
		child.assert_called_once_with(
			"B1", "Order Type Menu", "custom_order_type_menu", {"order_type": "Take Away"}
		)

	def test_missing_inputs_return_none_without_query(self):
		with patch(f"{MODULE}._get_child_menu") as child:
			self.assertIsNone(get_branch_room_menu(None, "AC"))
			self.assertIsNone(get_branch_room_menu("B1", None))
			self.assertIsNone(get_branch_order_type_menu("B1", None))
		child.assert_not_called()


class BranchSeriesPrefixTest(unittest.TestCase):
	def _prefix(self, settings, **kwargs):
		with patch(f"{MODULE}.get_branch_settings", return_value=settings):
			return get_branch_series_prefix("B1", **kwargs)

	def test_invoice_prefix(self):
		self.assertEqual(self._prefix(_settings()), "INV-")

	def test_aggregator_prefix_when_set(self):
		self.assertEqual(
			self._prefix(_settings(custom_aggregator_series_prefix="AGG-"), aggregator=True), "AGG-"
		)

	def test_aggregator_falls_back_to_invoice_prefix(self):
		self.assertEqual(self._prefix(_settings(), aggregator=True), "INV-")

	def test_aggregator_prefix_not_used_for_normal_orders(self):
		self.assertEqual(self._prefix(_settings(custom_aggregator_series_prefix="AGG-")), "INV-")

	def test_no_prefix_returns_none(self):
		self.assertIsNone(self._prefix(_settings(custom_invoice_series_prefix=None)))
		self.assertIsNone(self._prefix(frappe._dict()))


def _branch_fields_migrated():
	meta = frappe.get_meta("Branch")
	return all(
		meta.has_field(f)
		for f in (*branch_settings.BRANCH_SETTING_FIELDS, "custom_menu_for_room", "custom_order_type_menu")
	)


class BranchSettingsDBTest(unittest.TestCase):
	"""Real records; skipped until WP1 fields are migrated on the site."""

	@classmethod
	def setUpClass(cls):
		if not _branch_fields_migrated():
			raise unittest.SkipTest("Branch Restaurant Details fields not migrated on this site")

	def setUp(self):
		from ury.ury.tests.factories import make_branch

		self.branch = make_branch(branch="ZZ Branch Settings Test").name
		self.menus = frappe.get_all("URY Menu", pluck="name", limit=2)
		if len(self.menus) < 2:
			self.skipTest("needs at least two URY Menu records")
		self.room = frappe.db.get_value("URY Room", {}, "name")
		frappe.db.set_value(
			"Branch",
			self.branch,
			{
				"custom_active_menu": self.menus[0],
				"custom_invoice_series_prefix": "ZZINV-",
				"custom_aggregator_series_prefix": "ZZAGG-",
				"custom_room_wise_menu": 1,
				"custom_order_type_wise_menu": 1,
			},
		)
		for parentfield, doctype, row in (
			("custom_menu_for_room", "Menu for Room", {"room": self.room}),
			("custom_order_type_menu", "Order Type Menu", {"order_type": "Take Away"}),
		):
			if doctype == "Menu for Room" and not self.room:
				continue
			frappe.get_doc(
				{
					"doctype": doctype,
					"parenttype": "Branch",
					"parentfield": parentfield,
					"parent": self.branch,
					"idx": 1,
					"menu": self.menus[1],
					**row,
				}
			).db_insert()

	def test_settings_read(self):
		s = get_branch_settings(self.branch)
		self.assertEqual(s.custom_active_menu, self.menus[0])
		self.assertEqual(s.custom_invoice_series_prefix, "ZZINV-")

	def test_menu_resolution_against_db(self):
		self.assertEqual(get_branch_menu(self.branch), self.menus[0])
		self.assertEqual(
			get_branch_menu(self.branch, order_type="Take Away", cashier=True), self.menus[1]
		)
		self.assertEqual(get_branch_menu(self.branch, order_type="Delivery", cashier=True), self.menus[0])
		if self.room:
			self.assertEqual(get_branch_menu(self.branch, room=self.room), self.menus[1])

	def test_child_rows_of_other_parenttype_ignored(self):
		frappe.get_doc(
			{
				"doctype": "Order Type Menu",
				"parenttype": "URY Restaurant",
				"parentfield": "order_type_menu",
				"parent": self.branch,  # same name, different parenttype
				"idx": 9,
				"order_type": "Phone In",
				"menu": self.menus[1],
			}
		).db_insert()
		self.assertEqual(get_branch_menu(self.branch, order_type="Phone In", cashier=True), self.menus[0])

	def test_series_prefix_against_db(self):
		self.assertEqual(get_branch_series_prefix(self.branch), "ZZINV-")
		self.assertEqual(get_branch_series_prefix(self.branch, aggregator=True), "ZZAGG-")
