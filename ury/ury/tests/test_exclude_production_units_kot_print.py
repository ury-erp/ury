"""POS Profile `custom_exclude_production_units_from_kot_print`: takeaway KOTs from listed
production units are not printed on POS Profile KOT printers (URYKOT.multi_print_kot), and
listed units must belong to the POS Profile (ury_pos_profile validate)."""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.hooks.ury_pos_profile import validate_exclude_production_units_from_kot_print

POS_PROFILE = "Test POS Profile"
UNIT = "Test Unit Kitchen"
OTHER_UNIT = "Test Unit Bar"


def _row(printer):
	return frappe._dict(printer=printer, custom_kot_print_format="KOT Format", custom_kot_print=1, custom_block_takeaway_kot=0)


class TestExcludeProductionUnitsKotPrint(FrappeTestCase):
	def _print(self, *, production=UNIT, table=None, takeaway=0, excluded=(), room_printers=()):
		kot = frappe.new_doc("URY KOT")
		kot.name = "KOT-TEST-0001"
		kot.pos_profile = POS_PROFILE
		kot.production = production
		kot.restaurant_table = table
		kot.table_takeaway = takeaway

		def get_all(doctype, fields=None, filters=None, **kwargs):
			parenttype = (filters or {}).get("parenttype")
			if parenttype == "URY Production Unit":
				return [_row("unit-printer")]
			if parenttype == "URY Room":
				return [_row(p) for p in room_printers]
			if parenttype == "POS Profile":
				return [_row("pos-printer")]
			return []

		def exists(doctype, filters=None, *args, **kwargs):
			return doctype == "URY Production Unit Multiselect" and filters.get("production_unit") in excluded

		printed = []

		def get_doc(doctype, name, *args, **kwargs):
			doc = MagicMock()
			doc.print_doc.side_effect = lambda **kw: printed.append(name)
			return doc

		with (
			patch("frappe.get_all", side_effect=get_all),
			patch("frappe.db.exists", side_effect=exists),
			patch("frappe.db.get_value", return_value="Test Room"),
			patch("frappe.get_doc", side_effect=get_doc),
		):
			kot.multi_print_kot()
		return printed

	def test_takeaway_prints_on_pos_printers_when_nothing_excluded(self):
		self.assertEqual(self._print(), ["unit-printer", "pos-printer"])

	def test_takeaway_skips_pos_printers_for_excluded_unit(self):
		self.assertEqual(self._print(excluded=[UNIT]), ["unit-printer"])

	def test_takeaway_table_skips_pos_printers_for_excluded_unit(self):
		self.assertEqual(self._print(table="T1", takeaway=1, excluded=[UNIT]), ["unit-printer"])

	def test_takeaway_prints_on_pos_printers_when_other_unit_excluded(self):
		self.assertEqual(self._print(excluded=[OTHER_UNIT]), ["unit-printer", "pos-printer"])

	def test_dine_in_never_prints_on_pos_printers(self):
		# Pre-existing: pos_print_flag is cleared by the unit-printer loop, so dine-in never falls back.
		self.assertEqual(self._print(table="T1"), ["unit-printer"])
		self.assertEqual(self._print(table="T1", excluded=[UNIT]), ["unit-printer"])

	def test_dine_in_room_printers_not_affected(self):
		printed = self._print(table="T1", excluded=[UNIT], room_printers=["room-printer"])
		self.assertEqual(printed, ["unit-printer", "room-printer"])

	def test_exclusion_lookup_filters(self):
		kot = frappe.new_doc("URY KOT")
		kot.pos_profile = POS_PROFILE
		kot.production = UNIT
		with patch("frappe.db.exists", return_value="row1") as exists:
			self.assertTrue(kot._is_production_unit_excluded_from_pos_kot_print())
		exists.assert_called_once_with(
			"URY Production Unit Multiselect",
			{
				"parent": POS_PROFILE,
				"parenttype": "POS Profile",
				"parentfield": "custom_exclude_production_units_from_kot_print",
				"production_unit": UNIT,
			},
		)

	def test_exclusion_lookup_without_production(self):
		kot = frappe.new_doc("URY KOT")
		kot.pos_profile = POS_PROFILE
		with patch("frappe.db.exists") as exists:
			self.assertFalse(kot._is_production_unit_excluded_from_pos_kot_print())
		exists.assert_not_called()


class TestValidateExcludeProductionUnits(FrappeTestCase):
	def _doc(self, units):
		return frappe._dict(
			name=POS_PROFILE,
			custom_exclude_production_units_from_kot_print=[frappe._dict(production_unit=u) for u in units],
		)

	def test_empty_list_skips_lookup(self):
		with patch("frappe.get_all") as get_all:
			validate_exclude_production_units_from_kot_print(self._doc([]))
		get_all.assert_not_called()

	def test_own_units_pass(self):
		with patch("frappe.get_all", return_value=[UNIT]):
			validate_exclude_production_units_from_kot_print(self._doc([UNIT]))

	def test_unit_of_other_profile_throws(self):
		with patch("frappe.get_all", return_value=[UNIT]):
			with self.assertRaises(frappe.ValidationError):
				validate_exclude_production_units_from_kot_print(self._doc([UNIT, OTHER_UNIT]))
