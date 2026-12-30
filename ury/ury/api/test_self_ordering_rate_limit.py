# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Guest calls that create or send something are rate limited; reads are not."""

import base64
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api import self_ordering


class TestSelfOrderingRateLimit(FrappeTestCase):
    def setUp(self):
        self.addCleanup(frappe.db.rollback)
        previous = (frappe.local.request if hasattr(frappe.local, "request") else None,
            getattr(frappe.local, "request_ip", None), frappe.local.form_dict)
        self.addCleanup(self._restore, *previous)
        frappe.local.request = frappe._dict(method="POST", path="/")
        frappe.local.request_ip = "203.0.113.1"

    def _restore(self, request, ip, form_dict):
        frappe.local.request, frappe.local.request_ip, frappe.local.form_dict = request, ip, form_dict

    def _call(self, method, **kwargs):
        """Error a guest call ends with; made-up credentials are always refused."""
        frappe.local.form_dict = frappe._dict(kwargs)
        try:
            method(**kwargs)
        except Exception as e:
            frappe.clear_messages()
            return type(e)

    def _assert_limit(self, limit, method, **kwargs):
        for _ in range(limit):
            self.assertIsNot(self._call(method, **kwargs), frappe.RateLimitExceededError)
        self.assertIs(self._call(method, **kwargs), frappe.RateLimitExceededError)

    def test_opening_a_link_is_limited_per_link(self):
        token = frappe.generate_hash(length=20)
        self._assert_limit(30, self_ordering.get_ordering_context, token=token)
        other = self._call(self_ordering.get_ordering_context, token=frappe.generate_hash(length=20))
        self.assertIsNot(other, frappe.RateLimitExceededError)

    def test_session_writes_are_limited(self):
        cases = [
            (10, self_ordering.add_customer_items, {"items": "[]"}),
            (10, self_ordering.request_bill, {}),
            (5, self_ordering.create_payment_request, {}),
            (5, self_ordering.share_payment_link, {"recipient": "x"}),
        ]
        for limit, method, extra in cases:
            with self.subTest(method=method.__name__):
                self._assert_limit(limit, method, session=frappe.generate_hash(length=20), **extra)
                other = self._call(method, session=frappe.generate_hash(length=20), **extra)
                self.assertIsNot(other, frappe.RateLimitExceededError)

    def test_each_device_has_its_own_start_limit(self):
        first = {"device_id": frappe.generate_hash(length=10), "device_credential": "x"}
        self._assert_limit(30, self_ordering.get_ordering_context, **first)
        other = self._call(
            self_ordering.get_ordering_context,
            device_id=frappe.generate_hash(length=10),
            device_credential="x",
        )
        self.assertIsNot(other, frappe.RateLimitExceededError)

    def test_an_altered_link_is_refused(self):
        raw = "Profile|T1|signature"
        issued = base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")
        with patch.object(self_ordering, "_get_profile_secret") as secret:
            for altered in (issued + ".", issued + "=", issued[:4] + "!" + issued[4:]):
                self.assertIs(
                    self._call(self_ordering._verify_qr_token, token=altered), frappe.PermissionError
                )
            secret.assert_not_called()

    def _assign(self, device, pin):
        return self._call(
            self_ordering.assign_device_table,
            device_id=device,
            device_credential="x",
            staff_pin=pin,
            table="T1",
        )

    def _assignable_devices(self):
        """Any device id is accepted, with PIN 4321 and table T1 in the branch."""
        profile = frappe._dict(name="P", branch="B")
        values = {"table_mode": "Selectable", "staff_pin": "4321", "branch": "B"}
        for patcher in (
            patch.object(
                self_ordering,
                "_resolve_device",
                lambda device_id, credential: (profile, None, "Table Tablet", device_id, "Tablet"),
            ),
            patch.object(frappe.db, "get_value", lambda dt, name, field, *a, **k: values[field]),
            patch.object(frappe.db, "exists", lambda *a, **k: True),
            patch.object(self_ordering, "_open_session", lambda *a, **k: ("session", None)),
            patch.object(self_ordering, "_ordering_context_response", lambda *a: {}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_correct_pins_are_never_limited(self):
        self._assignable_devices()
        device = frappe.generate_hash(length=10)
        self.assertEqual({self._assign(device, "4321") for _ in range(30)}, {None})

    def test_wrong_pins_are_limited_per_device(self):
        self._assignable_devices()
        device = frappe.generate_hash(length=10)
        for _ in range(10):
            self.assertIs(self._assign(device, "0000"), frappe.PermissionError)
        self.assertIs(self._assign(device, "0000"), frappe.RateLimitExceededError)
        # a correct guess does not get through once the device is held
        self.assertIs(self._assign(device, "4321"), frappe.RateLimitExceededError)
        self.assertIsNone(self._assign(frappe.generate_hash(length=10), "4321"))

    def test_reads_are_not_limited(self):
        session = frappe.generate_hash(length=20)
        for method, extra in (
            (self_ordering.get_customer_menu, {}),
            (self_ordering.get_customer_availability, {"item_code": "x"}),
            (self_ordering.get_order_status, {}),
        ):
            with self.subTest(method=method.__name__):
                errors = {self._call(method, session=session, **extra) for _ in range(40)}
                self.assertNotIn(frappe.RateLimitExceededError, errors)
