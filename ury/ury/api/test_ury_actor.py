"""A request must not be able to record an action under another user's name."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api import (
	ury_issue_authorization,
	ury_kot_cancellation_service,
	ury_mto_fulfilment_service,
	ury_preproduced_fulfilment_service,
	ury_reservation_service,
	ury_stock_service,
	ury_wastage,
)
from ury.ury.api.ury_actor import resolve_actor

USER = "waiter1@example.com"
OTHER = "manager1@example.com"


def signed_in_as(user):
	return patch.dict(frappe.local.session, {"user": user})


class TestUryActor(FrappeTestCase):
	def test_signed_in_user_is_used(self):
		with signed_in_as(USER):
			self.assertEqual(resolve_actor(), USER)
			self.assertEqual(resolve_actor(USER), USER)

	def test_another_name_is_refused(self):
		with signed_in_as(USER):
			with self.assertRaises(frappe.PermissionError):
				resolve_actor(OTHER)

	def test_administrator_may_name_another_user(self):
		with signed_in_as("Administrator"):
			self.assertEqual(resolve_actor(OTHER), OTHER)

	def test_every_endpoint_refuses_another_name(self):
		"""Each call stops at the name, before it reads or writes anything."""
		calls = (
			(ury_issue_authorization.create_issue_authorization, ("P", "D", "I", 1)),
			(ury_kot_cancellation_service.cancel_before_start, ("K",)),
			(ury_kot_cancellation_service.cancel_after_start, ("K",)),
			(ury_kot_cancellation_service.cancel_after_ready, ("K",)),
			(ury_kot_cancellation_service.resolve_cancellation_disposition, ("K", "R", "waste", 1)),
			(ury_mto_fulfilment_service.fulfil_mto_order, ("K", "I", 1, "R")),
			(ury_preproduced_fulfilment_service.fulfil_preproduced_order, ("K", "I", 1, "R")),
			(ury_reservation_service.create_reservation, ("I", 1, "W", "B", "C", "O")),
			(ury_stock_service.transfer_to_department, ("A", 1)),
			(ury_stock_service.receive_at_department, ("M", 1)),
			(ury_stock_service.return_to_central_store, ("A", 1)),
			(ury_wastage.capture_wastage, ("A", 1, "Other")),
			(ury_wastage.approve_wastage, ("W",)),
			(ury_wastage.reject_wastage, ("W",)),
		)
		with signed_in_as(USER), patch.object(
			ury_kot_cancellation_service, "_require_execution_doctype"
		), patch.object(ury_kot_cancellation_service, "_require_kot"), patch.object(
			ury_kot_cancellation_service, "require_cancel_kot_manager"
		):
			for function, args in calls:
				with self.subTest(function=function.__name__):
					with self.assertRaisesRegex(frappe.PermissionError, "another user"):
						function(*args, actor=OTHER)
