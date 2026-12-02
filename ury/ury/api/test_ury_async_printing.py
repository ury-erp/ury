import unittest
from unittest.mock import MagicMock, patch

from ury.ury.doctype.ury_kot.ury_kot import URYKOT, print_kot_job


class TestAsyncKotPrinting(unittest.TestCase):
	def test_submit_enqueues_print_after_commit_and_keeps_kds_synchronous(self):
		kot = URYKOT({"doctype": "URY KOT", "name": "KOT-1"})
		kot.multi_print_kot = MagicMock()
		kot.kotDisplayRealtime = MagicMock()

		with patch("ury.ury.doctype.ury_kot.ury_kot.frappe.enqueue") as mock_enqueue:
			kot.on_submit()

		kot.multi_print_kot.assert_not_called()
		kot.kotDisplayRealtime.assert_called_once_with()
		mock_enqueue.assert_called_once_with(
			"ury.ury.doctype.ury_kot.ury_kot.print_kot_job",
			queue="short",
			kot_name="KOT-1",
			enqueue_after_commit=True,
		)

	def test_print_job_loads_and_prints_kot(self):
		with patch("ury.ury.doctype.ury_kot.ury_kot.frappe.get_doc") as mock_get_doc:
			print_kot_job("KOT-1")

		mock_get_doc.assert_called_once_with("URY KOT", "KOT-1")
		mock_get_doc.return_value.multi_print_kot.assert_called_once_with()
