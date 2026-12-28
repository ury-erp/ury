"""sync_order must create one invoice per send, however slow or repeated the sends are.

A double tap, two devices, or a retry after a slow response all reach the
server as overlapping or repeated requests. These tests pin the three
protections: sends for one table run one at a time, a repeated request id
replays the first result, and a lock that cannot be taken fails with a clear
message instead of running unprotected.
"""

from __future__ import annotations

import contextvars
import inspect
import threading
import time
import unittest
from contextlib import contextmanager
from unittest.mock import patch

import frappe
from frappe.utils.file_lock import LockTimeoutError

from ury.ury.doctype.ury_order import ury_order
from ury.ury.doctype.ury_order.ury_order import (
    _sync_order_lock_name,
    sync_order,
)

# sync_order is whitelisted and wrapped with request memos; call the body directly.
RAW_SYNC_ORDER = inspect.unwrap(sync_order)

SEND_ARGS = dict(
    items="[]",
    cashier="cashier@example.com",
    owner="cashier@example.com",
    mode_of_payment="Cash",
    customer="Walk-in",
    no_of_pax=2,
    last_invoice=None,
    waiter="captain@example.com",
    pos_profile="Profile",
)


class _FakeCache:
    def __init__(self):
        self.store = {}

    def get_value(self, key):
        return self.store.get(key)

    def set_value(self, key, value, expires_in_sec=None):
        self.store[key] = value


class _ThreadLocks:
    """Stand-in for the file lock: one threading.Lock per lock name."""

    def __init__(self):
        self._locks = {}
        self._guard = threading.Lock()

    @contextmanager
    def filelock(self, name, *, timeout=30, is_global=False):
        with self._guard:
            lock = self._locks.setdefault(name, threading.Lock())
        with lock:
            yield


def _request_thread(**kwargs):
    """A thread that sees the same Frappe request context a real request thread has."""
    context = contextvars.copy_context()
    return threading.Thread(target=context.run, args=(RAW_SYNC_ORDER,), kwargs=kwargs)


def _invoice(name):
    return frappe._dict(name=name, as_dict=lambda: frappe._dict(name=name))


class TestSyncOrderLockName(unittest.TestCase):
    def test_same_table_shares_a_lock(self):
        self.assertEqual(
            _sync_order_lock_name("T14-(SM)", None, "Dine In"),
            _sync_order_lock_name("T14-(SM)", "INV-1", "Dine In"),
        )

    def test_different_tables_do_not_share_a_lock(self):
        self.assertNotEqual(
            _sync_order_lock_name("T1", None, "Dine In"),
            _sync_order_lock_name("T2", None, "Dine In"),
        )

    def test_table_names_with_odd_characters_make_a_safe_file_name(self):
        name = _sync_order_lock_name("T14-(SM) / main", None, "Dine In")
        self.assertRegex(name, r"^sync_order_[0-9a-f]+$")

    def test_edit_of_a_table_less_order_locks_on_the_invoice(self):
        self.assertEqual(
            _sync_order_lock_name(None, "INV-1", "Take Away"),
            _sync_order_lock_name(None, "INV-1", "Delivery"),
        )
        self.assertNotEqual(
            _sync_order_lock_name(None, "INV-1", "Take Away"),
            _sync_order_lock_name(None, "INV-2", "Take Away"),
        )


class TestSyncOrderSerialised(unittest.TestCase):
    def setUp(self):
        self.locks = _ThreadLocks()
        self.cache = _FakeCache()
        patchers = [
            patch("frappe.utils.synchronization.filelock", self.locks.filelock),
            patch.object(frappe, "cache", self.cache),
            patch.object(ury_order.frappe.db, "commit"),
            patch.object(ury_order.frappe.db, "exists", return_value=True),
            patch.object(
                ury_order.frappe,
                "get_doc",
                side_effect=lambda doctype, name: _invoice(name),
            ),
        ]
        for p in patchers:
            p.start()
            self.addCleanup(p.stop)

    def test_same_table_sends_never_overlap(self):
        running = 0
        peak = 0
        guard = threading.Lock()
        created = []

        def slow_create(*args, **kwargs):
            nonlocal running, peak
            with guard:
                running += 1
                peak = max(peak, running)
            time.sleep(0.05)
            with guard:
                running -= 1
            created.append(len(created) + 1)
            return frappe._dict(name=f"INV-{len(created)}")

        with patch.object(ury_order, "_sync_order", side_effect=slow_create):
            threads = [
                _request_thread(**dict(SEND_ARGS, table="T1", order_type="Dine In"))
                for _ in range(4)
            ]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

        self.assertEqual(peak, 1, "two sends for one table ran at the same time")
        self.assertEqual(len(created), 4)

    def test_different_tables_are_not_blocked_by_each_other(self):
        running = 0
        peak = 0
        guard = threading.Lock()

        def slow_create(*args, **kwargs):
            nonlocal running, peak
            with guard:
                running += 1
                peak = max(peak, running)
            time.sleep(0.1)
            with guard:
                running -= 1
            return frappe._dict(name="INV")

        with patch.object(ury_order, "_sync_order", side_effect=slow_create):
            threads = [
                _request_thread(**dict(SEND_ARGS, table=table, order_type="Dine In"))
                for table in ("T1", "T2")
            ]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

        self.assertEqual(peak, 2)

    def test_repeated_request_id_replays_the_first_result(self):
        with patch.object(
            ury_order, "_sync_order", return_value=frappe._dict(name="INV-1")
        ) as send:
            first = RAW_SYNC_ORDER(**SEND_ARGS, table="T1", order_type="Dine In", request_id="req-1")
            again = RAW_SYNC_ORDER(**SEND_ARGS, table="T1", order_type="Dine In", request_id="req-1")

        self.assertEqual(send.call_count, 1)
        self.assertEqual(first.name, "INV-1")
        self.assertEqual(again.name, "INV-1")

    def test_a_new_request_id_runs_again(self):
        with patch.object(
            ury_order, "_sync_order", return_value=frappe._dict(name="INV-1")
        ) as send:
            RAW_SYNC_ORDER(**SEND_ARGS, table="T1", order_type="Dine In", request_id="req-1")
            RAW_SYNC_ORDER(**SEND_ARGS, table="T1", order_type="Dine In", request_id="req-2")

        self.assertEqual(send.call_count, 2)

    def test_a_rejected_send_is_not_replayed(self):
        with patch.object(
            ury_order, "_sync_order", return_value={"status": "Failure"}
        ) as send:
            RAW_SYNC_ORDER(**SEND_ARGS, table="T1", order_type="Dine In", request_id="req-1")
            RAW_SYNC_ORDER(**SEND_ARGS, table="T1", order_type="Dine In", request_id="req-1")

        self.assertEqual(send.call_count, 2)

    def test_identical_table_less_sends_inside_the_window_create_one_order(self):
        with patch.object(
            ury_order, "_sync_order", return_value=frappe._dict(name="INV-1")
        ) as send:
            kwargs = dict(SEND_ARGS, items='[{"item": "A", "qty": 1}]', order_type="Take Away")
            RAW_SYNC_ORDER(**kwargs)
            RAW_SYNC_ORDER(**kwargs)

        self.assertEqual(send.call_count, 1)

    def test_table_less_sends_with_their_own_request_ids_both_run(self):
        with patch.object(
            ury_order, "_sync_order", return_value=frappe._dict(name="INV-1")
        ) as send:
            kwargs = dict(SEND_ARGS, items='[{"item": "A", "qty": 1}]', order_type="Take Away")
            RAW_SYNC_ORDER(**kwargs, request_id="req-1")
            RAW_SYNC_ORDER(**kwargs, request_id="req-2")

        self.assertEqual(send.call_count, 2)

    def test_a_request_id_that_is_not_a_string_is_refused(self):
        with patch.object(ury_order, "_sync_order") as send:
            with self.assertRaises(frappe.ValidationError):
                RAW_SYNC_ORDER(**SEND_ARGS, table="T1", order_type="Dine In", request_id=["!=", ""])

        send.assert_not_called()

    def test_different_table_less_orders_both_run(self):
        with patch.object(
            ury_order, "_sync_order", return_value=frappe._dict(name="INV-1")
        ) as send:
            RAW_SYNC_ORDER(**dict(SEND_ARGS, items='[{"item": "A", "qty": 1}]', order_type="Take Away"))
            RAW_SYNC_ORDER(**dict(SEND_ARGS, items='[{"item": "B", "qty": 1}]', order_type="Take Away"))

        self.assertEqual(send.call_count, 2)

    def test_replay_repeats_the_not_sent_to_kitchen_warning(self):
        saved = frappe._dict(name="INV-1", items_not_sent_to_kitchen=["Paneer"])
        with patch.object(ury_order, "_sync_order", return_value=saved):
            RAW_SYNC_ORDER(**SEND_ARGS, table="T1", order_type="Dine In", request_id="req-1")
            replay = RAW_SYNC_ORDER(**SEND_ARGS, table="T1", order_type="Dine In", request_id="req-1")

        self.assertEqual(replay["items_not_sent_to_kitchen"], ["Paneer"])

    def test_replay_is_skipped_when_the_recorded_invoice_is_gone(self):
        with patch.object(
            ury_order, "_sync_order", return_value=frappe._dict(name="INV-1")
        ) as send:
            RAW_SYNC_ORDER(**SEND_ARGS, table="T1", order_type="Dine In", request_id="req-1")
            with patch.object(ury_order.frappe.db, "exists", return_value=False):
                RAW_SYNC_ORDER(**SEND_ARGS, table="T1", order_type="Dine In", request_id="req-1")

        self.assertEqual(send.call_count, 2)


class TestSyncOrderLockTimeout(unittest.TestCase):
    def test_a_lock_that_cannot_be_taken_fails_with_a_clear_message(self):
        @contextmanager
        def never_available(name, *, timeout=30, is_global=False):
            raise LockTimeoutError("busy")
            yield  # pragma: no cover

        with patch("frappe.utils.synchronization.filelock", never_available), patch.object(
            ury_order, "_sync_order"
        ) as send:
            with self.assertRaises(frappe.ValidationError) as ctx:
                RAW_SYNC_ORDER(**SEND_ARGS, table="T1", order_type="Dine In")

        send.assert_not_called()
        self.assertIn("still in progress", str(ctx.exception))
