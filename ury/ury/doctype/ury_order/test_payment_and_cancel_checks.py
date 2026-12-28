"""make_invoice() takes only a POS Profile of the bill's branch."""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.doctype.ury_order.ury_order import _check_payment_profile

ORDER = "ury.ury.doctype.ury_order.ury_order"


def _bill(docstatus=1, consolidated_invoice=None, branch="Branch A"):
	doc = MagicMock()
	doc.name = "POS-INV-001"
	doc.branch = branch
	doc.docstatus = docstatus
	doc.consolidated_invoice = consolidated_invoice
	doc.restaurant_table = None
	doc.custom_merged_pos_invoice = None
	return doc


class TestPaymentProfile(FrappeTestCase):
	def check(self, profile_branch, saved_branch="Branch A"):
		branches = {"POS Invoice": saved_branch, "POS Profile": profile_branch}
		with patch(f"{ORDER}.frappe.db.get_value", side_effect=lambda doctype, *a: branches[doctype]):
			_check_payment_profile("Profile", _bill(docstatus=0, branch="Branch B"))

	def test_profile_of_the_bills_branch_is_accepted(self):
		self.check("Branch A")

	def test_profile_of_another_branch_is_refused(self):
		# The loaded bill says Branch B, as it does when a Branch B user pays it.
		with self.assertRaises(frappe.PermissionError):
			self.check("Branch B")
