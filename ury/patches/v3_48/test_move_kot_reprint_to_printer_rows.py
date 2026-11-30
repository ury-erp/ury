from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.patches.v3_48 import move_kot_reprint_to_printer_rows as patch_module

MODULE = "ury.patches.v3_48.move_kot_reprint_to_printer_rows"
PS = "URY Printer Settings"


class TestMoveKOTReprintExecute(FrappeTestCase):
    """execute() maps the old POS Profile setup onto printer rows."""

    def _run(self, profiles, rooms):
        real_get_all = frappe.get_all

        def fake_get_all(doctype, *args, **kwargs):
            if doctype == "POS Profile":
                return profiles
            if doctype == "URY Room":
                return rooms.get(kwargs.get("filters", {}).get("branch"), [])
            return real_get_all(doctype, *args, **kwargs)

        with patch(f"{MODULE}.frappe.db.has_column", return_value=True), patch(
            f"{MODULE}.frappe.get_all", side_effect=fake_get_all
        ), patch(f"{MODULE}.ensure_reprint_row", return_value=True) as ensure, patch("builtins.print"):
            patch_module.execute()
        return ensure

    def test_parcel_to_profile_and_table_to_branch_rooms(self):
        profile = frappe._dict(
            name="Main Profile",
            branch="Main Branch",
            custom_reprint_kot_format="Old KOT Format",
            custom_table_order_printer="Table Printer",
            custom_parcel_order_printer="Parcel Printer",
        )
        ensure = self._run([profile], {"Main Branch": ["Room A", "Room B"]})
        calls = [c.args for c in ensure.call_args_list]
        self.assertEqual(
            calls,
            [
                ("POS Profile", "Main Profile", "Parcel Printer", "Old KOT Format"),
                ("URY Room", "Room A", "Table Printer", "Old KOT Format"),
                ("URY Room", "Room B", "Table Printer", "Old KOT Format"),
            ],
        )

    def test_profile_without_format_or_printers_is_skipped(self):
        no_format = frappe._dict(
            name="No Format",
            branch="Main Branch",
            custom_reprint_kot_format=None,
            custom_table_order_printer="Table Printer",
            custom_parcel_order_printer="Parcel Printer",
        )
        no_printers = frappe._dict(
            name="No Printers",
            branch="Main Branch",
            custom_reprint_kot_format="Old KOT Format",
            custom_table_order_printer=None,
            custom_parcel_order_printer=None,
        )
        ensure = self._run([no_format, no_printers], {"Main Branch": ["Room A"]})
        ensure.assert_not_called()

    def test_skips_when_fields_missing(self):
        with patch(f"{MODULE}.frappe.db.has_column", return_value=False), patch(
            f"{MODULE}.frappe.get_all"
        ) as get_all:
            patch_module.execute()
        get_all.assert_not_called()


class TestEnsureReprintRow(FrappeTestCase):
    """ensure_reprint_row() against the DB; needs the migrated custom fields."""

    def setUp(self):
        if not frappe.db.has_column(PS, "custom_kot_reprint"):
            self.skipTest("URY Printer Settings.custom_kot_reprint not migrated")
        self.parent = f"_Test KOT Parent {frappe.generate_hash(length=6)}"
        patcher = patch(f"{MODULE}.frappe.db.exists", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        frappe.db.rollback()

    def _insert(self, printer, idx=1, **values):
        frappe.get_doc(
            {
                "doctype": PS,
                "parent": self.parent,
                "parenttype": "URY Room",
                "parentfield": "printer_settings",
                "idx": idx,
                "printer": printer,
                **values,
            }
        ).db_insert()

    def _rows(self):
        return frappe.get_all(
            PS,
            filters={"parent": self.parent, "parenttype": "URY Room"},
            fields=["printer", "idx", "bill", "custom_kot_print", "custom_kot_reprint", "custom_kot_reprint_format"],
            order_by="idx asc",
        )

    def test_flags_existing_row_for_printer(self):
        self._insert("Table Printer", custom_kot_print=1)
        self._insert("Bill Printer", idx=2, bill=1)

        self.assertTrue(patch_module.ensure_reprint_row("URY Room", self.parent, "Table Printer", "Old Format"))

        rows = {r.printer: r for r in self._rows()}
        self.assertEqual(rows["Table Printer"].custom_kot_reprint, 1)
        self.assertEqual(rows["Table Printer"].custom_kot_reprint_format, "Old Format")
        self.assertEqual(rows["Bill Printer"].custom_kot_reprint, 0)

    def test_adds_row_when_printer_not_listed(self):
        self._insert("Bill Printer", bill=1)

        self.assertTrue(patch_module.ensure_reprint_row("URY Room", self.parent, "Table Printer", "Old Format"))

        rows = self._rows()
        self.assertEqual([r.printer for r in rows], ["Bill Printer", "Table Printer"])
        added = rows[1]
        self.assertEqual(added.idx, 2)
        self.assertEqual(added.custom_kot_reprint, 1)
        self.assertEqual(added.custom_kot_reprint_format, "Old Format")
        self.assertEqual(added.bill, 0)
        self.assertEqual(added.custom_kot_print, 0)
        self.assertEqual(rows[0].custom_kot_reprint, 0)

    def test_idempotent(self):
        self.assertTrue(patch_module.ensure_reprint_row("URY Room", self.parent, "Table Printer", "Old Format"))
        self.assertFalse(patch_module.ensure_reprint_row("URY Room", self.parent, "Table Printer", "Old Format"))
        self.assertEqual(len(self._rows()), 1)

    def test_keeps_existing_row_format(self):
        self._insert("Table Printer", custom_kot_reprint_format="Own Format")
        patch_module.ensure_reprint_row("URY Room", self.parent, "Table Printer", "Old Format")
        self.assertEqual(self._rows()[0].custom_kot_reprint_format, "Own Format")

    def test_missing_printer_is_ignored(self):
        with patch(f"{MODULE}.frappe.db.exists", return_value=False):
            self.assertFalse(patch_module.ensure_reprint_row("URY Room", self.parent, "Gone Printer", "Old Format"))
        self.assertEqual(self._rows(), [])
