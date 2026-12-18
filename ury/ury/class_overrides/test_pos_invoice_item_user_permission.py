from unittest.mock import patch

import frappe
from frappe.permissions import has_user_permission
from frappe.tests.utils import FrappeTestCase

OWN_EMPLOYEE = "HR-EMP-OWN"
OTHER_EMPLOYEE = "HR-EMP-OTHER"
USER_PERMISSIONS = "frappe.core.doctype.user_permission.user_permission.get_user_permissions"


def _employee_only_permissions(user=None):
	return {"Employee": [{"doc": OWN_EMPLOYEE, "applicable_for": None, "is_default": 0}]}


class TestPOSInvoiceItemUserPermission(FrappeTestCase):
	def test_item_employee_field_skips_user_permissions(self):
		field = frappe.get_meta("POS Invoice Item").get_field("custom_entered_by_employee")
		self.assertTrue(field.ignore_user_permissions)

	def test_user_limited_to_own_employee_can_read_orders_entered_by_others(self):
		invoice = frappe.get_doc(
			{
				"doctype": "POS Invoice",
				"name": "TEST-POS-INV-ITEM-EMP",
				"items": [{"doctype": "POS Invoice Item", "custom_entered_by_employee": OTHER_EMPLOYEE}],
			}
		)
		with patch(USER_PERMISSIONS, side_effect=_employee_only_permissions):
			self.assertTrue(has_user_permission(invoice, "cashier@example.com"))

	def test_target_captain_can_open_order_after_captain_transfer(self):
		"""captain_transfer() moves only `waiter`; the items keep the first captain's Employee."""
		invoice = frappe.get_doc(
			{
				"doctype": "POS Invoice",
				"name": "TEST-POS-INV-CAPTAIN-TRANSFER",
				"waiter": "captain_b@example.com",
				"custom_waiter_employee": OTHER_EMPLOYEE,
				"items": [{"doctype": "POS Invoice Item", "custom_entered_by_employee": OTHER_EMPLOYEE}],
			}
		)
		field = frappe.get_meta("POS Invoice Item").get_field("custom_entered_by_employee")
		with patch(USER_PERMISSIONS, side_effect=_employee_only_permissions):
			for ptype in ("read", "write"):
				self.assertTrue(has_user_permission(invoice, "captain_b@example.com", ptype=ptype))

			# Without the flag the target captain is locked out of their own order.
			with patch.object(field, "ignore_user_permissions", 0):
				self.assertFalse(has_user_permission(invoice, "captain_b@example.com", ptype="read"))
