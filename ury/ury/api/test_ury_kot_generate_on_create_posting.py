# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Regression: deferred KOT production keeps Work Orders before posting."""

import unittest
from unittest.mock import MagicMock, patch

from ury.ury.api.ury_kot_generate import create_kot_doc, run_kot_create_production


def _run(trigger):
	calls = MagicMock()
	with patch(
		"ury.ury.api.ury_mto_work_order_service.create_work_orders_for_kot", calls.create_wo
	), patch("ury.ury.api.ury_fulfilment_posting_service.post_intents_for_kot", calls.post), patch(
		"ury.ury.api.ury_production_settings.get_manufacture_trigger_time", return_value=trigger
	):
		run_kot_create_production("KOT-1")
	return calls


class TestKotGenerateOnCreatePosting(unittest.TestCase):
	def test_on_kot_create_posts_after_work_order_creation(self):
		calls = _run("On KOT Create")
		self.assertEqual(
			[c[0] for c in calls.mock_calls if c[0] in ("create_wo", "post")], ["create_wo", "post"]
		)
		calls.post.assert_called_once_with("KOT-1")

	def test_other_triggers_do_not_post_at_create(self):
		for trigger in ("On KOT Serve", "On Bill Print"):
			calls = _run(trigger)
			calls.create_wo.assert_called_once_with("KOT-1")
			calls.post.assert_not_called()

	def test_create_kot_defers_production_until_after_commit(self):
		pos_invoice = MagicMock(custom_ury_order_number=1, order_type="Take Away", branch="B")
		kot_doc = MagicMock()
		kot_doc.name = "KOT-1"
		with patch("ury.ury.api.ury_kot_generate.frappe") as frappe_mock:
			frappe_mock.get_doc.side_effect = [pos_invoice, kot_doc]
			frappe_mock.db.get_value.return_value = None
			create_kot_doc("INV-1", "Cust", None, [], "New Order", "", "POS", "KOT-", "Bar")

		frappe_mock.enqueue.assert_called_once_with(
			"ury.ury.api.ury_kot_generate.run_kot_create_production",
			queue="short",
			kot_name="KOT-1",
			enqueue_after_commit=True,
		)
