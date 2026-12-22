from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase

EXCEPTION_DOC = "ury.ury.doctype.ury_branch_operating_exception.ury_branch_operating_exception.frappe.db.exists"


def _make_exception(**kwargs):
	values = {
		"doctype": "URY Branch Operating Exception",
		"branch": "Test Branch",
		"exception_date": "2026-12-25",
	}
	values.update(kwargs)
	return frappe.get_doc(values)


class TestURYBranchOperatingException(UnitTestCase):
	def test_duplicate_is_rejected(self):
		doc = _make_exception(is_closed=1)
		with patch(EXCEPTION_DOC, return_value="EXC-0001"):
			self.assertRaises(frappe.ValidationError, doc.validate)

	def test_non_duplicate_passes(self):
		doc = _make_exception(is_closed=1)
		with patch(EXCEPTION_DOC, return_value=None):
			doc.validate()

	def test_only_open_time_is_rejected(self):
		doc = _make_exception(open_time="10:00:00")
		with patch(EXCEPTION_DOC, return_value=None):
			self.assertRaises(frappe.ValidationError, doc.validate)

	def test_only_close_time_is_rejected(self):
		doc = _make_exception(close_time="22:00:00")
		with patch(EXCEPTION_DOC, return_value=None):
			self.assertRaises(frappe.ValidationError, doc.validate)

	def test_both_times_pass(self):
		doc = _make_exception(open_time="10:00:00", close_time="22:00:00")
		with patch(EXCEPTION_DOC, return_value=None):
			doc.validate()

	def test_closed_with_times_is_rejected(self):
		doc = _make_exception(is_closed=1, open_time="10:00:00", close_time="22:00:00")
		with patch(EXCEPTION_DOC, return_value=None):
			self.assertRaises(frappe.ValidationError, doc.validate)

	def test_closed_without_times_passes(self):
		doc = _make_exception(is_closed=1)
		with patch(EXCEPTION_DOC, return_value=None):
			doc.validate()


class TestReportDuplicateOperatingExceptions(UnitTestCase):
	def test_duplicates_are_logged(self):
		from ury.patches.v3_58 import report_duplicate_operating_exceptions as patch_module

		duplicates = [{"branch": "Test Branch", "exception_date": "2026-12-25", "count": 2}]
		with (
			patch.object(patch_module, "_duplicate_pairs", return_value=duplicates),
			patch.object(patch_module.frappe, "log_error") as log_error,
		):
			patch_module.execute()

		log_error.assert_called_once()
		self.assertEqual(log_error.call_args.kwargs["title"], "Duplicate URY Branch Operating Exception")
		self.assertIn("Test Branch", log_error.call_args.kwargs["message"])

	def test_no_duplicates_logs_nothing(self):
		from ury.patches.v3_58 import report_duplicate_operating_exceptions as patch_module

		with (
			patch.object(patch_module, "_duplicate_pairs", return_value=[]),
			patch.object(patch_module.frappe, "log_error") as log_error,
		):
			patch_module.execute()

		log_error.assert_not_called()
