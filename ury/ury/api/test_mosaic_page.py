from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.www import mosaic


class TestMosaicPage(FrappeTestCase):
	def test_page_gets_a_csrf_token(self):
		with patch("frappe.sessions.get_csrf_token", return_value="token-1") as get_token:
			context = mosaic.get_context(frappe._dict())

		get_token.assert_called_once_with()
		self.assertEqual(context.csrf_token, "token-1")

	def test_page_is_not_cached_between_sessions(self):
		self.assertEqual(mosaic.no_cache, 1)
