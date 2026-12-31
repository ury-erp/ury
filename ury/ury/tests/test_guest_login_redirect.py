"""A guest on /ury or /mosaic is sent to /login with a 302 that brings them back to the page they asked for."""

from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.www import mosaic as mosaic_page
from ury.www import ury as ury_page


class TestGuestLoginRedirect(FrappeTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.local.flags.redirect_location = None

	def _get_context(self, page, path):
		with patch.object(frappe.local, "request", SimpleNamespace(path=path), create=True):
			return page.get_context(frappe._dict())

	def assert_guest_redirect(self, page, path, expected_location):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.Redirect) as cm:
			self._get_context(page, path)
		self.assertEqual(cm.exception.http_status_code, 302)
		self.assertEqual(frappe.local.flags.redirect_location, expected_location)

	def test_guest_on_ury_is_sent_to_login_and_back(self):
		self.assert_guest_redirect(ury_page, "/ury", "/login?redirect-to=%2Fury")
		self.assert_guest_redirect(
			ury_page, "/ury/production-board", "/login?redirect-to=%2Fury%2Fproduction-board"
		)

	def test_guest_on_mosaic_is_sent_to_login_and_back(self):
		self.assert_guest_redirect(mosaic_page, "/mosaic", "/login?redirect-to=%2Fmosaic")
		self.assert_guest_redirect(mosaic_page, "/mosaic/kitchen", "/login?redirect-to=%2Fmosaic%2Fkitchen")

	def test_signed_in_user_gets_mosaic(self):
		context = self._get_context(mosaic_page, "/mosaic")
		self.assertIsNone(frappe.local.flags.redirect_location)
		self.assertTrue(context.csrf_token)
