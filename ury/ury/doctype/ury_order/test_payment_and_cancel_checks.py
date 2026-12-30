"""make_invoice() takes only a POS Profile of the bill's branch, and a paid bill
is cancelled only by a manager, with a reason, before its shift closes.

Mock-based, matching the other cancel_order tests in test_ury_order.py.
"""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.doctype.ury_order.ury_order import (
	_check_payment_profile,
	can_cancel_order,
	cancel_kot,
	cancel_order,
	guard_paid_cancel,
)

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


@patch(f"{ORDER}.release_order_reservations")
@patch(f"{ORDER}.cancel_kot")
@patch(f"{ORDER}.getBranch", return_value="Branch A")
@patch(f"{ORDER}.frappe.has_permission", return_value=True)
class TestCancelPaidBill(FrappeTestCase):
	def cancel(self, bill, roles, reason="wrong bill", in_closing=False):
		with patch(f"{ORDER}.frappe.get_doc", return_value=bill), patch(
			f"{ORDER}.frappe.get_roles", return_value=roles
		), patch(f"{ORDER}.frappe.db.exists", return_value=in_closing):
			cancel_order(bill.name, reason)

	def assert_refused(self, bill, roles, error=frappe.PermissionError, **kwargs):
		with self.assertRaises(error):
			self.cancel(bill, roles, **kwargs)
		bill.cancel.assert_not_called()

	def test_cashier_cannot_cancel_a_paid_bill(self, _perm, _branch, cancel_kot, _release):
		self.assert_refused(_bill(), ["URY Cashier"])
		cancel_kot.assert_not_called()

	def test_manager_cancels_a_paid_bill(self, *_):
		for role in ("URY Manager", "Restaurant Manager", "Accounts Manager"):
			bill = _bill()
			self.cancel(bill, [role])
			bill.cancel.assert_called_once()

	def test_cashier_still_cancels_an_unpaid_order(self, *_):
		bill = _bill(docstatus=0)
		with patch(f"{ORDER}._fill_full_payment"):
			self.cancel(bill, ["URY Cashier"])
		bill.cancel.assert_called_once()

	def test_reason_is_required(self, *_):
		for reason in ("", "  ", None):
			self.assert_refused(_bill(), ["URY Manager"], error=frappe.ValidationError, reason=reason)

	def test_consolidated_bill_cannot_be_cancelled(self, *_):
		self.assert_refused(_bill(consolidated_invoice="SINV-1"), ["URY Manager"])

	def test_bill_in_a_closed_shift_cannot_be_cancelled(self, *_):
		self.assert_refused(_bill(), ["URY Manager"], in_closing=True)

	def offered(self, bill, role, has_branch=True):
		exists = lambda doctype, *a, **k: has_branch if doctype == "URY User" else False
		with patch(f"{ORDER}.frappe.get_doc", return_value=bill), patch(
			f"{ORDER}.frappe.db.exists", side_effect=exists
		), patch(f"{ORDER}.frappe.get_roles", return_value=[role]), patch(
			f"{ORDER}.frappe.session", frappe._dict(user="staff@example.com")
		):
			return can_cancel_order(bill.name)

	def test_screens_are_told_the_same(self, *_):
		self.assertIs(self.offered(_bill(), "URY Cashier"), False)
		self.assertIs(self.offered(_bill(), "URY Manager"), True)
		self.assertIs(self.offered(_bill(docstatus=0), "URY Cashier"), True)
		self.assertIs(self.offered(_bill(docstatus=2), "URY Manager"), False)

	def test_cancel_is_not_offered_without_ticket_permission(self, has_permission, *_):
		has_permission.side_effect = lambda doctype, *a, **k: doctype != "URY KOT"
		self.assertIs(self.offered(_bill(), "Accounts Manager"), False)

	def test_cancel_is_not_offered_to_a_user_without_a_branch(self, *_):
		self.assertIs(self.offered(_bill(), "System Manager", has_branch=False), False)


class TestCancelOutsideCancelOrder(FrappeTestCase):
	"""frappe.client.cancel and the Desk cancel call skip cancel_order()."""

	def guard(self, roles, bill):
		with patch(f"{ORDER}.frappe.get_roles", return_value=roles), patch(
			f"{ORDER}.frappe.db.exists", return_value=None
		):
			guard_paid_cancel(bill)

	def test_cashier_is_refused(self):
		with self.assertRaises(frappe.PermissionError):
			self.guard(["URY Cashier"], _bill())

	def test_manager_is_allowed(self):
		self.guard(["URY Manager"], _bill())

	def test_closed_shift_is_refused_for_a_manager(self):
		with self.assertRaises(frappe.PermissionError):
			self.guard(["URY Manager"], _bill(consolidated_invoice="SINV-1"))

	def test_unpaid_order_cancelled_by_cancel_order_passes(self):
		frappe.flags.ury_cancel_unpaid = "POS-INV-001"
		try:
			self.guard(["URY Cashier"], _bill())
		finally:
			frappe.flags.ury_cancel_unpaid = None


class TestCancelTickets(FrappeTestCase):
	@patch(f"{ORDER}.process_items_for_cancel_kot")
	@patch(f"{ORDER}.frappe.db.get_list", return_value=[frappe._dict(name="KOT-001")])
	@patch(f"{ORDER}.frappe.db.exists", return_value=True)
	def test_tickets_are_cancelled_for_a_manager_without_ticket_rights(self, _exists, _list, _process):
		bill, profile, kot = _bill(docstatus=0), MagicMock(custom_kot_naming_series="KOT-"), MagicMock()
		bill.items = []
		kot.flags = frappe._dict()
		docs = {"POS Invoice": bill, "POS Profile": profile, "URY KOT": kot}
		with patch(f"{ORDER}.frappe.get_doc", side_effect=lambda doctype, name: docs[doctype]):
			cancel_kot(bill.name)

		self.assertTrue(kot.flags.ignore_permissions)
		kot.save.assert_called_once()
