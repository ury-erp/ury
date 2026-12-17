"""A new order must not duplicate or overwrite the order already open on its table."""

from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import frappe
import redis.exceptions
from frappe.tests.utils import FrappeTestCase

from ury.ury.doctype.ury_order.ury_order import _claim_new_order_request, sync_order
from ury.ury.hooks import ury_pos_invoice as hook


class TestNewOrderRequestClaim(FrappeTestCase):
    def setUp(self):
        self.request_id = frappe.generate_hash(length=20)
        self.addCleanup(self._forget)

    def _forget(self):
        for table in ("", "T1", "T2"):
            frappe.cache().delete(
                frappe.cache().make_key(f"ury_new_order_request:{self.request_id}:{table}")
            )

    def test_second_send_is_rejected(self):
        _claim_new_order_request(self.request_id)
        with self.assertRaises(frappe.ValidationError) as ctx:
            _claim_new_order_request(self.request_id)
        self.assertIn("already been sent", str(ctx.exception))

    def test_same_cart_on_another_table_is_a_different_order(self):
        _claim_new_order_request(self.request_id, "T1")
        _claim_new_order_request(self.request_id, "T2")

    def test_rolled_back_order_can_be_sent_again(self):
        _claim_new_order_request(self.request_id)
        frappe.db.rollback()
        _claim_new_order_request(self.request_id)

    def test_rejected_repeat_does_not_release_the_first_claim(self):
        _claim_new_order_request(self.request_id)
        frappe.db.after_rollback.reset()  # the first request has committed
        for _attempt in range(2):
            with self.assertRaises(frappe.ValidationError):
                _claim_new_order_request(self.request_id)
            frappe.db.rollback()

    def test_order_is_accepted_when_redis_is_down(self):
        cache = MagicMock()
        cache.set.side_effect = redis.exceptions.ConnectionError
        with (
            patch("ury.ury.doctype.ury_order.ury_order.frappe.cache", return_value=cache),
            patch("ury.ury.doctype.ury_order.ury_order.frappe.log_error") as log_error,
        ):
            _claim_new_order_request(self.request_id)
        log_error.assert_called_once()


class TestTableHasOpenInvoice(FrappeTestCase):
    """`_table_has_open_invoice` against what another connection has committed."""

    TABLE = "_Test Duplicate Order Table"

    def _check(self, own=(), committed=(), known=(), lock_error=None):
        @contextmanager
        def connection():
            conn = MagicMock()
            conn.sql.return_value = [(name,) for name in committed]
            yield conn

        def exists(_doctype, query):
            return bool(own) if isinstance(query, dict) else query in known

        with (
            patch.object(hook, "committed_read_connection", connection),
            patch.object(hook.frappe.db, "exists", side_effect=exists),
            patch.object(hook.frappe.db, "get_value", side_effect=lock_error) as get_value,
        ):
            result = hook._table_has_open_invoice(self.TABLE)
        if not own:
            get_value.assert_called_once_with("URY Table", self.TABLE, "name", for_update=True)
        return result

    def test_free_table(self):
        self.assertFalse(self._check())

    def test_invoice_already_visible(self):
        self.assertTrue(self._check(own=["INV-1"]))

    def test_invoice_committed_by_a_simultaneous_request(self):
        self.assertTrue(self._check(committed=["INV-1"]))

    def test_own_change_to_a_known_invoice_wins(self):
        # e.g. this transaction has just moved INV-1 to another table.
        self.assertFalse(self._check(committed=["INV-1"], known=["INV-1"]))

    def test_table_changed_while_waiting_for_the_lock(self):
        self.assertTrue(self._check(lock_error=frappe.QueryDeadlockError))

    def test_committed_lookup_runs_on_the_database(self):
        self.assertFalse(hook._table_has_open_invoice(self.TABLE))

    def test_split_bill_is_not_blocked(self):
        doc = frappe._dict(restaurant_table=self.TABLE)
        with (
            patch.object(hook, "_table_has_open_invoice", return_value=True),
            patch.dict(frappe.flags, {"ury_bill_split": True}),
        ):
            hook.restrict_existing_order(doc, "before_insert")


class TestNewCartOnOccupiedTable(FrappeTestCase):
    """A billing user's new cart must not replace the items of the table's open order."""

    MODULE = "ury.ury.doctype.ury_order.ury_order"

    def _send(self, items, **kwargs):
        invoice = MagicMock(invoice_printed=0, items=items, waiter="waiter@example.com")
        invoice.name = "INV-1"
        profile = MagicMock(
            role_allowed_for_billing=[frappe._dict(role="URY Cashier")], transfer_role_permissions=[]
        )
        with (
            patch(f"{self.MODULE}.request_doc", return_value=profile),
            patch(f"{self.MODULE}.get_order_invoice", return_value=invoice),
            patch(f"{self.MODULE}._resolve_order_type_change", return_value=None),
            patch(f"{self.MODULE}.frappe.get_roles", return_value=["URY Cashier"]),
            patch(f"{self.MODULE}.frappe.has_permission", return_value=True),
            patch(f"{self.MODULE}.frappe.msgprint"),
        ):
            # With no customer, an accepted request stops at the customer check.
            return sync_order(
                items=[], cashier="", owner="", mode_of_payment="Cash", customer="", no_of_pax=1,
                last_invoice=None, waiter="", pos_profile="Profile", order_type="Dine In", **kwargs,
            )

    def assertAccepted(self, *args, **kwargs):
        with self.assertRaisesRegex(frappe.ValidationError, "valid customer"):
            self._send(*args, **kwargs)

    def test_new_cart_is_rejected(self):
        self.assertEqual(self._send([frappe._dict(item_code="TEA", qty=3)]), {"status": "Failure"})

    def test_opened_order_can_be_updated(self):
        self.assertAccepted([frappe._dict(item_code="TEA", qty=3)], invoice="INV-1")

    def test_emptied_order_can_be_reused(self):
        self.assertAccepted([])
