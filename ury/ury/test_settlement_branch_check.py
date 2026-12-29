from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.doctype.ury_order import ury_order
from ury.ury_pos import api


class TestSettlementBranchCheck(FrappeTestCase):
	def setUp(self):
		self.bill = frappe._dict(branch="Other", docstatus=0, custom_merged_pos_invoice=None)

	def test_submit_refuses_another_branch(self):
		with patch("frappe.get_doc", return_value=self.bill), patch.object(api, "getBranch", return_value="Mine"), patch.object(
			ury_order, "_submit_and_release_tables"
		) as submit:
			with self.assertRaises(frappe.PermissionError):
				ury_order.submit_order_invoice("A")
		submit.assert_not_called()

	def test_merge_refuses_another_branch(self):
		with patch("frappe.get_doc", return_value=self.bill), patch.object(api, "getBranch", return_value="Mine"), patch(
			"frappe.has_permission", return_value=True
		):
			with self.assertRaises(frappe.PermissionError):
				api.merge_bills("A", "B")

	def test_own_branch_is_allowed(self):
		with patch.object(api, "getBranch", return_value="Other"):
			api.require_own_branch(self.bill)

	def test_bill_without_a_branch_is_allowed(self):
		with patch.object(api, "getBranch", return_value="Mine"):
			api.require_own_branch(frappe._dict(branch=None))
