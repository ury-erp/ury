# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# See license.txt

"""KOT and waiter-slip printing after commit in one priority job per order
(tracks/sa-sync-order-performance Plan v2, tracks/sa-order-print-single-job). Mock-based, no data written."""

import unittest
from unittest.mock import MagicMock, patch

import frappe
from rq.timeouts import JobTimeoutException

from ury.ury.doctype.ury_kot import ury_kot
from ury.ury.printing import kot_print_jobs as jobs

J = "ury.ury.printing.kot_print_jobs"
S = "ury.ury.printing.service"


class _FakeCallbacks:
	def __init__(self):
		self.funcs = []

	def add(self, func):
		self.funcs.append(func)

	def run(self):
		while self.funcs:
			self.funcs.pop(0)()


class _TransactionCase(unittest.TestCase):
	"""Replaces frappe.db after_commit/after_rollback with local callback lists."""

	def setUp(self):
		jobs._take()
		self.after_commit = _FakeCallbacks()
		self.after_rollback = _FakeCallbacks()
		self._patches = [
			patch.object(frappe.db, "after_commit", self.after_commit),
			patch.object(frappe.db, "after_rollback", self.after_rollback),
		]
		for p in self._patches:
			p.start()

	def tearDown(self):
		for p in self._patches:
			p.stop()
		jobs._take()


class TestQueueAndFlush(_TransactionCase):
	PRINTERS = {"KOT-1": [["P-KITCHEN", "Kitchen"], ["P-BAR", "Bar"]], "KOT-2": [["P-KITCHEN", "Kitchen"]]}

	def _flush(self, printers=None, **patches):
		with patch(f"{J}.frappe.enqueue") as enqueue, patch(
			f"{J}._kot_printers", return_value=printers if printers is not None else self.PRINTERS
		) as routing:
			self.after_commit.run()
		return enqueue, routing

	def test_on_submit_queues_print_and_does_not_print_inline(self):
		doc = MagicMock()
		doc.name = "KOT-1"
		with patch(f"{J}.frappe.enqueue") as enqueue:
			ury_kot.URYKOT.on_submit(doc)
		doc.multi_print_kot.assert_not_called()
		doc.print_kot_on_printer.assert_not_called()
		doc.kotDisplayRealtime.assert_called_once()
		enqueue.assert_not_called()
		enqueue, _ = self._flush({"KOT-1": [["P-1", "F"]]})
		enqueue.assert_called_once()

	def test_one_at_front_pos_job_with_kots_in_submit_order_then_waiter_slip(self):
		jobs.queue_kot_print("KOT-1")
		jobs.queue_kot_print("KOT-2")
		jobs.queue_kot_print("KOT-1")
		jobs.queue_waiter_slip("INV-1", ["KOT-1", "KOT-2"], "T1")
		self.assertEqual(len(self.after_commit.funcs), 1)

		enqueue, routing = self._flush()

		routing.assert_called_once_with(["KOT-1", "KOT-2"])
		enqueue.assert_called_once()
		call = enqueue.call_args
		self.assertEqual(call.args[0], jobs.ORDER_PRINT_JOB)
		self.assertEqual(call.kwargs["queue"], "pos")
		self.assertTrue(call.kwargs["at_front"])
		self.assertEqual(
			call.kwargs["items"],
			[
				{"type": "kot", "id": "KOT-1", "printers": [["P-KITCHEN", "Kitchen"], ["P-BAR", "Bar"]]},
				{"type": "kot", "id": "KOT-2", "printers": [["P-KITCHEN", "Kitchen"]]},
				{"type": "waiter_slip", "id": "INV-1", "kot_names": ["KOT-1", "KOT-2"], "restaurant_table": "T1"},
			],
		)

	def test_pos_queue_even_without_a_pos_worker_configured(self):
		jobs.queue_kot_print("KOT-1")
		with patch(f"{J}.frappe.get_conf", return_value=frappe._dict(workers={})):
			enqueue, _ = self._flush({"KOT-1": [["P-1", "F"]]})
		self.assertEqual(enqueue.call_args.kwargs["queue"], "pos")

	def test_waiter_slip_only_still_enqueues_one_job(self):
		jobs.queue_waiter_slip("INV-1", ["KOT-1"], "T1")
		enqueue, _ = self._flush({})
		enqueue.assert_called_once()
		self.assertEqual([i["type"] for i in enqueue.call_args.kwargs["items"]], ["waiter_slip"])

	def test_rollback_discards_queue(self):
		jobs.queue_kot_print("KOT-1")
		self.after_rollback.run()
		enqueue, _ = self._flush()
		enqueue.assert_not_called()

	def test_next_transaction_registers_again(self):
		jobs.queue_kot_print("KOT-1")
		self._flush()
		jobs.queue_kot_print("KOT-2")
		self.assertEqual(len(self.after_commit.funcs), 1)

	def test_enqueue_failure_prints_inline(self):
		jobs.queue_kot_print("KOT-1")
		jobs.queue_waiter_slip("INV-1", ["KOT-1"], "T1")
		with patch(f"{J}.frappe.enqueue", side_effect=Exception("redis down")), patch(
			f"{J}.frappe.log_error"
		), patch(f"{J}._kot_printers", return_value={"KOT-1": [["P-1", "F"]]}), patch(
			f"{J}.print_on_printer"
		) as on_printer, patch(f"{J}.print_waiter_slips") as slips:
			self.after_commit.run()
		on_printer.assert_called_once_with("P-1", [["KOT-1", "F"]])
		slips.assert_called_once_with(
			[{"invoice_id": "INV-1", "kot_names": ["KOT-1"], "restaurant_table": "T1"}]
		)

	def test_routing_failure_still_enqueues_one_job_without_printers(self):
		jobs.queue_kot_print("KOT-1")
		with patch(f"{J}.frappe.enqueue") as enqueue, patch(
			f"{J}._kot_printers", side_effect=Exception("db")
		), patch(f"{J}.frappe.log_error"):
			self.after_commit.run()
		enqueue.assert_called_once()
		self.assertEqual(enqueue.call_args.args[0], jobs.ORDER_PRINT_JOB)
		self.assertEqual(enqueue.call_args.kwargs["items"], [{"type": "kot", "id": "KOT-1"}])

	def test_routing_timeout_is_not_swallowed(self):
		jobs.queue_kot_print("KOT-1")
		with patch(f"{J}.frappe.enqueue") as enqueue, patch(
			f"{J}._kot_printers", side_effect=JobTimeoutException("timeout")
		):
			with self.assertRaises(JobTimeoutException):
				self.after_commit.run()
		enqueue.assert_not_called()

	def test_kot_printers_resolves_with_one_prefetch(self):
		kot_1, kot_2 = MagicMock(), MagicMock()
		kot_1.name, kot_2.name = "KOT-1", "KOT-2"
		kot_1.get_kot_print_targets.return_value = [("P-K", "Kitchen"), ("P-B", "Bar")]
		kot_2.get_kot_print_targets.return_value = []
		with patch(f"{J}.frappe.get_doc", side_effect=[kot_1, kot_2]), patch(
			f"{J}._prefetch_kot_printer_rows", return_value="ROWS"
		) as prefetch:
			result = jobs._kot_printers(["KOT-1", "KOT-2"])
		prefetch.assert_called_once_with([kot_1, kot_2])
		kot_1.get_kot_print_targets.assert_called_once_with(printer_rows="ROWS")
		self.assertEqual(result, {"KOT-1": [["P-K", "Kitchen"], ["P-B", "Bar"]], "KOT-2": []})

	def test_print_job_on_pos_while_menu_availability_stays_on_short(self):
		from ury.ury.api import ury_bom_compiler

		ury_bom_compiler._take_pending_menu_availability_updates()
		ury_bom_compiler._queue_menu_availability_update("FLOUR", "Branch A", "Company A", top_level_item="MENU-A")
		jobs.queue_kot_print("KOT-1")

		enqueue, _ = self._flush({"KOT-1": [["P-1", "F"]]})

		queues = {c.args[0]: c.kwargs["queue"] for c in enqueue.call_args_list}
		self.assertEqual(
			queues,
			{
				"ury.ury.api.ury_bom_compiler.publish_pending_menu_availability_updates": "short",
				jobs.ORDER_PRINT_JOB: "pos",
			},
		)


class TestPrintOrder(unittest.TestCase):
	ITEMS = [
		{"type": "kot", "id": "KOT-1", "printers": [["P-KITCHEN", "K"], ["P-BAR", "B"]]},
		{"type": "kot", "id": "KOT-2", "printers": [["P-KITCHEN", "K"]]},
		{"type": "unknown", "id": "X"},
		{"type": "waiter_slip", "id": "INV-1", "kot_names": ["KOT-1", "KOT-2"], "restaurant_table": "T1"},
	]

	def test_groups_by_printer_in_first_seen_order_then_waiter_slips(self):
		order = []
		with patch(f"{J}.print_on_printer", side_effect=lambda p, prints: order.append((p, prints))), patch(
			f"{J}.print_waiter_slips", side_effect=lambda slips: order.append(("SLIPS", slips))
		), patch(f"{J}.print_pending") as pending:
			jobs.print_order(self.ITEMS)
		self.assertEqual(
			order,
			[
				("P-KITCHEN", [["KOT-1", "K"], ["KOT-2", "K"]]),
				("P-BAR", [["KOT-1", "B"]]),
				("SLIPS", [{"invoice_id": "INV-1", "kot_names": ["KOT-1", "KOT-2"], "restaurant_table": "T1"}]),
			],
		)
		pending.assert_not_called()

	def test_items_without_printers_print_through_print_pending(self):
		items = [{"type": "kot", "id": "KOT-1"}, {"type": "kot", "id": "KOT-2"}]
		with patch(f"{J}.print_on_printer") as on_printer, patch(f"{J}.print_pending") as pending, patch(
			f"{J}.print_waiter_slips"
		) as slips:
			jobs.print_order(items)
		on_printer.assert_not_called()
		pending.assert_called_once_with(kot_names=["KOT-1", "KOT-2"])
		slips.assert_called_once_with([])

	def test_kot_with_no_printers_prints_nothing(self):
		with patch(f"{J}.print_on_printer") as on_printer, patch(f"{J}.print_pending") as pending, patch(
			f"{J}.print_waiter_slips"
		):
			jobs.print_order([{"type": "kot", "id": "KOT-1", "printers": []}])
		on_printer.assert_not_called()
		pending.assert_not_called()

	def test_one_printer_failing_still_prints_the_rest(self):
		calls = []

		def on_printer(printer, prints):
			calls.append(printer)
			if printer == "P-KITCHEN":
				raise RuntimeError("cups down")

		with patch(f"{J}.print_on_printer", side_effect=on_printer), patch(
			f"{J}.print_waiter_slips"
		) as slips, patch(f"{J}.frappe.log_error") as log_error:
			jobs.print_order(self.ITEMS)
		self.assertEqual(calls, ["P-KITCHEN", "P-BAR"])
		slips.assert_called_once()
		log_error.assert_called_once()

	def test_timeout_ends_the_job(self):
		with patch(f"{J}.print_on_printer", side_effect=JobTimeoutException("timeout")) as on_printer, patch(
			f"{J}.print_waiter_slips"
		) as slips, patch(f"{J}.frappe.log_error") as log_error:
			with self.assertRaises(JobTimeoutException):
				jobs.print_order(self.ITEMS)
		self.assertEqual(on_printer.call_count, 1)
		slips.assert_not_called()
		log_error.assert_not_called()

	def test_prints_real_kots_without_enqueueing(self):
		kot_1, kot_2 = MagicMock(), MagicMock()
		order = []
		kot_1.print_kot_on_printer.side_effect = lambda p, f: order.append(("KOT-1", p))
		kot_2.print_kot_on_printer.side_effect = lambda p, f: order.append(("KOT-2", p))
		with patch(f"{J}.frappe.get_doc", side_effect=[kot_1, kot_2, kot_1]), patch(
			f"{J}.frappe.enqueue"
		) as enqueue, patch(
			"ury.ury.api.ury_waiter_print.print_combined_waiter_order_slip",
			side_effect=lambda *a: order.append(("SLIP", a[0])),
		):
			jobs.print_order(self.ITEMS)
		enqueue.assert_not_called()
		self.assertEqual(
			order, [("KOT-1", "P-KITCHEN"), ("KOT-2", "P-KITCHEN"), ("KOT-1", "P-BAR"), ("SLIP", "INV-1")]
		)


class TestPrintOnPrinter(unittest.TestCase):
	def test_prints_in_order_loads_each_kot_once_and_isolates_failures(self):
		kot_1, kot_2 = MagicMock(), MagicMock()
		order = []
		kot_1.print_kot_on_printer.side_effect = lambda p, f: (order.append(("KOT-1", f)), 1 / 0 if f == "A" else None)
		kot_2.print_kot_on_printer.side_effect = lambda p, f: order.append(("KOT-2", f))
		with patch(f"{J}.frappe.get_doc", side_effect=[kot_1, kot_2]) as get_doc, patch(f"{J}.frappe.log_error"):
			jobs.print_on_printer("P-1", [["KOT-1", "A"], ["KOT-2", "A"], ["KOT-1", "B"]])
		self.assertEqual(order, [("KOT-1", "A"), ("KOT-2", "A"), ("KOT-1", "B")])
		self.assertEqual(get_doc.call_count, 2)


class TestPrintPending(unittest.TestCase):
	def test_prints_kots_in_order_then_waiter_slip_and_isolates_failures(self):
		kot_1, kot_2 = MagicMock(name="KOT-1"), MagicMock(name="KOT-2")
		order = []
		kot_1.multi_print_kot.side_effect = lambda **kw: (order.append("KOT-1"), 1 / 0)
		kot_2.multi_print_kot.side_effect = lambda **kw: order.append("KOT-2")

		with patch(f"{J}.frappe.get_doc", side_effect=[kot_1, kot_2]), patch(
			f"{J}._prefetch_kot_printer_rows", return_value={"rows": {}, "table_rooms": {}}
		) as prefetch, patch(f"{J}.frappe.log_error"), patch(
			"ury.ury.api.ury_waiter_print.print_combined_waiter_order_slip",
			side_effect=lambda *a: order.append("SLIP"),
		):
			jobs.print_pending(
				["KOT-1", "KOT-2"],
				[{"invoice_id": "INV-1", "kot_names": ["KOT-1", "KOT-2"], "restaurant_table": "T1"}],
			)

		self.assertEqual(order, ["KOT-1", "KOT-2", "SLIP"])
		prefetch.assert_called_once_with([kot_1, kot_2])
		kot_2.multi_print_kot.assert_called_once_with(printer_rows={"rows": {}, "table_rooms": {}})

	def test_prefetch_uses_one_query_per_doctype_and_groups_rows(self):
		kots = [
			frappe._dict(name="K1", pos_profile="POS-1", production="Kitchen", restaurant_table="T1"),
			frappe._dict(name="K2", pos_profile="POS-1", production="Bar", restaurant_table=None),
		]
		printer_rows = [
			frappe._dict(parenttype="URY Production Unit", parent="Kitchen", printer="P-K"),
			frappe._dict(parenttype="URY Room", parent="Room-1", printer="P-R"),
			frappe._dict(parenttype="POS Profile", parent="POS-1", printer="P-POS"),
		]

		def get_all(doctype, **kwargs):
			if doctype == "URY Table":
				return [frappe._dict(name="T1", restaurant_room="Room-1")]
			return printer_rows

		with patch(f"{J}.frappe.get_all", side_effect=get_all) as mock_get_all:
			result = jobs._prefetch_kot_printer_rows(kots)

		self.assertEqual(mock_get_all.call_count, 2)
		self.assertEqual(result["table_rooms"], {"T1": "Room-1"})
		rows = result["rows"]
		self.assertEqual([r.printer for r in rows[("URY Production Unit", "Kitchen")]], ["P-K"])
		self.assertEqual(rows[("URY Production Unit", "Bar")], [])
		self.assertEqual([r.printer for r in rows[("URY Room", "Room-1")]], ["P-R"])
		self.assertEqual([r.printer for r in rows[("POS Profile", "POS-1")]], ["P-POS"])


class TestMultiPrintKotWithPrefetch(unittest.TestCase):
	def test_prefetched_rows_route_like_the_queries(self):
		kot = frappe.new_doc("URY KOT")
		kot.name = "KOT-PF-1"
		kot.pos_profile = "POS-1"
		kot.production = "Kitchen"
		kot.restaurant_table = "T1"
		kot.table_takeaway = 0
		row = lambda p: frappe._dict(  # noqa: E731
			printer=p, custom_kot_print_format="F", custom_kot_print=1, custom_block_takeaway_kot=0
		)
		prefetched = {
			"rows": {
				("POS Profile", "POS-1"): [row("P-POS")],
				("URY Production Unit", "Kitchen"): [row("P-K")],
				("URY Room", "Room-1"): [row("P-R")],
			},
			"table_rooms": {"T1": "Room-1"},
		}
		printed = []

		def get_doc(doctype, name, *a, **kw):
			doc = MagicMock()
			doc.print_doc.side_effect = lambda **k: printed.append(name)
			return doc

		with patch("frappe.get_all") as get_all, patch("frappe.db.get_value") as get_value, patch(
			"frappe.get_doc", side_effect=get_doc
		):
			kot.multi_print_kot(printer_rows=prefetched)

		get_all.assert_not_called()
		get_value.assert_not_called()
		# Dine-in with unit and room printers: unit then room, never POS.
		self.assertEqual(printed, ["P-K", "P-R"])


class TestJobTimeout(_TransactionCase):
	"""A job timeout must end the job. Swallowing it (as `except Exception` does, since
	JobTimeoutException is an Exception) leaves later prints with no alarm, and RQ then
	kills the horse: "Work-horse terminated unexpectedly; waitpid returned None"."""

	def test_job_gets_a_timeout_per_print(self):
		jobs.queue_kot_print("KOT-1")
		jobs.queue_kot_print("KOT-2")
		jobs.queue_waiter_slip("INV-1", ["KOT-1", "KOT-2"], "T1")
		printers = {"KOT-1": [["P-KITCHEN", "K"], ["P-BAR", "B"]], "KOT-2": [["P-KITCHEN", "K"]]}
		with patch(f"{J}.frappe.enqueue") as enqueue, patch(f"{J}._kot_printers", return_value=printers):
			self.after_commit.run()
		enqueue.assert_called_once()
		# 3 KOT prints + 1 waiter slip
		self.assertEqual(enqueue.call_args.kwargs["timeout"], 4 * jobs.PRINT_TIMEOUT_SECONDS)

	def test_routing_failure_timeout_covers_kots_and_slips(self):
		jobs.queue_kot_print("KOT-1")
		jobs.queue_waiter_slip("INV-1", ["KOT-1"], "T1")
		with patch(f"{J}.frappe.enqueue") as enqueue, patch(
			f"{J}._kot_printers", side_effect=Exception("routing")
		), patch(f"{J}.frappe.log_error"):
			self.after_commit.run()
		enqueue.assert_called_once()
		self.assertEqual(enqueue.call_args.kwargs["timeout"], 2 * jobs.PRINT_TIMEOUT_SECONDS)

	def test_inline_fallback_does_not_pass_timeout_to_the_print_function(self):
		jobs.queue_kot_print("KOT-1")
		with patch(f"{J}.frappe.enqueue", side_effect=Exception("redis down")), patch(f"{J}.frappe.log_error"), patch(
			f"{J}._kot_printers", return_value={"KOT-1": [["P-1", "F"]]}
		), patch(f"{J}.print_order") as order:
			self.after_commit.run()
		order.assert_called_once_with(items=[{"type": "kot", "id": "KOT-1", "printers": [["P-1", "F"]]}])

	def test_print_on_printer_stops_at_the_timeout(self):
		kot = MagicMock()
		kot.print_kot_on_printer.side_effect = JobTimeoutException("Task exceeded maximum timeout value")
		with patch(f"{J}.frappe.get_doc", return_value=kot), patch(f"{J}.frappe.log_error") as log_error:
			with self.assertRaises(JobTimeoutException):
				jobs.print_on_printer("P-1", [["KOT-1", "A"], ["KOT-2", "A"]])
		self.assertEqual(kot.print_kot_on_printer.call_count, 1)
		log_error.assert_not_called()

	def test_print_waiter_slips_stops_at_the_timeout(self):
		slips = [
			{"invoice_id": "INV-1", "kot_names": ["K1"], "restaurant_table": "T1"},
			{"invoice_id": "INV-2", "kot_names": ["K2"], "restaurant_table": "T1"},
		]
		with patch(
			"ury.ury.api.ury_waiter_print.print_combined_waiter_order_slip",
			side_effect=JobTimeoutException("timeout"),
		) as slip, patch(f"{J}.frappe.log_error") as log_error:
			with self.assertRaises(JobTimeoutException):
				jobs.print_waiter_slips(slips)
		self.assertEqual(slip.call_count, 1)
		log_error.assert_not_called()

	def test_print_pending_stops_at_the_timeout(self):
		kot_1, kot_2 = MagicMock(), MagicMock()
		kot_1.multi_print_kot.side_effect = JobTimeoutException("timeout")
		with patch(f"{J}.frappe.get_doc", side_effect=[kot_1, kot_2]), patch(
			f"{J}._prefetch_kot_printer_rows", return_value=None
		), patch(f"{J}.frappe.log_error") as log_error, patch(f"{J}.print_waiter_slips") as slips:
			with self.assertRaises(JobTimeoutException):
				jobs.print_pending(["KOT-1", "KOT-2"], [{"invoice_id": "INV-1"}])
		kot_2.multi_print_kot.assert_not_called()
		slips.assert_not_called()
		log_error.assert_not_called()

	def test_print_pending_still_isolates_ordinary_failures(self):
		kot_1, kot_2 = MagicMock(), MagicMock()
		kot_1.multi_print_kot.side_effect = RuntimeError("printer offline")
		with patch(f"{J}.frappe.get_doc", side_effect=[kot_1, kot_2]), patch(
			f"{J}._prefetch_kot_printer_rows", return_value=None
		), patch(f"{J}.frappe.log_error"), patch(f"{J}.print_waiter_slips"):
			jobs.print_pending(["KOT-1", "KOT-2"], [])
		kot_2.multi_print_kot.assert_called_once()


class TestTimeoutPropagatesThroughPrintLayers(unittest.TestCase):
	def test_print_kot_on_printer_reraises_the_timeout_and_logs_other_errors(self):
		kot = MagicMock()
		kot.name = "KOT-1"
		printer = MagicMock()
		with patch("ury.ury.doctype.ury_kot.ury_kot.frappe.get_doc", return_value=printer):
			printer.print_doc.side_effect = JobTimeoutException("timeout")
			with self.assertRaises(JobTimeoutException):
				ury_kot.URYKOT.print_kot_on_printer(kot, "P-1", "Fmt")
			printer.print_doc.side_effect = RuntimeError("boom")
			ury_kot.URYKOT.print_kot_on_printer(kot, "P-1", "Fmt")  # logged, not raised

	def _service_call(self, cups, get_print):
		from ury.ury.printing import service

		printer = frappe._dict(name="P", server_ip="localhost", port=631, printer_name="Tr")
		target = frappe._dict(name="KOT-1", doctype="URY KOT")
		with patch.dict("sys.modules", {"cups": cups}), patch(
			f"{S}.frappe.get_doc", side_effect=[printer, target]
		), patch(f"{S}.validate_print_permission"), patch(
			f"{S}._build_print_job_metadata", return_value={}
		), patch(f"{S}.frappe.get_print", get_print), patch(f"{S}._fail_print_job", return_value={"status": "Failure"}) as fail:
			result = service.submit_and_monitor_print_job("URY KOT", "KOT-1", "P", "Fmt")
		return result, fail

	def test_pdf_render_timeout_ends_the_job_instead_of_failing_the_print(self):
		with self.assertRaises(JobTimeoutException):
			self._service_call(MagicMock(), MagicMock(side_effect=JobTimeoutException("timeout")))

	def test_cups_connect_timeout_ends_the_job(self):
		cups = MagicMock()
		cups.Connection.side_effect = JobTimeoutException("timeout")
		with self.assertRaises(JobTimeoutException):
			self._service_call(cups, MagicMock())

	def test_ordinary_render_error_is_still_recorded_as_a_failed_print(self):
		result, fail = self._service_call(MagicMock(), MagicMock(side_effect=RuntimeError("chromium")))
		self.assertEqual(result["status"], "Failure")
		self.assertEqual(fail.call_args.args[1], "PDF_RENDER")


if __name__ == "__main__":
	unittest.main()


class TestKotPrintSubmissionFailure(unittest.TestCase):
	def _publish(self, **print_doc):
		kot = frappe.get_doc(
			{"doctype": "URY KOT", "name": "KOT-1", "owner": "cashier@example.com",
			 "restaurant_table": "T1", "production": "Kitchen"}
		)
		printer = MagicMock()
		printer.print_doc.configure_mock(**print_doc)
		with patch.object(frappe, "get_doc", return_value=printer), patch.object(frappe, "publish_realtime") as publish:
			kot.print_kot_on_printer("P1", "Standard")
		return publish

	def test_user_is_told_when_the_job_cannot_be_submitted(self):
		for failure in ({"side_effect": RuntimeError("boom")}, {"return_value": {"status": "Failure"}}):
			publish = self._publish(**failure)
			event, payload = publish.call_args.args
			self.assertEqual(event, "kot_print_failed")
			self.assertEqual(publish.call_args.kwargs["user"], "cashier@example.com")
			self.assertIn("T1 (Kitchen)", payload["message"])

	def test_no_second_message_for_a_failure_the_finalizer_reports(self):
		publish = self._publish(return_value={"status": "Failure", "failure_stage": "CUPS_SUBMIT"})
		publish.assert_not_called()
