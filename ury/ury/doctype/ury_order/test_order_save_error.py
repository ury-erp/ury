"""A failed order save must tell the cashier why, and leave a log."""

import unittest
from unittest.mock import patch

import frappe

from ury.ury.doctype.ury_order.ury_order import _throw_order_save_error


class TestOrderSaveError(unittest.TestCase):
	def test_permission_error_gives_a_reason_and_is_logged(self):
		with patch.object(frappe, "log_error") as log_error:
			with self.assertRaisesRegex(frappe.ValidationError, "do not have access"):
				_throw_order_save_error(frappe.PermissionError())
		log_error.assert_called_once()
		self.assertTrue(log_error.call_args.kwargs["defer_insert"])

	def test_validation_error_keeps_its_message_and_is_not_logged(self):
		with patch.object(frappe, "log_error") as log_error:
			with self.assertRaisesRegex(frappe.ValidationError, "Item is disabled"):
				_throw_order_save_error(frappe.ValidationError("Item is disabled"))
		log_error.assert_not_called()

	def test_unexpected_error_without_text_shows_its_type(self):
		with patch.object(frappe, "log_error"):
			with self.assertRaisesRegex(frappe.ValidationError, "KeyError"):
				_throw_order_save_error(KeyError())
