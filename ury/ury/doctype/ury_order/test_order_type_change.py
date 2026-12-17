from unittest import TestCase
from unittest.mock import patch

import frappe

from ury.ury.doctype.ury_order import ury_order as uo

MOD = "ury.ury.doctype.ury_order.ury_order"


def _branch_tax(template):
    return frappe._dict(custom_default_tax_template=template)


class TestOrderTypeChange(TestCase):
    """Order type change on an existing invoice (Enable Order Type Edit)."""

    def _existing(self, order_type, table=None, merged=None):
        return frappe._dict(
            order_type=order_type, restaurant_table=table, custom_merged_tables=merged
        )

    def test_no_change_returns_none(self):
        with patch(f"{MOD}.frappe.db.get_value", return_value=self._existing("Take Away")):
            self.assertIsNone(
                uo._resolve_order_type_change("INV-1", "Take Away", {"custom_edit_order_type": 0})
            )

    def test_new_invoice_returns_none(self):
        self.assertIsNone(uo._resolve_order_type_change(None, "Delivery", {}))

    def test_change_blocked_when_flag_off(self):
        with patch(f"{MOD}.frappe.db.get_value", return_value=self._existing("Take Away")):
            with self.assertRaises(frappe.PermissionError):
                uo._resolve_order_type_change("INV-1", "Delivery", {"custom_edit_order_type": 0})

    def test_leaving_dine_in_releases_primary_and_merged_tables(self):
        existing = self._existing("Dine In", "T1", "T2, T3")
        with patch(f"{MOD}.frappe.db.get_value", return_value=existing):
            change = uo._resolve_order_type_change(
                "INV-1", "Take Away", {"custom_edit_order_type": 1}
            )
        self.assertEqual(change["release"], ["T1", "T2", "T3"])

    def test_change_between_tableless_types_releases_nothing(self):
        with patch(f"{MOD}.frappe.db.get_value", return_value=self._existing("Take Away")):
            change = uo._resolve_order_type_change(
                "INV-1", "Delivery", {"custom_edit_order_type": 1}
            )
        self.assertEqual(change["release"], [])

    def test_take_away_table_is_released_when_type_changes(self):
        with patch(f"{MOD}.frappe.db.get_value", return_value=self._existing("Take Away", "TA1")):
            change = uo._resolve_order_type_change(
                "INV-1", "Delivery", {"custom_edit_order_type": 1}
            )
        self.assertEqual(change["release"], ["TA1"])

    def test_to_dine_in_new_table_releases_old_table(self):
        with patch(f"{MOD}.frappe.db.get_value", return_value=self._existing("Take Away", "TA1")):
            change = uo._resolve_order_type_change(
                "INV-1", "Dine In", {"custom_edit_order_type": 1}
            )
        invoice = frappe._dict(restaurant_table="TA1")
        with patch(f"{MOD}._open_invoice_names_for_table", return_value=set()), patch(
            f"{MOD}.get_restaurant_and_menu_name", return_value=("Br", "Menu A", None)
        ), patch(f"{MOD}.get_branch_settings", return_value=_branch_tax("Tax")), patch(
            f"{MOD}.frappe.db.get_value", side_effect=[0, "PL"]
        ):
            uo._apply_order_type_change(invoice, change, "T5")
        self.assertEqual(change["release"], ["TA1"])

    def test_to_dine_in_same_table_releases_nothing(self):
        with patch(f"{MOD}.frappe.db.get_value", return_value=self._existing("Take Away", "TA1")):
            change = uo._resolve_order_type_change(
                "INV-1", "Dine In", {"custom_edit_order_type": 1}
            )
        invoice = frappe._dict(restaurant_table="TA1")
        with patch(f"{MOD}.get_restaurant_and_menu_name", return_value=("Br", "Menu A", None)), patch(
            f"{MOD}.get_branch_settings", return_value=_branch_tax("Tax")
        ), patch(f"{MOD}.frappe.db.get_value", side_effect=["PL"]):
            uo._apply_order_type_change(invoice, change, "TA1")
        self.assertEqual(change["release"], [])

    def test_leaving_dine_in_clears_table(self):
        invoice = frappe._dict(restaurant_table="T1", custom_merged_tables="T2")
        change = {"old": "Dine In", "new": "Delivery", "release": ["T1", "T2"]}
        self.assertIsNone(uo._apply_order_type_change(invoice, change, "T1"))
        self.assertIsNone(invoice.restaurant_table)
        self.assertIsNone(invoice.custom_merged_tables)

    def test_to_aggregators_without_branch_taxes_drops_template(self):
        class Inv(frappe._dict):
            def set(self, key, value):
                self[key] = value

        invoice = Inv(branch="Br", taxes_and_charges="GST", restaurant_table=None)
        change = {"old": "Take Away", "new": "Aggregators", "release": []}
        with patch(f"{MOD}.frappe.db.get_value", return_value=1):
            uo._apply_order_type_change(invoice, change, None)
        self.assertIsNone(invoice.taxes_and_charges)
        self.assertEqual(invoice.taxes, [])

    def test_to_aggregators_with_branch_taxes_keeps_template(self):
        invoice = frappe._dict(branch="Br", taxes_and_charges="GST")
        change = {"old": "Take Away", "new": "Aggregators", "release": []}
        with patch(f"{MOD}.frappe.db.get_value", return_value=0):
            uo._apply_order_type_change(invoice, change, None)
        self.assertEqual(invoice.taxes_and_charges, "GST")

    def test_entering_dine_in_requires_a_free_table_and_uses_table_menu(self):
        change = {"old": "Take Away", "new": "Dine In", "release": []}

        with self.assertRaises(frappe.ValidationError):
            uo._apply_order_type_change(frappe._dict(), change, None)

        with patch(f"{MOD}.frappe.db.get_value", return_value=1), patch(
            f"{MOD}._open_invoice_names_for_table", return_value=set()
        ):
            with self.assertRaises(frappe.ValidationError):
                uo._apply_order_type_change(frappe._dict(), change, "T1")

        invoice = frappe._dict()
        # occupied flag, then table-menu price list; tax template from the table's Branch
        with patch(f"{MOD}._open_invoice_names_for_table", return_value=set()), patch(
            f"{MOD}.get_restaurant_and_menu_name", return_value=("Br", "Menu A", None)
        ), patch(f"{MOD}.get_branch_settings", return_value=_branch_tax("Tax Template")) as settings, patch(
            f"{MOD}.frappe.db.get_value",
            side_effect=[0, "Table Price List"],
        ):
            self.assertEqual(uo._apply_order_type_change(invoice, change, "T1"), "T1")
        settings.assert_called_once_with("Br")
        self.assertEqual(invoice.restaurant_table, "T1")
        self.assertEqual(invoice.taxes_and_charges, "Tax Template")
        self.assertEqual(invoice.selling_price_list, "Table Price List")
