# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# See license.txt

"""Branch-driven invoice naming and price-list resolution (restaurant-to-branch).

Covers the hooks that used to read URY Restaurant and now read the Branch
"Restaurant Details" fields:

  * `ury_pos_invoice.pos_invoice_naming`   (POS Invoice naming series)
  * `ury_sales_invoice.sales_invoice_naming` (Sales Invoice naming series)
  * `ury_pos_invoice.validate_price_list`  (gate + table/aggregator/default paths)

Mock-based classes patch the helpers at the module where they are imported, so
they run on any site. The DB class uses real Branch records and skips until the
Branch custom fields exist (after `bench migrate`).
"""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from ury.ury.hooks import ury_pos_invoice as pos_hook
from ury.ury.hooks import ury_sales_invoice as sales_hook

POS = "ury.ury.hooks.ury_pos_invoice"
SALES = "ury.ury.hooks.ury_sales_invoice"


def _settings(**overrides):
	"""Shape returned by `get_branch_settings`."""
	settings = frappe._dict(
		company="Test Co",
		custom_invoice_series_prefix=None,
		custom_aggregator_series_prefix=None,
		custom_active_menu=None,
		custom_default_tax_template=None,
		custom_default_room=None,
		custom_room_wise_menu=0,
		custom_order_type_wise_menu=0,
	)
	settings.update(overrides)
	return settings


def _pos_doc(**kwargs):
	data = dict(
		pos_profile="Profile A",
		restaurant_table=None,
		order_type="Take Away",
		naming_series="ACC-PSINV-.YYYY.-",
	)
	data.update(kwargs)
	return SimpleNamespace(**data)


class TestPosInvoiceNaming(unittest.TestCase):
	def _run(self, doc, branch="Branch A", prefix=None, profile_exists=True):
		with patch(f"{POS}.frappe.db.exists", return_value=profile_exists), patch(
			f"{POS}.frappe.db.get_value", return_value=branch
		), patch(f"{POS}.get_branch_series_prefix", return_value=prefix) as mock_prefix:
			pos_hook.pos_invoice_naming(doc, "before_insert")
		return mock_prefix

	def test_branch_prefix_sets_naming_series(self):
		doc = _pos_doc()
		mock_prefix = self._run(doc, prefix="BR-INV-")
		self.assertEqual(doc.naming_series, "BR-INV-")
		mock_prefix.assert_called_once_with("Branch A", aggregator=False)

	def test_aggregator_order_requests_aggregator_prefix(self):
		doc = _pos_doc(order_type="Aggregators")
		mock_prefix = self._run(doc, prefix="AGG-")
		self.assertEqual(doc.naming_series, "AGG-")
		mock_prefix.assert_called_once_with("Branch A", aggregator=True)

	def test_no_prefix_leaves_series_untouched(self):
		doc = _pos_doc()
		self._run(doc, prefix=None)
		self.assertEqual(doc.naming_series, "ACC-PSINV-.YYYY.-")

	def test_table_order_keeps_default_series(self):
		doc = _pos_doc(restaurant_table="T1", order_type="Dine In")
		mock_prefix = self._run(doc, prefix="BR-INV-")
		self.assertEqual(doc.naming_series, "ACC-PSINV-.YYYY.-")
		mock_prefix.assert_not_called()

	def test_profile_without_branch_is_untouched(self):
		doc = _pos_doc()
		mock_prefix = self._run(doc, branch=None, prefix="BR-INV-")
		self.assertEqual(doc.naming_series, "ACC-PSINV-.YYYY.-")
		mock_prefix.assert_not_called()

	def test_missing_profile_is_untouched(self):
		doc = _pos_doc()
		mock_prefix = self._run(doc, prefix="BR-INV-", profile_exists=False)
		self.assertEqual(doc.naming_series, "ACC-PSINV-.YYYY.-")
		mock_prefix.assert_not_called()

	def test_prefix_resolution_uses_branch_settings(self):
		"""End to end through the real `get_branch_series_prefix` with only the
		single Branch read mocked (shape `get_value(..., as_dict=True)`)."""
		doc = _pos_doc(order_type="Aggregators")
		settings = _settings(
			custom_invoice_series_prefix="BR-INV-", custom_aggregator_series_prefix="AGG-"
		)
		with patch(f"{POS}.frappe.db.exists", return_value=True), patch(
			f"{POS}.frappe.db.get_value", return_value="Branch A"
		), patch("ury.ury.utils.branch_settings.get_branch_settings", return_value=settings):
			pos_hook.pos_invoice_naming(doc, "before_insert")
		self.assertEqual(doc.naming_series, "AGG-")

		doc = _pos_doc(order_type="Aggregators")
		settings = _settings(custom_invoice_series_prefix="BR-INV-")
		with patch(f"{POS}.frappe.db.exists", return_value=True), patch(
			f"{POS}.frappe.db.get_value", return_value="Branch A"
		), patch("ury.ury.utils.branch_settings.get_branch_settings", return_value=settings):
			pos_hook.pos_invoice_naming(doc, "before_insert")
		# No aggregator prefix: falls back to the invoice prefix.
		self.assertEqual(doc.naming_series, "BR-INV-")


class TestSalesInvoiceNaming(unittest.TestCase):
	def _doc(self, **kwargs):
		data = dict(
			is_pos=1,
			pos_profile="Profile A",
			branch="Branch A",
			order_type="Take Away",
			naming_series="ACC-SINV-.YYYY.-",
		)
		data.update(kwargs)
		doc = frappe._dict(data)
		return doc

	def _run(self, doc, profile=None, prefix=None):
		profile = profile if profile is not None else frappe._dict(restaurant_prefix=1, branch="Branch A")
		with patch(f"{SALES}.frappe.db.get_value", return_value=profile), patch(
			f"{SALES}.get_branch_series_prefix", return_value=prefix
		) as mock_prefix:
			sales_hook.sales_invoice_naming(doc, "before_insert")
		return mock_prefix

	def test_prefix_applied_with_sinv_prefix(self):
		doc = self._doc()
		mock_prefix = self._run(doc, prefix="BR-INV-")
		self.assertEqual(doc.naming_series, "SINV-BR-INV-")
		mock_prefix.assert_called_once_with("Branch A", aggregator=False)

	def test_aggregator_order_uses_aggregator_prefix(self):
		doc = self._doc(order_type="Aggregators")
		mock_prefix = self._run(doc, prefix="AGG-")
		self.assertEqual(doc.naming_series, "SINV-AGG-")
		mock_prefix.assert_called_once_with("Branch A", aggregator=True)

	def test_no_prefix_leaves_series_untouched(self):
		# The former URY Restaurant code raised TypeError here.
		doc = self._doc()
		self._run(doc, prefix=None)
		self.assertEqual(doc.naming_series, "ACC-SINV-.YYYY.-")

	def test_profile_without_restaurant_prefix_flag_is_untouched(self):
		doc = self._doc()
		mock_prefix = self._run(
			doc, profile=frappe._dict(restaurant_prefix=0, branch="Branch A"), prefix="BR-INV-"
		)
		self.assertEqual(doc.naming_series, "ACC-SINV-.YYYY.-")
		mock_prefix.assert_not_called()

	def test_branch_falls_back_to_pos_profile_branch(self):
		doc = self._doc(branch=None)
		mock_prefix = self._run(
			doc, profile=frappe._dict(restaurant_prefix=1, branch="Profile Branch"), prefix="PB-"
		)
		self.assertEqual(doc.naming_series, "SINV-PB-")
		mock_prefix.assert_called_once_with("Profile Branch", aggregator=False)

	def test_non_pos_invoice_is_untouched(self):
		doc = self._doc(is_pos=0)
		mock_prefix = self._run(doc, prefix="BR-INV-")
		self.assertEqual(doc.naming_series, "ACC-SINV-.YYYY.-")
		mock_prefix.assert_not_called()

	def test_missing_pos_profile_record_throws(self):
		doc = self._doc()
		with patch(f"{SALES}.frappe.db.get_value", return_value=None):
			with self.assertRaises(frappe.ValidationError):
				sales_hook.sales_invoice_naming(doc, "before_insert")


class TestValidatePriceList(unittest.TestCase):
	def _doc(self, **kwargs):
		data = dict(
			branch="Branch A",
			pos_profile="Profile A",
			restaurant_table=None,
			order_type="Take Away",
			customer="Cust",
			selling_price_list="Standard Selling",
		)
		data.update(kwargs)
		return frappe._dict(data)

	def _run(self, doc, settings, db_values=None, room_menu=None):
		"""`db_values` maps doctype -> value returned by frappe.db.get_value."""
		db_values = db_values or {}

		def fake_get_value(doctype, *args, **kwargs):
			return db_values.get(doctype)

		with patch(f"{POS}.get_branch_settings", return_value=settings), patch(
			f"{POS}.get_branch_room_menu", return_value=room_menu
		) as mock_room_menu, patch(f"{POS}.frappe.db.get_value", side_effect=fake_get_value):
			pos_hook.validate_price_list(doc, "validate")
		return mock_room_menu

	def test_branch_without_invoice_prefix_is_untouched(self):
		doc = self._doc(order_type="Aggregators")
		self._run(doc, _settings(custom_active_menu="Menu A"), {"Price List": "PL-A"})
		self.assertEqual(doc.selling_price_list, "Standard Selling")

	def test_default_path_uses_active_menu_price_list(self):
		doc = self._doc()
		self._run(
			doc,
			_settings(custom_invoice_series_prefix="BR-", custom_active_menu="Menu A"),
			{"Price List": "PL-A"},
		)
		self.assertEqual(doc.selling_price_list, "PL-A")

	def test_table_path_room_wise_menu(self):
		doc = self._doc(restaurant_table="T1", order_type="Dine In")
		mock_room_menu = self._run(
			doc,
			_settings(
				custom_invoice_series_prefix="BR-", custom_room_wise_menu=1, custom_active_menu="Menu A"
			),
			{"URY Table": "Room 1", "Price List": "PL-ROOM"},
			room_menu="Menu Room",
		)
		mock_room_menu.assert_called_once_with("Branch A", "Room 1")
		self.assertEqual(doc.selling_price_list, "PL-ROOM")

	def test_table_path_without_room_wise_uses_active_menu(self):
		doc = self._doc(restaurant_table="T1", order_type="Dine In")
		mock_room_menu = self._run(
			doc,
			_settings(custom_invoice_series_prefix="BR-", custom_active_menu="Menu A"),
			{"URY Table": "Room 1", "Price List": "PL-A"},
		)
		mock_room_menu.assert_not_called()
		self.assertEqual(doc.selling_price_list, "PL-A")

	def _run_with_menus(self, doc, settings, **menus):
		"""Every menu has a price list named after it."""

		def fake_get_value(doctype, filters=None, *args, **kwargs):
			return f"PL {filters['restaurant_menu']}" if doctype == "Price List" else "Room 1"

		with patch(f"{POS}.get_branch_settings", return_value=settings), patch(
			f"{POS}.get_branch_room_menu", return_value=menus.get("room")
		), patch(f"{POS}.get_branch_order_type_menu", return_value=menus.get("order_type")), patch(
			f"{POS}.frappe.db.get_value", side_effect=fake_get_value
		):
			pos_hook.validate_price_list(doc, "validate")
		return doc.selling_price_list

	def test_price_list_follows_the_menu_the_lines_are_priced_from(self):
		settings = _settings(
			custom_invoice_series_prefix="BR-",
			custom_active_menu="Default",
			custom_room_wise_menu=1,
			custom_order_type_wise_menu=1,
		)
		table = dict(restaurant_table="T1", order_type="Dine In")
		for doc, menus, expected in (
			(self._doc(**table), dict(room="Room", order_type="Other"), "PL Room"),
			(self._doc(**table), dict(order_type="Other"), "PL Default"),
			(self._doc(), dict(order_type="Takeaway"), "PL Takeaway"),
			(self._doc(), dict(), "PL Default"),
		):
			with self.subTest(expected=expected, menus=menus):
				self.assertEqual(self._run_with_menus(doc, settings, **menus), expected)

	def test_order_type_menu_is_ignored_when_the_switch_is_off(self):
		settings = _settings(custom_invoice_series_prefix="BR-", custom_active_menu="Default")
		self.assertEqual(self._run_with_menus(self._doc(), settings, order_type="Takeaway"), "PL Default")

	def test_aggregator_uses_aggregator_settings_price_list(self):
		doc = self._doc(order_type="Aggregators")
		self._run(
			doc,
			_settings(custom_invoice_series_prefix="BR-", custom_active_menu="Menu A"),
			{"Aggregator Settings": "PL-AGG", "Price List": "PL-A"},
		)
		self.assertEqual(doc.selling_price_list, "PL-AGG")

	def test_aggregator_without_settings_throws(self):
		doc = self._doc(order_type="Aggregators")
		with self.assertRaises(frappe.ValidationError):
			self._run(doc, _settings(custom_invoice_series_prefix="BR-", custom_active_menu="Menu A"), {})

	def test_branch_resolved_from_pos_profile_when_missing_on_doc(self):
		doc = self._doc(branch=None)
		seen = []

		def fake_get_value(doctype, *args, **kwargs):
			seen.append(doctype)
			return {"POS Profile": "Profile Branch", "Price List": "PL-A"}.get(doctype)

		with patch(
			f"{POS}.get_branch_settings",
			return_value=_settings(custom_invoice_series_prefix="BR-", custom_active_menu="Menu A"),
		) as mock_settings, patch(f"{POS}.frappe.db.get_value", side_effect=fake_get_value):
			pos_hook.validate_price_list(doc, "validate")
		mock_settings.assert_called_once_with("Profile Branch")
		self.assertEqual(doc.selling_price_list, "PL-A")


def _branch_schema_ready():
	try:
		return frappe.get_meta("Branch").has_field("custom_active_menu")
	except Exception:
		return False


@unittest.skipUnless(_branch_schema_ready(), "Branch restaurant-setting fields not migrated on this site")
class TestBranchNamingDB(unittest.TestCase):
	"""Real Branch records (rolled back). Only the POS Profile lookup is faked
	so no POS Profile fixture (accounts, warehouse) is needed."""

	def setUp(self):
		from ury.ury.tests.factories import make_branch

		self.addCleanup(frappe.db.rollback)
		self.branch = make_branch(branch="WP9 Naming Branch").name
		frappe.db.set_value(
			"Branch",
			self.branch,
			{
				"custom_invoice_series_prefix": "WP9-INV-",
				"custom_aggregator_series_prefix": "WP9-AGG-",
			},
		)

	def _run_pos(self, doc):
		real_get_value = frappe.db.get_value

		def fake_get_value(doctype, *args, **kwargs):
			if doctype == "POS Profile":
				return self.branch
			return real_get_value(doctype, *args, **kwargs)

		with patch(f"{POS}.frappe.db.exists", return_value=True), patch(
			f"{POS}.frappe.db.get_value", side_effect=fake_get_value
		):
			pos_hook.pos_invoice_naming(doc, "before_insert")

	def test_pos_invoice_prefix(self):
		doc = _pos_doc()
		self._run_pos(doc)
		self.assertEqual(doc.naming_series, "WP9-INV-")

	def test_pos_invoice_aggregator_prefix(self):
		doc = _pos_doc(order_type="Aggregators")
		self._run_pos(doc)
		self.assertEqual(doc.naming_series, "WP9-AGG-")

	def test_pos_invoice_no_prefix_untouched(self):
		frappe.db.set_value("Branch", self.branch, "custom_invoice_series_prefix", None)
		doc = _pos_doc()
		self._run_pos(doc)
		self.assertEqual(doc.naming_series, "ACC-PSINV-.YYYY.-")

	def test_sales_invoice_prefix(self):
		doc = frappe._dict(
			is_pos=1,
			pos_profile="Profile A",
			branch=self.branch,
			order_type="Take Away",
			naming_series="ACC-SINV-.YYYY.-",
		)
		real_get_value = frappe.db.get_value

		def fake_get_value(doctype, *args, **kwargs):
			if doctype == "POS Profile":
				return frappe._dict(restaurant_prefix=1, branch=self.branch)
			return real_get_value(doctype, *args, **kwargs)

		with patch(f"{SALES}.frappe.db.get_value", side_effect=fake_get_value):
			sales_hook.sales_invoice_naming(doc, "before_insert")
		self.assertEqual(doc.naming_series, "SINV-WP9-INV-")
