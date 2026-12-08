# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# See license.txt

"""Doctype-level coverage for URY Table.

TRACK.md Phase 2 item 2 / COVERAGE_GAP_ANALYSIS.md Table 3: the doctype had
no test file at all. Unlike its sibling stubs (`URY Room`, which is a bare
`pass` controller with no logic to test beyond framework CRUD),
`URYTable.autoname()` has real logic: it slugifies the linked *branch's* name
(collapsing repeated "-" from spaces) and appends a running counter via
`make_autoname`. That naming scheme drives every table-scoped reference in the
order/KOT flow, so a regression here (e.g. a branch name change breaking the
slug) would be silent everywhere else. The prefix used to come from the
(now deprecated) URY Restaurant; it is the Branch since the
restaurant-to-branch change, so no URY Restaurant fixture is needed.

Branch names are passed explicitly: the `make_branch()` factory otherwise
falls back to Faker, which is not installed on every bench.
"""

import json
import os

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import cint

from ury.ury.tests.factories import make_branch


class TestURYTable(FrappeTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def _make_room(self, branch):
		room = frappe.get_doc({
			"doctype": "URY Room",
			# autoname is "Prompt" -- URY Room's controller is a bare `pass`,
			# so Frappe requires an explicit `name`.
			"name": frappe.generate_hash(length=8),
			"branch": branch.name,
		})
		room.insert(ignore_permissions=True, ignore_mandatory=True)
		return room

	def _make_table(self, room, branch):
		table = frappe.get_doc({
			"doctype": "URY Table",
			"restaurant_room": room.name,
			"branch": branch.name,
		})
		table.insert(ignore_permissions=True, ignore_mandatory=True)
		return table

	def test_autoname_uses_branch_name_as_prefix(self):
		branch = make_branch(branch="Grillax Downtown")
		room = self._make_room(branch)
		table = self._make_table(room, branch)
		self.assertTrue(table.name.startswith("Grillax-Downtown-"))

	def test_autoname_collapses_repeated_dashes_from_spaces(self):
		# branch.replace(" ", "-") on a name with multiple consecutive
		# spaces would otherwise leave "--" in the slug; re.sub("-+", "-", ...)
		# is supposed to collapse that.
		branch = make_branch(branch="Grillax  Multi   Space")
		room = self._make_room(branch)
		table = self._make_table(room, branch)
		self.assertNotIn("--", table.name)
		self.assertTrue(table.name.startswith("Grillax-Multi-Space-"))

	def test_two_tables_for_same_branch_get_distinct_names(self):
		branch = make_branch(branch="Grillax Distinct Names")
		room = self._make_room(branch)
		table_a = self._make_table(room, branch)
		table_b = self._make_table(room, branch)
		self.assertNotEqual(table_a.name, table_b.name)

	def test_autoname_requires_branch(self):
		# Naming runs before mandatory validation, so the controller guards it.
		table = frappe.get_doc({"doctype": "URY Table", "restaurant_room": "Any Room"})
		with self.assertRaises(frappe.ValidationError):
			table.autoname()

	def test_disabled_field_schema_default(self):
		# The `disabled` Check (default 0, shown in list view) drives the
		# new-selection exclusion in reservation availability and the desk
		# order form's table grid. Asserted at JSON-source level so it runs
		# before `bench migrate` syncs the column into `tabURY Table`.
		json_path = os.path.join(os.path.dirname(__file__), "ury_table.json")
		with open(json_path) as f:
			meta = json.load(f)

		field = next((f for f in meta["fields"] if f.get("fieldname") == "disabled"), None)
		self.assertIsNotNone(field, "URY Table must define a `disabled` field")
		self.assertEqual(field["fieldtype"], "Check")
		self.assertEqual(field["default"], "0")
		self.assertEqual(cint(field["in_list_view"]), 1)
		self.assertIn("disabled", meta["field_order"])
