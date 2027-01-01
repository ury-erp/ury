"""A screen holding an old copy of an order must not remove another screen's items."""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.doctype.ury_order.ury_order import _reduces_sent_items, sync_order

MODULE = "ury.ury.doctype.ury_order.ury_order"
MODIFIED = "2026-12-28 10:00:00.000001"


class _Accepted(Exception):
    """Raised by the first step after the order checks."""


def _line(item, qty, comment=None):
    return frappe._dict(item_code=item, item_name=item, qty=qty, reservation_line_key=item, comment=comment)


def _send(open_items, items, billing=True, printed=0, remove_items=1, **kwargs):
    """Send `items` for a table whose open order INV-1 holds `open_items`."""
    invoice = MagicMock(
        invoice_printed=printed, items=open_items, waiter="waiter@example.com", modified=MODIFIED,
        invoice_created=1, order_type="Dine In", customer="Guest", no_of_pax=2, custom_comments="No onion",
    )
    invoice.name = "INV-1"
    profile = MagicMock(
        role_allowed_for_billing=[frappe._dict(role="URY Cashier")],
        transfer_role_permissions=[],
        remove_items=remove_items,
    )
    roles = ["URY Cashier"] if billing else ["URY Captain"]
    ownership = {"has_elevated_access": False, "is_billing_user": billing, "can_modify": True, "can_view": True}
    with (
        patch(f"{MODULE}._sync_pos_profile", return_value="Profile"),
        patch(f"{MODULE}.check_counter_access"),
        patch(f"{MODULE}.get_counter_cashier", return_value=None),
        patch(f"{MODULE}.request_doc", return_value=profile),
        patch(f"{MODULE}.get_order_invoice", return_value=invoice),
        patch(f"{MODULE}._resolve_order_type_change", return_value=None),
        patch(f"{MODULE}._validate_customer_change"),
        patch(f"{MODULE}._resolve_sync_opening_room", return_value=None),
        patch(f"{MODULE}._require_open_cashier_session"),
        patch(f"{MODULE}._reconcile_invoice_merged_tables"),
        patch(f"{MODULE}._order_ownership_flags", return_value=ownership),
        patch(f"{MODULE}._validate_sync_items_against_menu", side_effect=_Accepted),
        patch(f"{MODULE}.frappe.db.get_value", return_value=0),
        patch(f"{MODULE}.frappe.get_doc"),
        patch(f"{MODULE}.frappe.get_roles", return_value=roles),
        patch(f"{MODULE}.frappe.has_permission", return_value=True),
        patch(f"{MODULE}.frappe.msgprint"),
    ):
        return sync_order(
            items=[
                {"item": item, "qty": qty, "reservation_line_key": item, "comment": "".join(note)}
                for item, qty, *note in items
            ],
            cashier="", owner="", mode_of_payment="Cash",
            waiter="", pos_profile="Profile", order_type="Dine In",
            **{"last_invoice": None, "customer": "Guest", "no_of_pax": 2, **kwargs},
        )


class TestNewCartOnOccupiedTable(FrappeTestCase):
    def test_billing_user_is_refused(self):
        self.assertEqual(_send([_line("TEA", 3)], [("COFFEE", 1)]), {"status": "Failure"})

    def test_refused_even_when_the_cart_repeats_the_open_items(self):
        self.assertEqual(_send([_line("TEA", 3)], [("TEA", 3)]), {"status": "Failure"})

    def test_emptied_order_can_be_reused(self):
        with self.assertRaises(_Accepted):
            _send([], [("COFFEE", 1)])


class TestEditWithoutLastSeenTime(FrappeTestCase):
    """Edits that name the order but not the time the client last saw it."""

    EDIT = {"invoice": "INV-1", "last_invoice": "INV-1"}
    OPEN = [_line("TEA", 1), _line("CAKE", 1)]

    def assertNeedsReload(self, items, **kwargs):
        with self.assertRaisesRegex(frappe.ValidationError, "another screen"):
            _send(self.OPEN, items, **{**self.EDIT, **kwargs})

    def assertAccepted(self, items, **kwargs):
        with self.assertRaises(_Accepted):
            _send(self.OPEN, items, **{**self.EDIT, **kwargs})

    def test_missing_item_is_refused(self):
        self.assertNeedsReload([("TEA", 1), ("COFFEE", 1)])

    def test_missing_item_is_refused_on_a_printed_bill(self):
        self.assertNeedsReload([("TEA", 1), ("COFFEE", 1)], printed=1)

    def test_time_without_last_invoice_is_not_a_check(self):
        self.assertNeedsReload([("TEA", 1)], last_invoice=None, last_modified_time=MODIFIED)

    def test_added_item_is_accepted(self):
        self.assertAccepted([("TEA", 1), ("CAKE", 1), ("COFFEE", 1)])

    def test_desk_form_edit_is_not_a_new_cart(self):
        self.assertAccepted([("TEA", 1), ("CAKE", 2)], invoice=None)

    def test_removal_permission_is_still_checked_first(self):
        with self.assertRaisesRegex(frappe.PermissionError, "reduce or remove"):
            _send(self.OPEN, [("TEA", 1)], remove_items=0, **self.EDIT)


class TestDetailsWithoutLastSeenTime(FrappeTestCase):
    """The customer, guest count and notes another screen saved are not replaced either."""

    EDIT = {"invoice": "INV-1", "last_invoice": "INV-1"}
    DETAILS = {"customer": "Ann", "no_of_pax": 4, "comments": "Extra spicy"}

    def test_each_changed_detail_is_refused(self):
        for field, value in {**self.DETAILS, "comments": ""}.items():
            with self.subTest(field), self.assertRaisesRegex(frappe.ValidationError, "another screen"):
                _send([_line("TEA", 1)], [("TEA", 1)], **self.EDIT, **{field: value})

    def test_same_details_are_accepted(self):
        with self.assertRaises(_Accepted):
            _send([_line("TEA", 1)], [("TEA", 2)], no_of_pax="2", comments="No onion", **self.EDIT)

    def test_order_without_items_may_take_new_details(self):
        with self.assertRaises(_Accepted):
            _send([], [("TEA", 1)], **self.DETAILS)

    def test_missing_or_changed_item_note_is_refused(self):
        for item in (("TEA", 1), ("TEA", 1, "hot")):
            with self.subTest(item), self.assertRaisesRegex(frappe.ValidationError, "item note"):
                _send([_line("TEA", 1, "no sugar")], [item], **self.EDIT)

    def test_kept_and_added_item_notes_are_accepted(self):
        with self.assertRaises(_Accepted):
            _send([_line("TEA", 1, "no sugar"), _line("CAKE", 1)], [("TEA", 1, "no sugar"), ("CAKE", 1, "warm")], **self.EDIT)

    def test_current_copy_may_change_details(self):
        with self.assertRaises(_Accepted):
            _send(
                [_line("TEA", 1, "no sugar")], [("TEA", 1)], last_modified_time=MODIFIED, **self.EDIT, **self.DETAILS
            )


class TestEditWithLastSeenTime(FrappeTestCase):
    EDIT = {"invoice": "INV-1", "last_invoice": "INV-1"}

    def test_current_copy_may_remove_an_item(self):
        with self.assertRaises(_Accepted):
            _send([_line("TEA", 1), _line("CAKE", 1)], [("TEA", 1)], last_modified_time=MODIFIED, **self.EDIT)

    def test_old_copy_is_refused(self):
        result = _send(
            [_line("TEA", 1)], [("TEA", 1)], last_modified_time="2026-12-28 09:00:00", **self.EDIT
        )
        self.assertEqual(result, {"status": "Failure"})


class TestReducesSentItems(FrappeTestCase):
    def test_quantities_are_compared_per_item(self):
        previous = [_line("TEA", 1), _line("TEA", 2)]
        self.assertFalse(_reduces_sent_items(previous, [{"item": "TEA", "qty": 3}]))
        self.assertTrue(_reduces_sent_items(previous, [{"item": "TEA", "qty": 2}]))
        self.assertTrue(_reduces_sent_items(previous, []))
        self.assertFalse(_reduces_sent_items([], [{"item": "TEA", "qty": 1}]))
