"""/mosaic gets the signed-in user's own CSRF token and is never kept in the shared page cache."""

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.www import mosaic as mosaic_page


class TestMosaicPage(FrappeTestCase):
	def test_page_is_not_cached(self):
		self.assertEqual(mosaic_page.no_cache, 1)

	def test_context_carries_session_csrf_token(self):
		frappe.local.session.data.pop("csrf_token", None)
		context = mosaic_page.get_context(frappe._dict())
		self.assertTrue(context.csrf_token)
		self.assertEqual(context.csrf_token, frappe.session.data.csrf_token)
