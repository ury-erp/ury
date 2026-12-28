# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""A guest sees, and orders from, the menu the bill is priced from."""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api import self_ordering
from ury.ury.doctype.ury_order.ury_order import (
    _resolve_or_create_pos_invoice,
    get_restaurant_and_menu_name,
)
from ury.ury.tests.factories import make_branch, make_item
from ury.ury_pos.api import getRestaurantMenu

MOD = "ury.ury.api.self_ordering"


class _Priced(Exception):
    """Stops add_customer_items() once the lines are priced."""


class TestSelfOrderingMenu(FrappeTestCase):
    def setUp(self):
        self.addCleanup(frappe.db.rollback)
        self.pizza = make_item().name
        self.ac_only = make_item().name
        self.branch = make_branch().name
        self.default_menu = self._menu("Default", {self.pizza: 249})
        self.room_menu = self._menu("AC", {self.pizza: 300, self.ac_only: 140})
        self.takeaway_menu = self._menu("Takeaway", {self.pizza: 260})
        self.room = self._insert("URY Room", branch=self.branch)
        self.table = self._insert("URY Table", branch=self.branch, restaurant_room=self.room)
        self._configure(room_wise=1, order_type_wise=1)

    def _insert(self, doctype, **values):
        doc = frappe.get_doc({"doctype": doctype, "name": frappe.generate_hash(length=10), **values})
        doc.flags.name_set = True
        return doc.insert(ignore_permissions=True, ignore_mandatory=True).name

    def _menu(self, label, rates):
        return self._insert(
            "URY Menu",
            name=f"ZZ {label} {self.branch}",
            branch=self.branch,
            enabled=1,
            items=[{"item": item, "item_name": item, "rate": rate} for item, rate in rates.items()],
        )

    def _configure(self, room_wise, order_type_wise):
        branch = frappe.get_doc("Branch", self.branch)
        branch.custom_active_menu = self.default_menu
        branch.custom_room_wise_menu = room_wise
        branch.custom_order_type_wise_menu = order_type_wise
        branch.set("custom_menu_for_room", [{"room": self.room, "menu": self.room_menu}])
        branch.set("custom_order_type_menu", [{"order_type": "Take Away", "menu": self.takeaway_menu}])
        branch.flags.ignore_mandatory = True
        branch.save(ignore_permissions=True)

    def _session(self, table):
        profile = frappe._dict(
            branch=self.branch, enabled=1, allow_add_to_running_table=1, pos_profile="P", default_customer="C"
        )
        session = MagicMock(table=table, invoice="INV", ordering_profile="SOP")
        real_get_doc, real_get_value = frappe.get_doc, frappe.db.get_value

        def get_doc(*args, **kwargs):
            return profile if args[0] == "URY Self Ordering Profile" else real_get_doc(*args, **kwargs)

        def get_value(doctype, *args, **kwargs):
            if doctype == "URY Self Ordering Profile":
                return self.branch
            return real_get_value(doctype, *args, **kwargs)

        for target, kwargs in (
            (f"{MOD}._resolve_session", {"return_value": session}),
            (f"{MOD}.frappe.get_doc", {"side_effect": get_doc}),
            (f"{MOD}.frappe.db.get_value", {"side_effect": get_value}),
        ):
            patcher = patch(target, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)

    def _shown(self, table=None):
        self._session(table)
        menu = self_ordering.get_customer_menu("token")
        return menu["name"], {row["item"]: row["rate"] for row in menu["items"]}

    def _order(self, item, table=None):
        """Menu that add_customer_items() takes the course of `item` from."""
        self._session(table)
        invoice = MagicMock(items=[], branch=self.branch, restaurant_table=table)
        with (
            patch(f"{MOD}._ensure_admin_branch_mapping"),
            patch(f"{MOD}._resolve_or_create_pos_invoice", return_value=(invoice, "INV")),
            patch(f"{MOD}.get_branch_stock_policy", return_value=MagicMock(reservation_control_enabled=False)),
            patch(f"{MOD}.get_item_availability", return_value={"sellable": True, "available_qty": 1, "reason_code": "AVAILABLE"}),
            patch(f"{MOD}.price_items_for_invoice", side_effect=_Priced) as price_items,
            self.assertRaises(_Priced),
        ):
            self_ordering.add_customer_items("token", [{"item": item, "qty": 1}])
        return price_items.call_args.args[4]

    def test_disabled_item_is_missing_from_the_guest_menu(self):
        frappe.db.set_value("Item", self.ac_only, "disabled", 1)
        self.assertEqual(self._shown(self.table)[1], {self.pizza: 300})

    def test_disabled_item_is_refused_before_any_invoice_is_created(self):
        frappe.db.set_value("Item", self.ac_only, "disabled", 1)
        self._session(self.table)
        with (
            patch(f"{MOD}._resolve_or_create_pos_invoice") as resolve_invoice,
            self.assertRaises(frappe.ValidationError),
        ):
            self_ordering.add_customer_items("token", [{"item": self.ac_only, "qty": 1}])
        resolve_invoice.assert_not_called()

    def test_table_guest_sees_the_menu_of_the_room(self):
        name, rates = self._shown(self.table)
        self.assertEqual(rates, {self.pizza: 300, self.ac_only: 140})
        self.assertEqual(name, get_restaurant_and_menu_name(self.table)[1])

    def test_pickup_guest_sees_the_takeaway_menu(self):
        self.assertEqual(self._shown(), (self.takeaway_menu, {self.pizza: 260}))

    def test_default_menu_when_the_switches_are_off(self):
        self._configure(room_wise=0, order_type_wise=0)
        self.assertEqual(self._shown(self.table)[0], self.default_menu)
        self.assertEqual(self._shown()[0], self.default_menu)

    def test_product_page_follows_the_room_menu(self):
        self._session(self.table)
        self.assertEqual(self_ordering.get_customer_product("token", self.ac_only)["item_code"], self.ac_only)

    def test_order_uses_the_room_menu_for_items_and_course(self):
        self.assertEqual(self._order(self.ac_only, self.table), self.room_menu)

    def test_order_ignores_other_menus_of_the_branch_for_the_course(self):
        self._configure(room_wise=0, order_type_wise=0)
        self.assertEqual(self._order(self.pizza, self.table), self.default_menu)

    def test_pickup_order_is_priced_from_the_branch_of_the_profile(self):
        # The order is placed as Administrator, whose own branch can be another one.
        other = make_branch(custom_active_menu=self.default_menu).name
        with patch("ury.ury.doctype.ury_order.ury_order.getBranch", return_value=other):
            invoice, _name = _resolve_or_create_pos_invoice(
                table=None,
                invoiceNo=None,
                order_type="Take Away",
                is_payment=None,
                check_permission=False,
                override_branch=self.branch,
            )
        self.assertEqual(
            invoice.selling_price_list, frappe.db.get_value("URY Menu", self.takeaway_menu, "price_list")
        )

    def test_staff_without_billing_role_sees_the_takeaway_menu(self):
        profile = frappe._dict(role_allowed_for_billing=[])
        with (
            patch("ury.ury_pos.api.getBranch", return_value=self.branch),
            patch("ury.ury_pos.api.frappe.get_doc", return_value=profile),
        ):
            self.assertEqual(getRestaurantMenu("P", None, "Take Away")["name"], self.takeaway_menu)
