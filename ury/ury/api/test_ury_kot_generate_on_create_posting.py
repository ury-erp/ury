# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Regression: "On KOT Create" manufacture posting must run after the
MADE_TO_ORDER Work Order exists, so the Manufacture Stock Entry links to it.
See tracks/sa-mto-order-manufacture-e2e.

tracks/sa-defer-mto-work-orders: both steps run in one after-commit job
(`run_kot_create_production`); `create_kot_doc` only enqueues it.
"""

from unittest.mock import MagicMock, patch

from frappe.tests.utils import FrappeTestCase

from ury.ury.api.ury_kot_generate import create_kot_doc, run_kot_create_production


def _run_job(trigger, create_wo_side_effect=None):
	calls = MagicMock()
	calls.create_wo.side_effect = create_wo_side_effect
	with patch("ury.ury.api.ury_mto_work_order_service.create_work_orders_for_kot", calls.create_wo), patch(
		"ury.ury.api.ury_fulfilment_posting_service.post_intents_for_kot", calls.post
	), patch(
		"ury.ury.api.ury_production_settings.get_manufacture_trigger_time", return_value=trigger
	), patch("ury.ury.api.ury_kot_generate.frappe.log_error"):
		run_kot_create_production("KOT-1")
	return calls


class TestKotGenerateOnCreatePosting(FrappeTestCase):
	def test_on_kot_create_posts_after_work_order_creation(self):
		calls = _run_job("On KOT Create")
		self.assertEqual(
			[c[0] for c in calls.mock_calls if c[0] in ("create_wo", "post")], ["create_wo", "post"]
		)
		calls.post.assert_called_once_with("KOT-1")

	def test_other_triggers_do_not_post_at_create(self):
		for trigger in ("On KOT Serve", "On Bill Print"):
			calls = _run_job(trigger)
			calls.create_wo.assert_called_once_with("KOT-1")
			calls.post.assert_not_called()

	def test_posting_still_runs_when_work_order_creation_raises(self):
		calls = _run_job("On KOT Create", create_wo_side_effect=Exception("boom"))
		calls.post.assert_called_once_with("KOT-1")

	def test_create_kot_doc_enqueues_job_after_commit_without_running_it(self):
		calls = MagicMock()
		pos_invoice = MagicMock(custom_ury_order_number=1, order_type="Take Away", branch="B")
		kot_doc = MagicMock()
		kot_doc.name = "KOT-1"
		with patch("ury.ury.api.ury_kot_generate.frappe") as frappe_mock, patch(
			"ury.ury.api.ury_mto_work_order_service.create_work_orders_for_kot", calls.create_wo
		), patch("ury.ury.api.ury_fulfilment_posting_service.post_intents_for_kot", calls.post):
			frappe_mock.get_doc.side_effect = [pos_invoice, kot_doc]
			frappe_mock.db.get_value.return_value = None
			create_kot_doc("INV-1", "Cust", None, [], "New Order", "", "POS", "KOT-", "Bar")

		calls.create_wo.assert_not_called()
		calls.post.assert_not_called()
		frappe_mock.enqueue.assert_called_once()
		args, kwargs = frappe_mock.enqueue.call_args
		self.assertEqual(args[0], "ury.ury.api.ury_kot_generate.run_kot_create_production")
		self.assertEqual(kwargs["kot_name"], "KOT-1")
		self.assertEqual(kwargs["queue"], "short")
		self.assertTrue(kwargs["enqueue_after_commit"])

	def test_enqueue_failure_does_not_fail_the_order(self):
		pos_invoice = MagicMock(custom_ury_order_number=1, order_type="Take Away", branch="B")
		kot_doc = MagicMock()
		kot_doc.name = "KOT-1"
		with patch("ury.ury.api.ury_kot_generate.frappe") as frappe_mock:
			frappe_mock.get_doc.side_effect = [pos_invoice, kot_doc]
			frappe_mock.db.get_value.return_value = None
			frappe_mock.enqueue.side_effect = Exception("redis down")
			result = create_kot_doc("INV-1", "Cust", None, [], "New Order", "", "POS", "KOT-", "Bar")

		self.assertEqual(result, "KOT-1")
		frappe_mock.log_error.assert_called_once()
