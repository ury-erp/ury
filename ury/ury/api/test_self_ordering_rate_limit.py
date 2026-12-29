# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Guest calls that create or send something are rate limited; reads are not."""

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

    def test_staff_pin_attempts_are_limited_per_device(self):
        self._assert_limit(
            10, self_ordering.assign_device_table,
            device_id=frappe.generate_hash(length=10), device_credential="x", staff_pin="0000", table="x",
        )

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
