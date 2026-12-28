from unittest.mock import MagicMock, patch

from frappe.tests.utils import FrappeTestCase

from ury.ury.printing.api import retry_print_job
from ury.ury.printing.bill_copies import (
	DINE_IN,
	get_bill_print_copies,
	get_profile_bill_copies,
)

ON_PROFILE = {"custom_enable_multiple_prints": 1, "custom_print_count": 3}
OFF_PROFILE = {"custom_enable_multiple_prints": 0, "custom_print_count": 3}


def _fake_get_value(invoice=None, profile=None, takeaway_table=False):
	def _get_value(doctype, name=None, fields=None, as_dict=False, **kwargs):
		if doctype == "URY Table":
			return 1 if takeaway_table else 0
		if doctype == "POS Invoice":
			return invoice
		if doctype == "POS Profile":
			return profile
		if doctype == "URY KOT":
			return None  # branch lookup
		raise AssertionError(f"unexpected lookup {doctype}")

	return _get_value


class TestBillCopies(FrappeTestCase):
	@patch("frappe.db.get_value")
	def test_flag_off_returns_one(self, mock_get_value):
		mock_get_value.side_effect = _fake_get_value(
			invoice={"order_type": "Take Away", "pos_profile": "Main"}, profile=OFF_PROFILE
		)
		self.assertEqual(get_bill_print_copies("POS Invoice", "INV-1"), 1)

	@patch("frappe.db.get_value")
	def test_dine_in_always_one(self, mock_get_value):
		mock_get_value.side_effect = _fake_get_value(
			invoice={"order_type": DINE_IN, "pos_profile": "Main"}, profile=ON_PROFILE
		)
		self.assertEqual(get_bill_print_copies("POS Invoice", "INV-1"), 1)

	@patch("frappe.db.get_value")
	def test_dine_in_on_takeaway_table_uses_profile_copies(self, mock_get_value):
		invoice = {"order_type": DINE_IN, "pos_profile": "Main", "restaurant_table": "TA-1"}
		mock_get_value.side_effect = _fake_get_value(invoice=invoice, profile=ON_PROFILE, takeaway_table=True)
		self.assertEqual(get_bill_print_copies("POS Invoice", "INV-1"), 3)

		mock_get_value.side_effect = _fake_get_value(invoice=invoice, profile=OFF_PROFILE, takeaway_table=True)
		self.assertEqual(get_bill_print_copies("POS Invoice", "INV-1"), 1)

	@patch("frappe.db.get_value")
	def test_dine_in_on_regular_table_one_copy(self, mock_get_value):
		invoice = {"order_type": DINE_IN, "pos_profile": "Main", "restaurant_table": "T1"}
		mock_get_value.side_effect = _fake_get_value(invoice=invoice, profile=ON_PROFILE)
		self.assertEqual(get_bill_print_copies("POS Invoice", "INV-1"), 1)

	@patch("frappe.db.get_value")
	def test_copies_apply_to_non_dine_in_order_types(self, mock_get_value):
		for order_type in ("Take Away", "Delivery", "Phone In", "Aggregators"):
			with self.subTest(order_type=order_type):
				mock_get_value.side_effect = _fake_get_value(
					invoice={"order_type": order_type, "pos_profile": "Main"}, profile=ON_PROFILE
				)
				self.assertEqual(get_bill_print_copies("POS Invoice", "INV-1"), 3)

	@patch("frappe.db.get_value")
	def test_zero_or_missing_count_returns_one(self, mock_get_value):
		for count in (0, None):
			with self.subTest(count=count):
				profile = {"custom_enable_multiple_prints": 1, "custom_print_count": count}
				mock_get_value.side_effect = _fake_get_value(
					invoice={"order_type": "Take Away", "pos_profile": "Main"}, profile=profile
				)
				self.assertEqual(get_bill_print_copies("POS Invoice", "INV-1"), 1)

	@patch("frappe.db.get_value")
	def test_non_pos_invoice_doctype_returns_one(self, mock_get_value):
		self.assertEqual(get_bill_print_copies("Sales Invoice", "SI-1"), 1)
		mock_get_value.assert_not_called()

	@patch("frappe.db.get_value")
	def test_missing_invoice_returns_one(self, mock_get_value):
		mock_get_value.side_effect = _fake_get_value(invoice=None, profile=ON_PROFILE)
		self.assertEqual(get_bill_print_copies("POS Invoice", "INV-GONE"), 1)

	@patch("frappe.db.get_value")
	def test_missing_profile_returns_one(self, mock_get_value):
		mock_get_value.side_effect = _fake_get_value(
			invoice={"order_type": "Take Away", "pos_profile": "Gone"}, profile=None
		)
		self.assertEqual(get_bill_print_copies("POS Invoice", "INV-1"), 1)

	@patch("frappe.db.is_missing_column", return_value=True)
	@patch("frappe.db.get_value", side_effect=Exception("Unknown column"))
	def test_missing_column_counts_as_off(self, _mock_get_value, _mock_missing):
		self.assertEqual(get_profile_bill_copies("Main"), 1)

	@patch("frappe.db.is_missing_column", return_value=False)
	@patch("frappe.db.get_value", side_effect=Exception("deadlock"))
	def test_other_db_errors_propagate(self, _mock_get_value, _mock_missing):
		with self.assertRaises(Exception):
			get_profile_bill_copies("Main")


class TestRetryPrintJobCopies(FrappeTestCase):
	def _run_retry(self, job, get_value_side_effect):
		printer_doc = MagicMock()
		printer_doc.print_file.return_value = {"status": "Success", "print_job_id": "PJ-2"}

		with (
			patch("ury.ury.printing.api.get_job", return_value=job),
			patch("ury.ury.printing.api.os.path.exists", return_value=True),
			patch("ury.ury.printing.api.save_job"),
			patch("frappe.db.exists", return_value=True),
			patch("frappe.get_doc", return_value=printer_doc),
			patch("frappe.db.get_value", side_effect=get_value_side_effect),
		):
			result = retry_print_job("PJ-1", target_printer="Takeaway")

		self.assertEqual(result["status"], "Success")
		return printer_doc.print_file.call_args[1]

	def test_bill_job_uses_configured_copies(self):
		job = {
			"job_type": "BILL",
			"file_path": "/tmp/bill.pdf",
			"reference_doctype": "POS Invoice",
			"reference_name": "INV-1",
			"invoice": "INV-1",
			"printer": "Takeaway",
		}
		kwargs = self._run_retry(
			job, _fake_get_value(invoice={"order_type": "Take Away", "pos_profile": "Main"}, profile=ON_PROFILE)
		)
		self.assertEqual(kwargs["copies"], 3)
		self.assertEqual(kwargs["extra_metadata"]["copies"], 3)

	def test_bill_job_takeaway_table_dine_in_uses_configured_copies(self):
		job = {
			"job_type": "BILL",
			"file_path": "/tmp/bill.pdf",
			"reference_doctype": "POS Invoice",
			"reference_name": "INV-1",
			"invoice": "INV-1",
			"printer": "Takeaway",
		}
		invoice = {"order_type": DINE_IN, "pos_profile": "Main", "restaurant_table": "TA-1"}
		kwargs = self._run_retry(job, _fake_get_value(invoice=invoice, profile=ON_PROFILE, takeaway_table=True))
		self.assertEqual(kwargs["copies"], 3)

	def test_kot_job_always_one_copy(self):
		job = {
			"job_type": "KOT",
			"file_path": "/tmp/kot.pdf",
			"reference_doctype": "URY KOT",
			"reference_name": "KOT-1",
			"invoice": "INV-1",
			"printer": "Kitchen",
		}
		kwargs = self._run_retry(
			job, _fake_get_value(invoice={"order_type": "Take Away", "pos_profile": "Main"}, profile=ON_PROFILE)
		)
		self.assertEqual(kwargs["copies"], 1)
		self.assertEqual(kwargs["extra_metadata"]["copies"], 1)
