"""cancel_kot() must do nothing for an invoice that never reached the kitchen.

The Desk form cancels through cancel_order(), so it also sees returns, manually
entered invoices and profiles without a KOT naming series.

Mock-based, matching the other cancel_order tests in test_ury_order.py.
"""

from unittest.mock import MagicMock, patch

from frappe.tests.utils import FrappeTestCase

from ury.ury.doctype.ury_order.ury_order import cancel_kot

ORDER = "ury.ury.doctype.ury_order.ury_order"


class TestCancelKotWithoutKot(FrappeTestCase):
	@patch(f"{ORDER}.process_items_for_cancel_kot")
	@patch(f"{ORDER}.frappe.get_doc")
	@patch(f"{ORDER}.frappe.db.exists", return_value=None)
	def test_no_kot_creates_no_cancel_kot(self, mock_exists, mock_get_doc, mock_process):
		cancel_kot("POS-INV-NO-KOT")

		mock_get_doc.assert_not_called()
		mock_process.assert_not_called()
		self.assertEqual(mock_exists.call_args.args[1]["invoice"], "POS-INV-NO-KOT")

	@patch(f"{ORDER}.frappe.db.get_list", return_value=[])
	@patch(f"{ORDER}.process_items_for_cancel_kot")
	@patch(f"{ORDER}.frappe.get_doc")
	@patch(f"{ORDER}.frappe.db.exists", return_value="KOT-0001")
	def test_existing_kot_is_still_cancelled(self, _exists, mock_get_doc, mock_process, _get_list):
		doc = MagicMock()
		doc.items = []
		doc.custom_kot_naming_series = "KOT-"
		mock_get_doc.return_value = doc

		cancel_kot("POS-INV-WITH-KOT")

		mock_process.assert_called_once()

	@patch(f"{ORDER}.process_items_for_cancel_kot")
	@patch(f"{ORDER}.frappe.get_doc")
	@patch(f"{ORDER}.frappe.db.get_list")
	@patch(f"{ORDER}.frappe.db.exists", return_value="KOT-0001")
	def test_the_schedulers_fallback_kot_is_cancelled_too(self, mock_exists, mock_get_list, mock_get_doc, _process):
		doc = MagicMock()
		doc.items = []
		doc.custom_kot_naming_series = "KOT-"
		mock_get_doc.return_value = doc
		mock_get_list.return_value = [MagicMock()]

		cancel_kot("POS-INV-WITH-KOT")

		self.assertIn("Duplicate", mock_exists.call_args.args[1]["type"][1])
		self.assertIn("Duplicate", mock_get_list.call_args.kwargs["filters"]["type"][1])
		self.assertEqual(doc.docstatus, 2)


class TestCancelOrderKotPermissionGate(FrappeTestCase):
	@patch(f"{ORDER}.cancel_kot")
	@patch(f"{ORDER}.frappe.has_permission")
	@patch(f"{ORDER}.frappe.get_doc")
	def test_missing_kot_cancel_permission_stops_before_any_kot_is_created(
		self, _get_doc, mock_has_permission, mock_cancel_kot
	):
		import frappe

		from ury.ury.doctype.ury_order.ury_order import cancel_order

		mock_has_permission.side_effect = lambda doctype, *a, **k: doctype != "URY KOT"

		with self.assertRaises(frappe.PermissionError):
			cancel_order("POS-INV-1", "reason")

		mock_cancel_kot.assert_not_called()
