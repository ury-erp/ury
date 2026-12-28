import os
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.www import urypos


class TestUryposPage(FrappeTestCase):
	def test_page_gets_a_csrf_token(self):
		with patch("frappe.sessions.get_csrf_token", return_value="token-1") as get_token:
			context = urypos.get_context(frappe._dict())

		get_token.assert_called_once_with()
		self.assertEqual(context.csrf_token, "token-1")

	def test_page_disables_caching(self):
		self.assertEqual(urypos.no_cache, 1)

	def test_template_uses_that_token(self):
		path = os.path.join(frappe.get_app_path("ury"), "..", "urypos", "index.html")
		with open(path) as template:
			self.assertIn("window.csrf_token = '{{ csrf_token }}';", template.read())
