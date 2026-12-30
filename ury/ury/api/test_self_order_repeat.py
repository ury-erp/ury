"""add_customer_items() adds the items once per request_id."""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api.self_ordering import add_customer_items

API = "ury.ury.api.self_ordering"
ORDER = "ury.ury.doctype.ury_order.ury_order"
ITEMS = [{"item": "Sandwich", "qty": 1}]


def _session(name, touch=True):
	session = MagicMock(table="T1", invoice=None)
	session.name = name
	return session


@patch(f"{API}._sanitize_invoice_for_customer", side_effect=lambda invoice: invoice.name)
@patch(f"{API}._add_customer_items")
@patch(f"{API}._resolve_session", side_effect=_session)
class TestSelfOrderRepeat(FrappeTestCase):
	def setUp(self):
		self.request_id = frappe.generate_hash(length=20)

	def send(self, session="SESSION-A", request_id=None):
		bill = MagicMock()
		bill.name = "POS-INV-001"
		with patch(f"{ORDER}._recorded_invoice", side_effect=lambda key, open_only: bill if frappe.cache.get_value(key) else None):
			return add_customer_items(session, ITEMS, request_id)

	def added_by(self, add, *sends):
		add.return_value = MagicMock()
		add.return_value.name = "POS-INV-001"
		for send in sends:
			self.assertEqual(self.send(**send), "POS-INV-001")
		return add.call_count

	def test_repeat_adds_nothing(self, _resolve, add, _clean):
		send = {"request_id": self.request_id}
		self.assertEqual(self.added_by(add, send, send), 1)

	def test_new_request_id_adds_again(self, _resolve, add, _clean):
		self.assertEqual(self.added_by(add, {"request_id": self.request_id}, {"request_id": self.request_id + "2"}), 2)

	def test_old_app_without_request_id_adds_each_time(self, _resolve, add, _clean):
		self.assertEqual(self.added_by(add, {}, {}), 2)

	def test_another_guest_with_the_same_id_is_not_affected(self, _resolve, add, _clean):
		sends = [{"session": name, "request_id": self.request_id} for name in ("SESSION-A", "SESSION-B")]
		self.assertEqual(self.added_by(add, *sends), 2)

	def test_failed_send_can_be_sent_again(self, _resolve, add, _clean):
		add.side_effect = frappe.ValidationError
		with self.assertRaises(frappe.ValidationError):
			self.send(request_id=self.request_id)
		add.side_effect = None
		self.assertEqual(self.added_by(add, {"request_id": self.request_id}), 2)

	def test_bad_request_id_is_refused(self, _resolve, add, _clean):
		for request_id in ("x" * 65, 12, ["a"]):
			with self.assertRaises(frappe.ValidationError):
				self.send(request_id=request_id)
		add.assert_not_called()
