# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# See license.txt

"""KOT and waiter-slip printing after commit in one priority job per order
(tracks/sa-sync-order-performance, Plan v2). Mock-based, no data written."""

import unittest
from unittest.mock import MagicMock, patch

import frappe
from rq.timeouts import BaseTimeoutException, JobTimeoutException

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

	def _run_flush(self, queue="pos"):
		"""Run the after_commit callbacks with the print queue fixed. Returns the frappe.enqueue mock."""
		with patch(f"{J}.frappe.enqueue") as enqueue, patch(f"{J}.get_print_queue", return_value=queue):
			self.after_commit.run()
		return enqueue


class TestQueueAndFlush(_TransactionCase):
	ROUTES = {"P-KITCHEN": [["KOT-1", "Kitchen"], ["KOT-2", "Kitchen"]], "P-BAR": [["KOT-1", "Bar"]]}

	def test_on_submit_queues_print_and_does_not_print_inline(self):
		doc = MagicMock()
		doc.name = "KOT-1"
		with patch(f"{J}.frappe.enqueue") as enqueue:
			ury_kot.URYKOT.on_submit(doc)
		doc.multi_print_kot.assert_not_called()
		doc.print_kot_on_printer.assert_not_called()
		doc.kotDisplayRealtime.assert_called_once()
		enqueue.assert_not_called()
		enqueue = self._run_flush()
		enqueue.assert_called_once()

	def test_one_order_enqueues_one_at_front_pos_job_with_items_in_submit_order(self):
		jobs.queue_kot_print("KOT-1")
		jobs.queue_kot_print("KOT-2")
		jobs.queue_kot_print("KOT-1")
		jobs.queue_kot_print("KOT-3")
		jobs.queue_waiter_slip("INV-1", ["KOT-1", "KOT-2", "KOT-3"], "T1")
		self.assertEqual(len(self.after_commit.funcs), 1)

		enqueue = self._run_flush()

		enqueue.assert_called_once()
		self.assertEqual(enqueue.call_args.args[0], jobs.ORDER_PRINT_JOB)
		self.assertEqual(enqueue.call_args.kwargs["queue"], "pos")
		self.assertIs(enqueue.call_args.kwargs["at_front"], True)
		# 3 KOTs x 2 + 1 slip = 7 prints
		self.assertEqual(enqueue.call_args.kwargs["timeout"], jobs.PRINT_TIMEOUT_SECONDS * 7)
		self.assertEqual(
			enqueue.call_args.kwargs["items"],
			[
				{"type": "kot", "id": "KOT-1"},
				{"type": "kot", "id": "KOT-2"},
				{"type": "kot", "id": "KOT-3"},
				{
					"type": "waiter_slip",
					"id": "INV-1",
					"kot_names": ["KOT-1", "KOT-2", "KOT-3"],
					"restaurant_table": "T1",
				},
			],
		)

	def test_flush_does_no_routing_or_doc_loading(self):
		jobs.queue_kot_print("KOT-1")
		jobs.queue_waiter_slip("INV-1", ["KOT-1"], "T1")

		with patch(f"{J}._prints_by_printer", return_value=self.ROUTES) as routing, patch(
			f"{J}.frappe.get_doc"
		) as get_doc:
			enqueue = self._run_flush()

		routing.assert_not_called()
		get_doc.assert_not_called()
		enqueue.assert_called_once()

	def test_rollback_discards_queue(self):
		jobs.queue_kot_print("KOT-1")
		self.after_rollback.run()
		enqueue = self._run_flush()
		enqueue.assert_not_called()

	def test_next_transaction_registers_again(self):
		jobs.queue_kot_print("KOT-1")
		self._run_flush()
		jobs.queue_kot_print("KOT-2")
		self.assertEqual(len(self.after_commit.funcs), 1)

	def test_enqueue_failure_prints_inline(self):
		jobs.queue_kot_print("KOT-1")
		jobs.queue_waiter_slip("INV-1", ["KOT-1"], "T1")
		with patch(f"{J}.frappe.enqueue", side_effect=Exception("redis down")), patch(
			f"{J}.frappe.log_error"
		) as log_error, patch(f"{J}._prints_by_printer", return_value={"P-1": [["KOT-1", "F"]]}), patch(
			f"{J}.print_on_printer"
		) as on_printer, patch(f"{J}.print_waiter_slips") as slips:
			self.after_commit.run()
		log_error.assert_called_once()
		on_printer.assert_called_once_with("P-1", [["KOT-1", "F"]])
		slips.assert_called_once_with([{"invoice_id": "INV-1", "kot_names": ["KOT-1"], "restaurant_table": "T1"}])

	def test_print_flush_registered_after_menu_availability_flush_is_enqueued_last(self):
		"""Menu availability update is queued during reservation, before KOT submit. after_commit
		runs in registration order, so on the shared `short` fallback the print
		job is enqueued last and, being at_front too, runs first."""
		from ury.ury.api import ury_bom_compiler

		ury_bom_compiler._take_pending_menu_availability_updates()
		ury_bom_compiler._queue_menu_availability_update("FLOUR", "Branch A", "Company A", top_level_item="MENU-A")
		jobs.queue_kot_print("KOT-1")

		enqueue = self._run_flush(queue="short")

		methods = [c.args[0] for c in enqueue.call_args_list]
		self.assertEqual(methods, ["ury.ury.api.ury_bom_compiler.publish_pending_menu_availability_updates", jobs.ORDER_PRINT_JOB])
		self.assertTrue(all(c.kwargs["at_front"] and c.kwargs["queue"] == "short" for c in enqueue.call_args_list))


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


class TestPrintQueue(unittest.TestCase):
	def test_pos_when_configured(self):
		with patch(f"{J}.frappe.get_conf", return_value=frappe._dict(workers={"pos": {"background_workers": 2}})):
			self.assertEqual(jobs.get_print_queue(), "pos")

	def test_short_when_no_pos_worker(self):
		for conf in (frappe._dict(), frappe._dict(workers={}), frappe._dict(workers={"other": {}})):
			with patch(f"{J}.frappe.get_conf", return_value=conf):
				self.assertEqual(jobs.get_print_queue(), "short")


class TestPrintOrder(unittest.TestCase):
	ROUTES = {"P-KITCHEN": [["KOT-1", "Kitchen"], ["KOT-2", "Kitchen"]], "P-BAR": [["KOT-1", "Bar"]]}
	ITEMS = [
		{"type": "kot", "id": "KOT-1"},
		{"type": "kot", "id": "KOT-2"},
		{"type": "waiter_slip", "id": "INV-1", "kot_names": ["KOT-1", "KOT-2"], "restaurant_table": "T1"},
	]
	SLIP = {"invoice_id": "INV-1", "kot_names": ["KOT-1", "KOT-2"], "restaurant_table": "T1"}

	def test_prints_each_printer_in_order_then_waiter_slips_last(self):
		order = []
		with patch(f"{J}._prints_by_printer", return_value=self.ROUTES) as routing, patch(
			f"{J}.print_on_printer", side_effect=lambda printer, prints: order.append(("printer", printer, prints))
		), patch(f"{J}.print_waiter_slips", side_effect=lambda slips: order.append(("slips", slips))):
			jobs.print_order(self.ITEMS)

		routing.assert_called_once_with(["KOT-1", "KOT-2"])
		self.assertEqual(
			order,
			[
				("printer", "P-KITCHEN", [["KOT-1", "Kitchen"], ["KOT-2", "Kitchen"]]),
				("printer", "P-BAR", [["KOT-1", "Bar"]]),
				("slips", [self.SLIP]),
			],
		)

	def test_routing_failure_prints_everything_via_print_pending_in_the_same_job(self):
		with patch(f"{J}._prints_by_printer", side_effect=Exception("db")), patch(
			f"{J}.frappe.log_error"
		) as log_error, patch(f"{J}.print_pending") as print_pending, patch(f"{J}.print_on_printer") as on_printer, patch(
			f"{J}.print_waiter_slips"
		) as slips:
			jobs.print_order(self.ITEMS)

		log_error.assert_called_once()
		print_pending.assert_called_once_with(kot_names=["KOT-1", "KOT-2"], waiter_slips=[self.SLIP])
		on_printer.assert_not_called()
		slips.assert_not_called()

	def test_routing_timeout_propagates_and_does_not_fall_back(self):
		with patch(f"{J}._prints_by_printer", side_effect=BaseTimeoutException("timeout")), patch(
			f"{J}.frappe.log_error"
		) as log_error, patch(f"{J}.print_pending") as print_pending:
			with self.assertRaises(BaseTimeoutException):
				jobs.print_order(self.ITEMS)

		print_pending.assert_not_called()
		log_error.assert_not_called()

	def test_ignores_unknown_item_types_and_accepts_empty_items(self):
		items = [{"type": "mystery", "id": "X"}, {"type": "kot", "id": "KOT-1"}]
		with patch(f"{J}._prints_by_printer", return_value={}) as routing, patch(
			f"{J}.print_on_printer"
		) as on_printer, patch(f"{J}.print_waiter_slips") as slips:
			jobs.print_order(items)
			routing.assert_called_once_with(["KOT-1"])
			on_printer.assert_not_called()
			slips.assert_called_once_with([])

			routing.reset_mock()
			slips.reset_mock()
			jobs.print_order([])
			routing.assert_called_once_with([])
			slips.assert_called_once_with([])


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

	def test_order_job_gets_a_timeout_per_print(self):
		jobs.queue_kot_print("KOT-1")
		jobs.queue_kot_print("KOT-2")
		jobs.queue_waiter_slip("INV-1", ["KOT-1", "KOT-2"], "T1")
		enqueue = self._run_flush()
		per_print = jobs.PRINT_TIMEOUT_SECONDS
		# 2 KOTs x 2 + 1 slip = 5 prints
		self.assertEqual(enqueue.call_args.kwargs["timeout"], 5 * per_print)

	def test_job_timeout_is_at_least_one_print(self):
		self.assertEqual(jobs._job_timeout(0), jobs.PRINT_TIMEOUT_SECONDS)

	def test_inline_fallback_does_not_pass_timeout_to_the_print_function(self):
		jobs.queue_kot_print("KOT-1")
		with patch(f"{J}.frappe.enqueue", side_effect=Exception("redis down")), patch(f"{J}.frappe.log_error"), patch(
			f"{J}.print_order"
		) as print_order:
			self.after_commit.run()
		print_order.assert_called_once()
		self.assertEqual(print_order.call_args.kwargs, {"items": [{"type": "kot", "id": "KOT-1"}]})

	def test_print_order_stops_at_the_timeout_while_printing(self):
		items = [{"type": "kot", "id": "KOT-1"}, {"type": "waiter_slip", "id": "INV-1", "kot_names": ["KOT-1"], "restaurant_table": "T1"}]
		routes = {"P-1": [["KOT-1", "F"]], "P-2": [["KOT-1", "G"]]}
		with patch(f"{J}._prints_by_printer", return_value=routes), patch(
			f"{J}.print_on_printer", side_effect=JobTimeoutException("timeout")
		) as on_printer, patch(f"{J}.print_waiter_slips") as slips, patch(f"{J}.frappe.log_error") as log_error:
			with self.assertRaises(JobTimeoutException):
				jobs.print_order(items)
		on_printer.assert_called_once()
		slips.assert_not_called()
		log_error.assert_not_called()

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
