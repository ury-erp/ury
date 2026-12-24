from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api.realtime import publish_to_branch, publish_to_invoice_branch
from ury.ury.hooks.ury_pos_invoice import ro_reload_submit

MODULE = "ury.ury.api.realtime"



def direct_publish(branch_or_invoice, event, message=None, **kwargs):
	"""Stand-in for the branch helpers, so other tests can assert what was published."""
	frappe.publish_realtime(event, message, **kwargs)


@patch(f"{MODULE}.frappe.publish_realtime")
@patch(f"{MODULE}.frappe.get_all", return_value=["cashier@a.com", "chef@a.com"])
class TestBranchRealtime(FrappeTestCase):
	def test_sends_only_to_branch_users(self, get_all, publish):
		publish_to_branch("Branch A", "event", {"x": 1})

		self.assertEqual(get_all.call_args.kwargs["filters"], {"parent": "Branch A", "parenttype": "Branch"})
		self.assertEqual([c.kwargs["user"] for c in publish.call_args_list], ["cashier@a.com", "chef@a.com"])

	def test_order_reload_is_not_sent_site_wide(self, get_all, publish):
		ro_reload_submit(frappe._dict(name="INV-1", branch="Branch A"), None)

		self.assertTrue(publish.call_args_list)
		self.assertTrue(all(c.kwargs.get("user") for c in publish.call_args_list))

	def test_missing_invoice_sends_nothing(self, get_all, publish):
		get_all.return_value = []
		publish_to_invoice_branch(None, "event", {})

		publish.assert_not_called()
