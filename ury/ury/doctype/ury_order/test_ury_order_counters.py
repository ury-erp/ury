"""Several counters on one branch: which counter an order is sent on, and what
the order screens are told."""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.doctype.ury_order import ury_order
from ury.ury_pos.test_counters import C1, C2, C3, fake_branch

MODULE = "ury.ury.doctype.ury_order.ury_order"


class TestCounterOfASend(FrappeTestCase):
    def _send(self, pos_profile, invoice=None, current=None, held=(), table=None):
        def get_value(doctype, filters, *args, **kwargs):
            if doctype == "POS Invoice":
                return current
            # The sender's own open shift.
            return None

        fake_branch(self, cashier_of=[C2], shifts={C1: "one@example.com", C2: "two@example.com"})
        with (
            patch("ury.ury_pos.api.getBranch", return_value="Branch A"),
            patch(f"{MODULE}.frappe.db.get_value", side_effect=get_value),
            patch(f"{MODULE}._invoices_holding_table", return_value=[frappe._dict(name=name) for name in held]),
        ):
            return ury_order._sync_pos_profile(pos_profile, table, invoice)

    def test_a_new_order_takes_the_senders_counter(self):
        self.assertEqual(self._send(C2), C2)

    def test_a_new_order_for_a_counter_without_access_is_refused(self):
        with self.assertRaises(frappe.PermissionError):
            self._send(C1)

    def test_an_edit_keeps_the_orders_counter(self):
        self.assertEqual(self._send(C2, invoice="INV-1", current=C1), C1)

    def test_the_order_open_on_the_table_keeps_its_counter(self):
        self.assertEqual(self._send(C2, table="T1", held=["INV-1"], current=C1), C1)

    def test_an_edit_moves_when_its_counter_is_closed(self):
        self.assertEqual(self._send(C2, invoice="INV-1", current=C3), C2)

    def test_a_screen_that_still_sends_the_closed_counter_moves_the_order(self):
        self.assertEqual(self._send(C3, invoice="INV-1", current=C3), C2)

    def test_a_new_order_for_a_closed_counter_is_refused_while_another_is_open(self):
        fake_branch(self, shifts={C1: "one@example.com"})
        with self.assertRaisesRegex(frappe.ValidationError, "POS is closed"):
            ury_order._require_open_cashier_session("Branch A", C2)


    def test_naming_another_counters_bill_does_not_open_a_new_order_there(self):
        fake_branch(self, cashier_of=[C2], shifts={C1: "one@example.com", C2: "two@example.com"})
        with (
            patch(f"{MODULE}._sync_pos_profile", return_value=C1),
            patch(f"{MODULE}.request_doc"),
            patch(f"{MODULE}._resolve_order_type_change", return_value=None),
            patch(
                f"{MODULE}.get_order_invoice",
                return_value=frappe._dict(name=None, branch="Branch A"),
            ),
        ):
            with self.assertRaisesRegex(frappe.PermissionError, "do not have access"):
                ury_order._sync_order(
                    "[]", "", "", "Cash", "Guest", 1, None, "", C2, table="T9", invoice="INV-1"
                )


class TestTransferredOrder(FrappeTestCase):
    """A captain of counter 2 is given an order of counter 1."""

    USER = "captain@example.com"

    def _bill(self):
        bill = MagicMock(branch="Branch A", waiter=self.USER, pos_profile=C1, invoice_printed=0,
                         restaurant_table=None, order_type="Take Away", items=[], invoice_created=1,
                         modified="2026-01-01 10:00:00")
        bill.name = "INV-1"
        bill.get = lambda field, default=None: getattr(bill, field, default)
        bill.as_dict.return_value = {"name": "INV-1"}
        return bill

    def _counters(self, shifts):
        fake_branch(self, user=self.USER, captain_of=[C2], shifts=shifts, roles=["URY Captain"])

    def test_the_new_waiter_opens_it(self):
        self._counters({C1: "one@example.com"})
        table = MagicMock(branch="Branch A", restaurant_room=None)
        documents = {"URY Table": table, "POS Invoice": self._bill(), "POS Profile": MagicMock()}
        with (
            patch(f"{MODULE}.getBranch", return_value="Branch A"),
            patch(f"{MODULE}.frappe.has_permission", return_value=True),
            patch(f"{MODULE}.frappe.get_doc", side_effect=lambda doctype, name: documents[doctype]),
            patch(f"{MODULE}._invoices_holding_table", return_value=[frappe._dict(name="INV-1")]),
        ):
            result = ury_order.get_table_order_context("T1", C2)
        self.assertEqual(result["pos_profile"], C1)
        self.assertEqual(result["order"], {"name": "INV-1"})
        self.assertTrue(result["permissions"]["modify"])

    def _edit(self, shifts):
        """Send an item from a screen that works with the order's counter; returns the bill."""

        class Accepted(Exception):
            pass

        def get_value(doctype, *args, **kwargs):
            return C1 if doctype == "POS Invoice" else None

        bill = self._bill()
        self._counters(shifts)
        with (
            patch("ury.ury_pos.api.getBranch", return_value="Branch A"),
            patch(f"{MODULE}.frappe.db.get_value", side_effect=get_value),
            patch(f"{MODULE}.request_doc", return_value=MagicMock()),
            patch(f"{MODULE}.get_order_invoice", return_value=bill),
            patch(f"{MODULE}.frappe.has_permission", return_value=True),
            patch(f"{MODULE}.frappe.get_doc"),
            patch(f"{MODULE}.get_counter_cashier", return_value=None),
            patch(f"{MODULE}._validate_sync_items_against_menu", side_effect=Accepted),
        ):
            with self.assertRaises(Accepted):
                ury_order._sync_order(
                    [{"item": "TEA", "qty": 1}], "", "", "Cash", "Guest", 1, "INV-1", "", C1, invoice="INV-1",
                    last_modified_time=bill.modified,
                )
        return bill

    def test_an_edit_stays_on_its_open_counter(self):
        self.assertEqual(self._edit({C1: "one@example.com", C2: "two@example.com"}).pos_profile, C1)

    def test_an_edit_moves_to_the_waiters_counter_once_its_own_closes(self):
        self.assertEqual(self._edit({C2: "two@example.com"}).pos_profile, C2)


class TestScreensOfACounter(FrappeTestCase):
    def test_captain_context_offers_the_users_open_counters(self):
        fake_branch(
            self,
            user="captain@example.com",
            captain_of=[C1, C2, C3],
            shifts={C2: "two@example.com", C3: "three@example.com"},
        )
        profile = MagicMock()
        with (
            patch(f"{MODULE}.getBranch", return_value="Branch A"),
            patch(f"{MODULE}.getRoom", return_value=[]),
            patch(f"{MODULE}.frappe.get_doc", return_value=profile) as get_doc,
            patch(f"{MODULE}.get_default_customer_config", return_value={}),
        ):
            # A counter left open from an earlier day is offered only when all are.
            for unclosed, offered in (([], [C2, C3]), ([C2], [C3]), ([C2, C3], [C2, C3])):
                get_doc.reset_mock()
                with patch(
                    f"{MODULE}.validate_pos_close",
                    side_effect=lambda name: "Failed" if name in unclosed else "Success",
                ):
                    result = ury_order.get_captain_context(C3)
                self.assertEqual(result["counters"], offered)
                self.assertEqual(result["opening_state"], {"pos_open": True})
                get_doc.assert_called_once_with("POS Profile", C3)

    def _table_context(self, held, pos_profile=None):
        table = MagicMock(branch="Branch A")
        table.as_dict.return_value = {"name": "T1"}
        invoice = frappe._dict(branch="Branch A", waiter="other@example.com", pos_profile=held)
        invoice.as_dict = lambda: dict(name="INV-1")
        profile = MagicMock()
        profile.name = held or pos_profile
        documents = {"URY Table": table, "POS Invoice": invoice, "POS Profile": profile}
        fake_branch(self, cashier_of=[C2], shifts={C2: "two@example.com"})
        with (
            patch(f"{MODULE}.getBranch", return_value="Branch A"),
            patch(f"{MODULE}.frappe.has_permission", return_value=True),
            patch(f"{MODULE}.frappe.get_doc", side_effect=lambda doctype, name: documents[doctype]),
            patch(
                f"{MODULE}._invoices_holding_table",
                return_value=[frappe._dict(name="INV-1")] if held else [],
            ),
        ):
            return ury_order.get_table_order_context("T1", pos_profile)

    def test_a_table_held_by_another_counter_hides_the_order(self):
        result = self._table_context(held=C1)
        self.assertTrue(result["other_counter"])
        self.assertIsNone(result["order"])
        self.assertEqual(result["table"], {"name": "T1"})
        self.assertFalse(any(result["permissions"].values()))

    def test_a_free_table_uses_the_requested_counter(self):
        self.assertEqual(self._table_context(held=None, pos_profile=C2)["pos_profile"], C2)

    def test_an_open_order_reports_its_own_counter(self):
        self.assertEqual(self._table_context(held=C2, pos_profile=C1)["pos_profile"], C2)

    def test_the_bill_of_another_counter_cannot_be_read_or_changed(self):
        bill = frappe._dict(waiter="other@example.com", branch="Branch A", pos_profile=C1, docstatus=0)
        fake_branch(self, cashier_of=[C2])
        with self.assertRaisesRegex(frappe.PermissionError, "another counter"):
            ury_order._enforce_order_access(bill)
        with (
            patch(f"{MODULE}.frappe.get_doc", return_value=bill),
            patch(f"{MODULE}.frappe.has_permission", return_value=True),
            patch(f"{MODULE}.getBranch", return_value="Branch A"),
            patch(f"{MODULE}.cancel_kot") as cancel_kot,
        ):
            for call in (
                lambda: ury_order.cancel_order("INV-1", "reason"),
                lambda: ury_order.submit_order_invoice("INV-1"),
                lambda: ury_order.captain_transfer("a@example.com", "b@example.com", "INV-1"),
                lambda: ury_order.table_transfer("T1", "T2", "INV-1"),
            ):
                with self.assertRaisesRegex(frappe.PermissionError, "another counter"):
                    call()
            cancel_kot.assert_not_called()

    def test_a_bill_cannot_be_settled_with_a_counter_that_is_not_the_users(self):
        invoice = frappe._dict(branch="Branch A", pos_profile=C1)
        fake_branch(self, cashier_of=[C2])
        with (
            patch(f"{MODULE}.frappe.get_value", return_value=("Dine In", 0)),
            patch(f"{MODULE}.get_order_invoice", return_value=invoice),
        ):
            with self.assertRaisesRegex(frappe.PermissionError, "do not have access"):
                ury_order._prepare_invoice_for_payment(C1, invoice="INV-1")
        self.assertEqual(invoice.pos_profile, C1)
