from unittest.mock import ANY, MagicMock, patch, mock_open, PropertyMock
import base64

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api.ury_print import (
	network_printing,
	select_network_printer,
	qz_print_update,
	print_pos_page,
	qz_certificate,
	signature_promise,
	QZ_SIGNING_ROLES,
	_get_qz_private_key,
	_mark_invoice_printed,
	get_bill_print_copies as get_bill_print_copies_api,
)
from ury.ury.api.test_realtime import direct_publish


def _own_counter(case):
	"""The bill is on a counter the user sees."""
	patcher = patch("ury.ury.api.ury_print.check_counter_access")
	patcher.start()
	case.addCleanup(patcher.stop)


class TestNetworkPrinting(FrappeTestCase):
	def setUp(self):
		_own_counter(self)

	@patch("ury.ury.api.ury_print.validate_print_permission")
	@patch("ury.ury.api.ury_print.frappe.get_doc")
	def test_network_printing_success(
		self, mock_get_doc, mock_validate_permission
	):
		"""A successful engine result gains the invoice key and triggers manufacture."""
		mock_printer_doc = MagicMock()
		mock_printer_doc.print_doc.return_value = {
			"status": "Success",
			"cups_job_id": 123,
		}
		mock_get_doc.side_effect = [MagicMock(), mock_printer_doc]

		with patch(
			"ury.ury.api.ury_fulfilment_posting_service.trigger_manufacture_on_bill_print"
		) as mock_trigger:
			result = network_printing("POS Invoice", "INV-001", "Printer-1")

		self.assertEqual(result, "Success")
		self.assertEqual(result["invoice"], "INV-001")
		mock_trigger.assert_called_once_with("INV-001")

		print_doc_kwargs = mock_printer_doc.print_doc.call_args[1]
		self.assertEqual(print_doc_kwargs["job_type"], "BILL")
		self.assertEqual(print_doc_kwargs["doctype"], "POS Invoice")
		self.assertEqual(print_doc_kwargs["name"], "INV-001")
		self.assertEqual(print_doc_kwargs["extra_metadata"]["invoice"], "INV-001")
		self.assertIn("job_owner", print_doc_kwargs["extra_metadata"])

	@patch("ury.ury.api.ury_print.validate_print_permission")
	@patch("ury.ury.api.ury_print.frappe.get_doc")
	def test_network_printing_failure(
		self, mock_get_doc, mock_validate_permission
	):
		"""A failed engine result is returned without triggering manufacture."""
		mock_printer_doc = MagicMock()
		mock_printer_doc.print_doc.return_value = {
			"status": "Failure",
			"message": "printer offline",
		}
		mock_get_doc.side_effect = [MagicMock(), mock_printer_doc]

		with patch(
			"ury.ury.api.ury_fulfilment_posting_service.trigger_manufacture_on_bill_print"
		) as mock_trigger:
			result = network_printing("POS Invoice", "INV-001", "Printer-1")

		self.assertEqual(result, "Failure")
		self.assertNotIn("invoice", result)
		mock_trigger.assert_not_called()

	@patch("ury.ury.api.ury_print.validate_print_permission")
	@patch("ury.ury.api.ury_print.frappe.get_doc")
	def test_network_printing_non_dict_result_passthrough(
		self, mock_get_doc, mock_validate_permission
	):
		"""Non-dict engine results are returned unchanged (no PrintResult wrap)."""
		mock_printer_doc = MagicMock()
		mock_printer_doc.print_doc.return_value = "Success"
		mock_get_doc.side_effect = [MagicMock(), mock_printer_doc]

		result = network_printing("POS Invoice", "INV-001", "Printer-1")

		self.assertEqual(result, "Success")
		self.assertIsInstance(result, str)


class TestSelectNetworkPrinter(FrappeTestCase):
	def setUp(self):
		_own_counter(self)

	@patch("ury.ury.api.ury_print.network_printing")
	@patch("ury.ury.api.ury_print.frappe.get_all")
	@patch("ury.ury.api.ury_print.frappe.db.get_value")
	@patch("ury.ury.api.ury_print.frappe.get_doc")
	def test_select_network_printer_uses_room_printers(
		self, mock_get_doc, mock_db_get_value, mock_get_all, mock_network_printing
	):
		"""Test that select_network_printer uses room printers if table has room."""
		mock_invoice = MagicMock()
		mock_invoice.restaurant_table = "T-01"
		mock_get_doc.return_value = mock_invoice

		mock_db_get_value.side_effect = [
			"T-01",  # table from invoice
			"Room-1",  # room from table
			"Standard",  # print_format from POS Profile
		]

		mock_get_all.return_value = [
			frappe._dict({"printer": "Room Printer 1"}),
			frappe._dict({"printer": "Room Printer 2"}),
		]

		mock_network_printing.return_value = "Success"

		result = select_network_printer("POS-1", "INV-001")

		self.assertEqual(result, "Success")
		self.assertEqual(mock_network_printing.call_count, 2)

	@patch("ury.ury.api.ury_print.network_printing")
	@patch("ury.ury.api.ury_print.frappe.get_all")
	@patch("ury.ury.api.ury_print.frappe.db.get_value")
	@patch("ury.ury.api.ury_print.frappe.get_doc")
	def test_select_network_printer_no_printers_found(
		self, mock_get_doc, mock_db_get_value, mock_get_all, mock_network_printing
	):
		"""Test that select_network_printer returns None when no printers found."""
		mock_invoice = MagicMock()
		mock_invoice.restaurant_table = "T-01"
		mock_get_doc.return_value = mock_invoice

		mock_db_get_value.side_effect = ["T-01", "Room-1", "Standard"]
		mock_get_all.return_value = []

		result = select_network_printer("POS-1", "INV-001")

		self.assertIsNone(result)
		mock_network_printing.assert_not_called()

	@patch("ury.ury.api.ury_print.network_printing")
	@patch("ury.ury.api.ury_print.frappe.get_all")
	@patch("ury.ury.api.ury_print.frappe.db.get_value")
	@patch("ury.ury.api.ury_print.frappe.get_doc")
	def test_select_network_printer_uses_pos_profile_printers(
		self, mock_get_doc, mock_db_get_value, mock_get_all, mock_network_printing
	):
		"""Test that select_network_printer uses POS profile printers if no table."""
		mock_invoice = MagicMock()
		mock_invoice.restaurant_table = None
		mock_get_doc.return_value = mock_invoice

		mock_db_get_value.return_value = "Standard"

		mock_get_all.return_value = [
			frappe._dict({"printer": "POS Printer 1"}),
		]

		mock_network_printing.return_value = "Success"

		result = select_network_printer("POS-1", "INV-001")

		self.assertEqual(result, "Success")
		mock_network_printing.assert_called_once()

	@patch("ury.ury.api.ury_print.frappe.has_permission")
	@patch("ury.ury.api.ury_print.frappe.get_doc")
	def test_select_network_printer_permission_denied(
		self, mock_get_doc, mock_has_permission
	):
		"""Test that select_network_printer throws on permission denied."""
		mock_invoice = MagicMock()
		mock_get_doc.return_value = mock_invoice
		mock_has_permission.return_value = False

		with self.assertRaises(frappe.PermissionError):
			select_network_printer("POS-1", "INV-001")


class TestQzPrintUpdate(FrappeTestCase):
	def setUp(self):
		_own_counter(self)

	@patch("ury.ury.api.ury_print.frappe.db.set_value")
	@patch("ury.ury.api.ury_print.frappe.db.get_value")
	@patch("ury.ury.api.ury_print.frappe.get_doc")
	def test_qz_print_update_without_table(
		self, mock_get_doc, mock_db_get_value, mock_db_set_value
	):
		"""Test qz_print_update when invoice has no table."""
		mock_invoice = MagicMock()
		mock_get_doc.return_value = mock_invoice

		# table lookup, prior invoice_printed read by the helper, post-update validation
		mock_db_get_value.side_effect = [None, 0, 1]

		result = qz_print_update("INV-001")

		self.assertEqual(result, {"status": "Success"})
		mock_db_set_value.assert_called_once()

	@patch("ury.ury.api.ury_print.frappe.db.set_value")
	@patch("ury.ury.api.ury_print.frappe.db.get_value")
	@patch("ury.ury.api.ury_print.frappe.get_doc")
	def test_qz_print_update_with_table_and_invoice_not_printed(
		self, mock_get_doc, mock_db_get_value, mock_db_set_value
	):
		"""Test qz_print_update with table when invoice_printed is 0."""
		mock_invoice = MagicMock()
		mock_get_doc.return_value = mock_invoice

		# table lookup, prior invoice_printed read, post-update validation
		mock_db_get_value.side_effect = ["T-01", 0, 1]

		with patch("ury.ury.api.ury_print.release_tables_without_open_order") as mock_release, \
			patch("ury.ury.api.ury_print._get_table_group", side_effect=lambda t: [t]), \
			patch("ury.ury.api.ury_print.frappe.db.commit"):
			result = qz_print_update("INV-001")

		self.assertEqual(result, {"status": "Success"})
		mock_release.assert_called_once_with(["T-01"], exclude_invoices=["INV-001"])

	@patch("ury.ury.api.ury_print.frappe.db.set_value")
	@patch("ury.ury.api.ury_print.frappe.db.get_value")
	@patch("ury.ury.api.ury_print.frappe.get_doc")
	def test_qz_print_update_succeeds_when_table_stays_occupied(
		self, mock_get_doc, mock_db_get_value, mock_db_set_value
	):
		"""Invoice printed is the only success criterion: another open unprinted
		order keeps the table occupied, which must not fail the print."""
		mock_get_doc.return_value = MagicMock()
		mock_db_get_value.side_effect = ["T-01", 0, 1]

		with patch("ury.ury.api.ury_print.release_tables_without_open_order", return_value=[]), \
			patch("ury.ury.api.ury_print._get_table_group", side_effect=lambda t: [t]), \
			patch("ury.ury.api.ury_print.frappe.db.commit"):
			result = qz_print_update("INV-001")

		self.assertEqual(result, {"status": "Success"})

	@patch("ury.ury.api.ury_print.frappe.db.set_value")
	@patch("ury.ury.api.ury_print.frappe.db.get_value")
	@patch("ury.ury.api.ury_print.frappe.get_doc")
	def test_qz_print_update_fails_when_invoice_not_marked_printed(
		self, mock_get_doc, mock_db_get_value, mock_db_set_value
	):
		"""Read-back still fails when invoice_printed did not become 1."""
		mock_get_doc.return_value = MagicMock()
		mock_db_get_value.side_effect = ["T-01", 0, 0]

		with patch("ury.ury.api.ury_print.release_tables_without_open_order", return_value=[]), \
			patch("ury.ury.api.ury_print._get_table_group", side_effect=lambda t: [t]), \
			patch("ury.ury.api.ury_print.frappe.db.commit"):
			result = qz_print_update("INV-001")

		self.assertEqual(result, {"status": "Failure"})

	@patch("ury.ury.api.ury_print.frappe.db.set_value")
	@patch("ury.ury.api.ury_print.frappe.db.get_value")
	@patch("ury.ury.api.ury_print.frappe.get_doc")
	def test_qz_print_update_with_table_already_printed(
		self, mock_get_doc, mock_db_get_value, mock_db_set_value
	):
		"""Test qz_print_update when invoice_printed is already 1."""
		mock_invoice = MagicMock()
		mock_get_doc.return_value = mock_invoice

		mock_db_get_value.side_effect = ["T-01", 1]

		result = qz_print_update("INV-001")

		self.assertEqual(result, {"status": "Success"})
		mock_db_set_value.assert_not_called()


@patch("ury.ury.api.ury_print.publish_to_branch", new=direct_publish)
class TestPrintPosPage(FrappeTestCase):
	def setUp(self):
		_own_counter(self)

	@patch("ury.ury.api.ury_print.frappe.db.commit")
	@patch("ury.ury.api.ury_print._get_table_group", side_effect=lambda t: [t])
	@patch("ury.ury.api.ury_print.release_tables_without_open_order")
	@patch("ury.ury.api.ury_print.frappe.db.set_value")
	@patch("ury.ury.api.ury_print.frappe.db.get_value")
	@patch("ury.ury.api.ury_print.frappe.publish_realtime")
	@patch("ury.ury.api.ury_print.frappe.get_doc")
	def test_print_pos_page_success(
		self,
		mock_get_doc,
		mock_publish,
		mock_db_get_value,
		mock_db_set_value,
		mock_release,
		_mock_group,
		_mock_commit,
	):
		"""Test print_pos_page successfully publishes and updates invoice."""
		mock_doc = MagicMock()
		mock_get_doc.return_value = mock_doc

		mock_db_get_value.side_effect = [("T-01", "Branch-1", "INV-001"), 0]

		print_pos_page("POS Invoice", "INV-001", "Standard")

		mock_publish.assert_called_once()
		call_args = mock_publish.call_args
		self.assertIn("print_", call_args[0][0])

		mock_db_set_value.assert_called_once_with(
			"POS Invoice",
			"INV-001",
			{"invoice_printed": 1, "custom_printing_time": ANY},
			update_modified=True,
		)
		mock_release.assert_called_once_with(["T-01"], exclude_invoices=["INV-001"])

	@patch("ury.ury.api.ury_print.frappe.db.set_value")
	@patch("ury.ury.api.ury_print.frappe.db.get_value")
	@patch("ury.ury.api.ury_print.frappe.publish_realtime")
	@patch("ury.ury.api.ury_print.frappe.get_doc")
	def test_print_pos_page_without_table(
		self,
		mock_get_doc,
		mock_publish,
		mock_db_get_value,
		mock_db_set_value,
	):
		"""Test print_pos_page when invoice has no table."""
		mock_doc = MagicMock()
		mock_get_doc.return_value = mock_doc

		mock_db_get_value.side_effect = [(None, "Branch-1", "INV-001"), 0]

		with patch("ury.ury.api.ury_print.release_tables_without_open_order") as mock_release:
			print_pos_page("POS Invoice", "INV-001", "Standard")

		mock_publish.assert_called_once()
		mock_db_set_value.assert_called_once()
		mock_release.assert_not_called()

	@patch("ury.ury.api.ury_print.frappe.db.set_value")
	@patch("ury.ury.api.ury_print.frappe.db.get_value")
	@patch("ury.ury.api.ury_print.frappe.publish_realtime")
	@patch("ury.ury.api.ury_print.frappe.get_doc")
	def test_print_pos_page_already_printed_no_release(
		self,
		mock_get_doc,
		mock_publish,
		mock_db_get_value,
		mock_db_set_value,
	):
		"""Test print_pos_page when invoice already printed."""
		mock_doc = MagicMock()
		mock_get_doc.return_value = mock_doc

		# First call: table exists, invoice_printed already 1
		mock_db_get_value.side_effect = [("T-01", "Branch-1", "INV-001"), 1]

		with patch("ury.ury.api.ury_print.release_tables_without_open_order") as mock_release:
			print_pos_page("POS Invoice", "INV-001", "Standard")

		mock_publish.assert_called_once()
		mock_release.assert_not_called()

	@patch("ury.ury.api.ury_print.frappe.has_permission")
	@patch("ury.ury.api.ury_print.frappe.get_doc")
	def test_print_pos_page_permission_denied(
		self, mock_get_doc, mock_has_permission
	):
		"""Test print_pos_page throws on permission denied."""
		mock_doc = MagicMock()
		mock_get_doc.return_value = mock_doc
		mock_has_permission.return_value = False

		with self.assertRaises(frappe.PermissionError):
			print_pos_page("POS Invoice", "INV-001", "Standard")


class TestQzCertificate(FrappeTestCase):
	def setUp(self):
		_own_counter(self)

	@patch("ury.ury.api.ury_print.frappe.get_site_config")
	def test_qz_certificate_returns_cert(self, mock_get_config):
		"""Test qz_certificate returns certificate from config."""
		cert_value = "-----BEGIN CERTIFICATE-----\nMIID...\n-----END CERTIFICATE-----"
		mock_get_config.return_value = {"qz_cert": cert_value}

		result = qz_certificate()

		self.assertEqual(result, cert_value)

	@patch("ury.ury.api.ury_print.frappe.get_site_config")
	def test_qz_certificate_returns_none_if_not_set(self, mock_get_config):
		"""Test qz_certificate returns None if cert not configured."""
		mock_get_config.return_value = {}

		result = qz_certificate()

		self.assertIsNone(result)

	def test_qz_certificate_guest_denied(self):
		"""Test qz_certificate denies Guest user."""
		with patch("frappe.session") as mock_session:
			mock_session.user = "Guest"
			with self.assertRaises(frappe.PermissionError):
				qz_certificate()


class TestSignaturePromise(FrappeTestCase):
	def setUp(self):
		_own_counter(self)

	@patch("ury.ury.api.ury_print.frappe.get_roles")
	@patch("ury.ury.api.ury_print._get_qz_private_key")
	def test_signature_promise_success(self, mock_get_key, mock_get_roles):
		"""Test successful signature promise."""
		from cryptography.hazmat.primitives.asymmetric import rsa
		from cryptography.hazmat.primitives import serialization

		private_key = rsa.generate_private_key(
			public_exponent=65537,
			key_size=2048,
		)
		pem = private_key.private_bytes(
			encoding=serialization.Encoding.PEM,
			format=serialization.PrivateFormat.TraditionalOpenSSL,
			encryption_algorithm=serialization.NoEncryption(),
		)

		mock_get_key.return_value = pem
		mock_get_roles.return_value = ["Administrator", "URY Admin"]

		with patch("frappe.session") as mock_session:
			mock_session.user = "admin_user"
			result = signature_promise("test_payload")

		self.assertIsInstance(result, str)
		decoded = base64.b64decode(result)
		self.assertIsNotNone(decoded)

	@patch("ury.ury.api.ury_print.frappe.get_roles")
	def test_signature_promise_guest_denied(self, mock_get_roles):
		"""Test signature_promise denies Guest user."""
		with patch("frappe.session") as mock_session:
			mock_session.user = "Guest"
			with self.assertRaises(frappe.PermissionError):
				signature_promise("test_payload")

	@patch("ury.ury.api.ury_print.frappe.get_roles")
	def test_signature_promise_insufficient_roles(self, mock_get_roles):
		"""Test signature_promise denies users without signing roles."""
		mock_get_roles.return_value = ["User"]

		with patch("frappe.session") as mock_session:
			mock_session.user = "normal_user"
			with self.assertRaises(frappe.PermissionError):
				signature_promise("test_payload")

	@patch("ury.ury.api.ury_print.frappe.get_roles")
	def test_signature_promise_missing_payload(self, mock_get_roles):
		"""Test signature_promise throws when payload is missing."""
		mock_get_roles.return_value = ["Administrator"]

		with patch("frappe.session") as mock_session:
			mock_session.user = "admin_user"
			with self.assertRaises(frappe.ValidationError):
				signature_promise(toSign=None)


class TestGetQzPrivateKey(FrappeTestCase):
	def setUp(self):
		_own_counter(self)

	@patch("ury.ury.api.ury_print.frappe.get_site_config")
	def test_get_qz_private_key_from_pem_content(self, mock_get_config):
		"""Test _get_qz_private_key reads PEM content directly."""
		pem_content = "-----BEGIN RSA PRIVATE KEY-----\nkey_data\n-----END RSA PRIVATE KEY-----"
		mock_get_config.return_value = {"qz_private_key": pem_content}

		result = _get_qz_private_key()

		self.assertEqual(result, pem_content.encode())

	@patch("ury.ury.api.ury_print.frappe.get_site_config")
	def test_get_qz_private_key_not_configured(self, mock_get_config):
		"""Test _get_qz_private_key throws when not configured."""
		mock_get_config.return_value = {}

		with self.assertRaises(frappe.ValidationError):
			_get_qz_private_key()

	@patch("ury.ury.api.ury_print.frappe.get_site_config")
	def test_get_qz_private_key_empty_config(self, mock_get_config):
		"""Test _get_qz_private_key with empty string in config."""
		mock_get_config.return_value = {"qz_private_key": "   "}

		with self.assertRaises(frappe.ValidationError):
			_get_qz_private_key()


class TestQzSigningRoles(FrappeTestCase):
	def setUp(self):
		_own_counter(self)

	def test_qz_signing_roles_contains_expected_roles(self):
		"""Test that QZ_SIGNING_ROLES contains expected administrator roles."""
		self.assertIn("Administrator", QZ_SIGNING_ROLES)
		self.assertIn("System Manager", QZ_SIGNING_ROLES)
		self.assertIn("URY Admin", QZ_SIGNING_ROLES)
		self.assertIn("URY Manager", QZ_SIGNING_ROLES)
		self.assertIn("URY Cashier", QZ_SIGNING_ROLES)


class TestMarkInvoicePrinted(FrappeTestCase):
	def setUp(self):
		_own_counter(self)

	@patch("ury.ury.api.ury_print.frappe.utils.now_datetime", return_value="2026-11-03 10:15:00")
	@patch("ury.ury.api.ury_print.frappe.db.set_value")
	def test_first_print_records_printing_time(self, mock_set_value, _mock_now):
		"""The first print sets invoice_printed and custom_printing_time."""
		_mark_invoice_printed("INV-001", was_printed=0)

		mock_set_value.assert_called_once_with(
			"POS Invoice",
			"INV-001",
			{"invoice_printed": 1, "custom_printing_time": "2026-11-03 10:15:00"},
			update_modified=True,
		)

	@patch("ury.ury.api.ury_print.frappe.db.set_value")
	def test_reprint_keeps_original_printing_time(self, mock_set_value):
		"""A reprint must not overwrite the first print time."""
		_mark_invoice_printed("INV-001", was_printed=1)

		mock_set_value.assert_called_once_with(
			"POS Invoice", "INV-001", {"invoice_printed": 1}, update_modified=True
		)

	@patch("ury.ury.api.ury_print.frappe.utils.now_datetime", return_value="2026-11-03 10:15:00")
	@patch("ury.ury.api.ury_print.frappe.db.set_value")
	@patch("ury.ury.api.ury_print.frappe.db.get_value", return_value=0)
	def test_reads_previous_state_when_not_supplied(self, _mock_get, mock_set_value, _mock_now):
		"""Without was_printed, the helper reads invoice_printed itself."""
		_mark_invoice_printed("INV-001", update_modified=False)

		mock_set_value.assert_called_once_with(
			"POS Invoice",
			"INV-001",
			{"invoice_printed": 1, "custom_printing_time": "2026-11-03 10:15:00"},
			update_modified=False,
		)


BILL_PROFILE_ON = {"custom_enable_multiple_prints": 1, "custom_print_count": 3}


def _bill_copies_get_value(order_type):
	def _get_value(doctype, name=None, fields=None, *args, **kwargs):
		if doctype == "POS Invoice" and isinstance(fields, list):
			return {"order_type": order_type, "pos_profile": "Main"}
		if doctype == "POS Profile":
			return BILL_PROFILE_ON
		return None

	return _get_value


class TestBillCopiesPrinting(FrappeTestCase):
	def setUp(self):
		_own_counter(self)

	@patch("ury.ury.api.ury_print.validate_print_permission")
	@patch("ury.ury.api.ury_print.frappe.get_doc")
	@patch("frappe.db.get_value")
	def test_network_printing_passes_copies(self, mock_get_value, mock_get_doc, _mock_validate):
		"""Take Away bills pass the configured copy count and record it in metadata."""
		mock_get_value.side_effect = _bill_copies_get_value("Take Away")
		mock_printer_doc = MagicMock()
		mock_printer_doc.print_doc.return_value = {"status": "Failure"}
		mock_get_doc.side_effect = [MagicMock(), mock_printer_doc]

		network_printing("POS Invoice", "INV-001", "Printer-1", "POS Invoice")

		kwargs = mock_printer_doc.print_doc.call_args[1]
		self.assertEqual(kwargs["copies"], 3)
		self.assertEqual(kwargs["extra_metadata"]["copies"], 3)

	@patch("ury.ury.api.ury_print.validate_print_permission")
	@patch("ury.ury.api.ury_print.frappe.get_doc")
	@patch("frappe.db.get_value")
	def test_network_printing_dine_in_one_copy(self, mock_get_value, mock_get_doc, _mock_validate):
		"""Dine In bills always print a single copy."""
		mock_get_value.side_effect = _bill_copies_get_value("Dine In")
		mock_printer_doc = MagicMock()
		mock_printer_doc.print_doc.return_value = {"status": "Failure"}
		mock_get_doc.side_effect = [MagicMock(), mock_printer_doc]

		network_printing("POS Invoice", "INV-001", "Printer-1", "POS Invoice")

		kwargs = mock_printer_doc.print_doc.call_args[1]
		self.assertEqual(kwargs["copies"], 1)
		self.assertEqual(kwargs["extra_metadata"]["copies"], 1)

	@patch("ury.ury.api.ury_print.frappe.get_doc")
	@patch("frappe.db.get_value")
	def test_whitelisted_copies_checks_read_permission(self, mock_get_value, mock_get_doc):
		"""The QZ copies endpoint checks read permission and returns the helper value."""
		mock_get_value.side_effect = _bill_copies_get_value("Delivery")
		invoice_doc = MagicMock()
		mock_get_doc.return_value = invoice_doc

		self.assertEqual(get_bill_print_copies_api("INV-001"), 3)
		invoice_doc.check_permission.assert_called_once_with("read")


class TestPrintingAnotherCountersBill(FrappeTestCase):
	def test_every_print_call_by_invoice_name_is_refused(self):
		refused = frappe.PermissionError("This order belongs to another counter.")
		with (
			patch("ury.ury.api.ury_print.frappe.get_doc"),
			patch("ury.ury.api.ury_print.frappe.has_permission", return_value=True),
			patch("ury.ury.api.ury_print.validate_print_permission"),
			patch("ury.ury.api.ury_print.check_counter_access", side_effect=refused),
			patch("ury.ury.api.ury_print._mark_invoice_printed") as mark,
		):
			for call in (
				lambda: network_printing("POS Invoice", "INV-001", "Printer-1"),
				lambda: select_network_printer("POS-1", "INV-001"),
				lambda: get_bill_print_copies_api("INV-001"),
				lambda: qz_print_update("INV-001"),
				lambda: print_pos_page("POS Invoice", "INV-001", "Standard"),
			):
				with self.assertRaisesRegex(frappe.PermissionError, "another counter"):
					call()
			mark.assert_not_called()
