# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# See license.txt

"""Unit tests for button_permission API module.

Tests the cancel_check() function which determines whether the current user
has permission to cancel a POS Invoice.
"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api.button_permission import cancel_check

PATCH_TARGET = "ury.ury.api.button_permission.frappe.has_permission"


class TestCancelCheckPermission(FrappeTestCase):
	"""Test cancel_check() permission verification (mocked permission layer)."""

	@patch(PATCH_TARGET)
	def test_returns_true_when_user_has_cancel_permission(self, mock_has_permission):
		mock_has_permission.return_value = True
		self.assertIs(cancel_check(), True)
		mock_has_permission.assert_called_once_with("POS Invoice", "cancel")

	@patch(PATCH_TARGET)
	def test_returns_false_when_user_lacks_cancel_permission(self, mock_has_permission):
		mock_has_permission.return_value = False
		self.assertIs(cancel_check(), False)
		mock_has_permission.assert_called_once_with("POS Invoice", "cancel")

	@patch(PATCH_TARGET)
	def test_does_not_request_throw(self, mock_has_permission):
		"""cancel_check must not ask the permission layer to raise on denial."""
		mock_has_permission.return_value = False
		cancel_check()
		self.assertFalse(mock_has_permission.call_args.kwargs.get("throw", False))
		self.assertNotIn("raise_exception", mock_has_permission.call_args.kwargs)

	@patch(PATCH_TARGET)
	def test_returns_strict_bool_for_truthy_and_falsy_results(self, mock_has_permission):
		"""Callers compare with `=== true`, so the result is always a real bool."""
		for raw, expected in ((1, True), ("yes", True), (0, False), (None, False), ("", False)):
			mock_has_permission.return_value = raw
			self.assertIs(cancel_check(), expected, msg=f"raw={raw!r}")

	@patch(PATCH_TARGET)
	def test_permission_checked_once_per_call(self, mock_has_permission):
		mock_has_permission.return_value = True
		cancel_check()
		cancel_check()
		self.assertEqual(mock_has_permission.call_count, 2)

	@patch(PATCH_TARGET)
	def test_unexpected_exception_propagates(self, mock_has_permission):
		mock_has_permission.side_effect = Exception("Unexpected error in permission check")
		with self.assertRaises(Exception):
			cancel_check()


class TestCancelCheckRealPermission(FrappeTestCase):
	"""Real (non-mocked) role-permission evaluation of cancel_check()."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.roleless_user = cls._make_user("p4r4-roleless-cancelcheck@ury.test", [])
		# Accounts Manager carries POS Invoice cancel in ERPNext's standard DocPerm.
		cls.cancel_user = cls._make_user("cancelcheck-accounts-manager@ury.test", ["Accounts Manager"])

	@staticmethod
	def _make_user(email, roles):
		if frappe.db.exists("User", email):
			frappe.delete_doc("User", email, force=True, ignore_permissions=True)
		return frappe.get_doc(
			{
				"doctype": "User",
				"email": email,
				"first_name": email.split("@")[0],
				"send_welcome_email": 0,
				"enabled": 1,
				"roles": [{"role": r} for r in roles],
			}
		).insert(ignore_permissions=True)

	def tearDown(self):
		frappe.set_user("Administrator")

	def test_roleless_user_denied(self):
		frappe.set_user(self.roleless_user.name)
		self.assertIs(cancel_check(), False)

	def test_user_with_cancel_role_allowed(self):
		frappe.set_user(self.cancel_user.name)
		self.assertIs(cancel_check(), True)

	def test_administrator_allowed(self):
		frappe.set_user("Administrator")
		self.assertIs(cancel_check(), True)

	def test_denial_does_not_queue_messages(self):
		"""A denied check must not leave a msgprint for the client (print_logs off)."""
		frappe.set_user(self.roleless_user.name)
		frappe.local.message_log = []
		cancel_check()
		self.assertEqual(frappe.local.message_log, [])
