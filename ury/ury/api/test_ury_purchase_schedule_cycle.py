# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Unit tests for the interval purchasing cycle. The new tables/fields are not required:
schedules are in-memory controllers and every DB / document call is mocked."""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import getdate

from ury.ury.api import ury_purchase_schedule as ps
from ury.ury.doctype.ury_purchase_schedule.test_ury_purchase_schedule import make_schedule

MOD = "ury.ury.api.ury_purchase_schedule"
MONDAY = getdate("2026-12-07")


def schedule(**kwargs):
	kwargs.setdefault("name", "SCH-1")
	items = kwargs.pop("items", [])
	doc = make_schedule(**kwargs)
	doc.items = [frappe._dict(row) for row in items]
	return doc


def row(item_code, **kwargs):
	return frappe._dict(item_code=item_code, supplier=kwargs.pop("supplier", None), **kwargs)


def proj(item_code, qty=5, **kwargs):
	base = dict(
		item_code=item_code,
		item_group="G1",
		suggested_qty=qty,
		blocker=None,
		reason="",
		purchase_uom="Packet",
		stock_uom="Kg",
		conversion_factor=5,
		lead_time_days=2,
		avg_daily_consumption=1.5,
		coverage_days=9,
		forecast_qty=13.5,
		buffer_qty=1.35,
		projected_available=3,
	)
	base.update(kwargs)
	return base


class TestWeeklyDue(FrappeTestCase):
	def test_right_weekday_no_last_cycle(self):
		self.assertTrue(ps.is_schedule_due(schedule(), MONDAY))

	def test_wrong_weekday(self):
		self.assertFalse(ps.is_schedule_due(schedule(), getdate("2026-12-08")))

	def test_repeat_two_weeks_too_recent(self):
		doc = schedule(repeat_every_weeks=2, last_cycle_date="2026-11-30")
		self.assertFalse(ps.is_schedule_due(doc, MONDAY))

	def test_repeat_two_weeks_elapsed(self):
		doc = schedule(repeat_every_weeks=2, last_cycle_date="2026-11-23")
		self.assertTrue(ps.is_schedule_due(doc, MONDAY))

	def test_last_cycle_too_recent(self):
		self.assertFalse(ps.is_schedule_due(schedule(last_cycle_date="2026-12-07"), MONDAY))

	def test_next_cycle_date(self):
		doc = schedule(last_cycle_date="2026-12-07", repeat_every_weeks=2)
		self.assertEqual(ps.compute_next_cycle_date(doc, MONDAY), getdate("2026-12-21"))
		self.assertEqual(ps.compute_next_cycle_date(schedule(), getdate("2026-12-08")), getdate("2026-12-14"))


class TestFixedDaysDue(FrappeTestCase):
	def fixed(self, items, **kw):
		return schedule(schedule_type="Fixed Days", interval_days=30, items=items, **kw)

	def test_never_ordered_is_due(self):
		doc = self.fixed([row("A")])
		with patch(f"{MOD}._draft_item_codes", return_value=set()):
			self.assertEqual([r.item_code for r in ps.due_rows(doc, MONDAY)], ["A"])
		self.assertTrue(ps.is_schedule_due(doc, MONDAY))

	def test_interval_not_elapsed(self):
		doc = self.fixed([row("A", last_ordered_date="2026-12-01")])
		with patch(f"{MOD}._draft_item_codes", return_value=set()):
			self.assertEqual(ps.due_rows(doc, MONDAY), [])
		self.assertFalse(ps.is_schedule_due(doc, MONDAY))

	def test_override_interval(self):
		doc = self.fixed(
			[row("A", last_ordered_date="2026-12-01", interval_days_override=5), row("B", last_ordered_date="2026-12-01")]
		)
		with patch(f"{MOD}._draft_item_codes", return_value=set()):
			self.assertEqual([r.item_code for r in ps.due_rows(doc, MONDAY)], ["A"])

	def test_draft_mr_items_excluded(self):
		doc = self.fixed([row("A"), row("B")])
		with patch(f"{MOD}._draft_item_codes", return_value={"A"}):
			self.assertEqual([r.item_code for r in ps.due_rows(doc, MONDAY)], ["B"])

	def test_weekly_all_rows_minus_drafts(self):
		doc = schedule(items=[row("A"), row("B")])
		with patch(f"{MOD}._draft_item_codes", return_value={"B"}):
			self.assertEqual([r.item_code for r in ps.due_rows(doc, MONDAY)], ["A"])

	def test_next_cycle_date_earliest_row(self):
		doc = self.fixed([row("A", last_ordered_date="2026-12-01"), row("B", last_ordered_date="2026-12-05")])
		self.assertEqual(ps.compute_next_cycle_date(doc, MONDAY), getdate("2026-12-31"))


class TestCreateCycle(FrappeTestCase):
	def setUp(self):
		self.doc = schedule(items=[row("A"), row("B"), row("C")], warehouse="WH - TC", company="Test Co")
		self.cycle = MONDAY
		self.today = getdate("2026-12-07")

	def run_cycle(self, projection, existing=None, rows=None):
		mr = MagicMock()
		mr.name = "MR-1"
		with patch(f"{MOD}.frappe.db.get_value") as get_value, \
				patch(f"{MOD}.frappe.db.set_value") as set_value, \
				patch(f"{MOD}._existing_cycle_material_request", return_value=existing), \
				patch(f"{MOD}.build_projection", return_value=projection) as build, \
				patch(f"{MOD}.frappe.get_doc", return_value=mr) as get_doc, \
				patch(f"{MOD}.nowdate", return_value="2026-12-07"), \
				patch(f"{MOD}._notify_purchase_managers") as notify, \
				patch(f"{MOD}._add_skipped_comment") as comment:
			result = ps._create_cycle(self.doc, self.cycle, self.doc.items if rows is None else rows)
		return result, dict(
			get_value=get_value, set_value=set_value, build=build, get_doc=get_doc, notify=notify, comment=comment, mr=mr
		)

	def test_existing_returns_it_and_inserts_nothing(self):
		result, m = self.run_cycle([proj("A")], existing="MR-OLD")
		self.assertEqual(result, {"material_request": "MR-OLD", "skipped": [], "existing": True})
		m["get_doc"].assert_not_called()
		m["build"].assert_not_called()
		m["set_value"].assert_not_called()

	def test_locks_schedule_row(self):
		_, m = self.run_cycle([proj("A")])
		self.assertTrue(m["get_value"].call_args.kwargs["for_update"])

	def test_mr_dict_built(self):
		projection = [proj("A", 5, lead_time_days=2), proj("B", 2, item_group="G2", lead_time_days=0)]
		result, m = self.run_cycle(projection)
		self.assertEqual(result, {"material_request": "MR-1", "skipped": [], "existing": False})
		mr_dict = m["get_doc"].call_args.args[0]
		self.assertEqual(mr_dict["material_request_type"], "Purchase")
		self.assertEqual(mr_dict["company"], "Test Co")
		self.assertEqual(mr_dict["set_warehouse"], "WH - TC")
		self.assertEqual(mr_dict["transaction_date"], MONDAY)
		self.assertEqual(mr_dict["custom_ury_purchase_schedule"], "SCH-1")
		self.assertEqual(mr_dict["custom_ury_cycle_date"], MONDAY)
		self.assertEqual(mr_dict["schedule_date"], getdate("2026-12-07"))
		first, second = mr_dict["items"]
		self.assertEqual([first["item_code"], second["item_code"]], ["A", "B"])
		self.assertEqual(
			(first["qty"], first["uom"], first["conversion_factor"], first["warehouse"]), (5, "Packet", 5, "WH - TC")
		)
		self.assertEqual(first["schedule_date"], getdate("2026-12-09"))
		self.assertEqual(second["schedule_date"], MONDAY)
		self.assertEqual(first["custom_ury_avg_daily_consumption"], 1.5)
		self.assertEqual(first["custom_ury_coverage_days"], 9)
		self.assertEqual(first["custom_ury_forecast_qty"], 13.5)
		self.assertEqual(first["custom_ury_buffer_qty"], 1.35)
		self.assertEqual(first["custom_ury_projected_available"], 3)
		self.assertEqual(first["custom_ury_suggested_qty"], 5)
		m["mr"].insert.assert_called_once()
		m["notify"].assert_called_once()

	def test_schedule_date_never_before_today(self):
		self.cycle = getdate("2026-12-01")
		_, m = self.run_cycle([proj("A", lead_time_days=2)])
		item = m["get_doc"].call_args.args[0]["items"][0]
		self.assertEqual(item["schedule_date"], self.today)

	def test_zero_and_blocked_rows_skipped_and_reported(self):
		projection = [
			proj("A", 5),
			proj("B", 0, reason="Projected stock covers the target"),
			proj("C", 4, blocker="Missing UOM conversion"),
		]
		result, m = self.run_cycle(projection)
		self.assertEqual(
			result["skipped"],
			[
				{"item_code": "B", "reason": "Projected stock covers the target"},
				{"item_code": "C", "reason": "Missing UOM conversion"},
			],
		)
		self.assertEqual(len(m["get_doc"].call_args.args[0]["items"]), 1)
		m["comment"].assert_called_once_with("MR-1", "SCH-1", result["skipped"])

	def test_existing_is_returned_even_when_no_rows_are_left(self):
		# Manual run drops items already on a draft MR; a second click must still return that MR.
		result, m = self.run_cycle([], existing="MR-OLD", rows=[])
		self.assertEqual(result, {"material_request": "MR-OLD", "skipped": [], "existing": True})
		m["build"].assert_not_called()
		m["set_value"].assert_not_called()

	def test_no_rows_no_mr(self):
		result, m = self.run_cycle([], rows=[])
		self.assertEqual(result, {"material_request": None, "skipped": [], "existing": False})
		m["build"].assert_not_called()
		m["set_value"].assert_not_called()

	def test_nothing_to_order_comments_on_schedule_without_mr(self):
		result, m = self.run_cycle([proj("A", 0, reason="No consumption")])
		self.assertIsNone(result["material_request"])
		m["get_doc"].assert_not_called()
		m["comment"].assert_called_once_with(None, "SCH-1", result["skipped"])
		m["notify"].assert_not_called()
		# L-3: a cycle with no request does not stamp last_cycle_date
		m["set_value"].assert_not_called()

	def test_schedule_dates_set(self):
		_, m = self.run_cycle([proj("A")])
		args = m["set_value"].call_args
		self.assertEqual(args.args[:2], ("URY Purchase Schedule", "SCH-1"))
		self.assertEqual(args.args[2]["last_cycle_date"], MONDAY)
		self.assertEqual(args.args[2]["next_cycle_date"], getdate("2026-12-14"))

	def test_last_cycle_date_does_not_move_back(self):
		self.doc.last_cycle_date = "2026-12-14"
		_, m = self.run_cycle([proj("A")])
		self.assertEqual(getdate(m["set_value"].call_args.args[2]["last_cycle_date"]), getdate("2026-12-14"))


class TestManualRun(FrappeTestCase):
	def run_manual(self, doc, cycle, existing=None):
		with patch(f"{MOD}.frappe.has_permission"), \
				patch(f"{MOD}.frappe.get_doc", return_value=doc), \
				patch(f"{MOD}._existing_cycle_material_request", return_value=existing), \
				patch(f"{MOD}._draft_item_codes", return_value={"A"}), \
				patch(f"{MOD}._create_cycle", return_value={"material_request": "MR-1"}) as create:
			result = ps.create_purchase_cycle("SCH-1", cycle)
		return result, create

	def test_manual_excludes_draft_items_only(self):
		doc = schedule(items=[row("A"), row("B")])
		# 2026-12-07 is a Monday, the schedule's due weekday
		_, create = self.run_manual(doc, "2026-12-07")
		_, cycle_date, rows = create.call_args.args
		self.assertEqual(cycle_date, getdate("2026-12-07"))
		self.assertEqual([r.item_code for r in rows], ["B"])

	def test_disabled_schedule_is_refused(self):
		# F-2: the scheduler ignores disabled schedules; a manual run must too.
		doc = schedule(items=[row("A")], enabled=0)
		with self.assertRaises(frappe.ValidationError) as ctx:
			self.run_manual(doc, "2026-12-07")
		self.assertIn("disabled", str(ctx.exception).lower())
		self.assertIn("SCH-1", str(ctx.exception))

	def test_disabled_schedule_creates_nothing(self):
		doc = schedule(items=[row("A")], enabled=0)
		with patch(f"{MOD}._create_cycle") as create, self.assertRaises(frappe.ValidationError):
			with patch(f"{MOD}.frappe.has_permission"), patch(f"{MOD}.frappe.get_doc", return_value=doc):
				ps.create_purchase_cycle("SCH-1", "2026-12-07")
		create.assert_not_called()

	def test_not_due_day_is_refused_with_next_due_date(self):
		# F-3: Friday is not the Monday weekday; the message names the next due date.
		doc = schedule(items=[row("A")])
		with self.assertRaises(frappe.ValidationError) as ctx:
			_, create = self.run_manual(doc, "2026-12-11")
		self.assertIn("2026-12-14", str(ctx.exception))
		self.assertIn("not due", str(ctx.exception).lower())

	def test_not_due_day_creates_nothing(self):
		doc = schedule(items=[row("A")])
		with patch(f"{MOD}._create_cycle") as create, self.assertRaises(frappe.ValidationError):
			with patch(f"{MOD}.frappe.has_permission"), patch(f"{MOD}.frappe.get_doc", return_value=doc), \
					patch(f"{MOD}._existing_cycle_material_request", return_value=None):
				ps.create_purchase_cycle("SCH-1", "2026-12-11")
		create.assert_not_called()

	def test_repeat_click_on_not_due_day_returns_existing(self):
		# The request made on the due day is still returned on a repeat click, not refused.
		doc = schedule(items=[row("A")], last_cycle_date="2026-12-07")
		result, create = self.run_manual(doc, "2026-12-07", existing="MR-OLD")
		self.assertEqual(result, {"material_request": "MR-OLD", "skipped": [], "existing": True})
		create.assert_not_called()

	def test_due_day_manual_run_still_works(self):
		doc = schedule(items=[row("A"), row("B")])
		result, create = self.run_manual(doc, "2026-12-07")
		self.assertEqual(result["material_request"], "MR-1")
		create.assert_called_once()


class TestOnSubmit(FrappeTestCase):
	def mr(self, **kw):
		values = dict(
			name="MR-1",
			material_request_type="Purchase",
			custom_ury_purchase_schedule="SCH-1",
			custom_ury_cycle_date="2026-12-07",
			transaction_date="2026-12-07",
			items=[frappe._dict(name="MRI-1", item_code="A"), frappe._dict(name="MRI-2", item_code="B")],
		)
		values.update(kw)
		return frappe._dict(values)

	def test_ignores_without_schedule(self):
		with patch(f"{MOD}.enqueue_draft_purchase_orders_for_material_requests") as enqueue, \
				patch(f"{MOD}.frappe.get_doc") as get_doc:
			ps.on_material_request_submit(self.mr(custom_ury_purchase_schedule=None))
			ps.on_material_request_submit(self.mr(material_request_type="Material Transfer"))
		enqueue.assert_not_called()
		get_doc.assert_not_called()

	def test_enqueues_overrides_and_updates_last_ordered(self):
		doc = schedule(
			items=[row("A", supplier="SUP-A"), row("B", supplier=None), row("C", supplier="SUP-C")]
		)
		with patch(f"{MOD}.frappe.get_doc", return_value=doc), \
				patch(f"{MOD}.enqueue_draft_purchase_orders_for_material_requests") as enqueue, \
				patch(f"{MOD}._update_last_ordered") as update, \
				patch(f"{MOD}.frappe.db.set_value"), \
				patch(f"{MOD}.nowdate", return_value="2026-12-07"):
			ps.on_material_request_submit(self.mr())
		enqueue.assert_called_once_with(
			["MR-1"], {"MRI-1": "SUP-A"}, job_key="MR-1", context={"material_request": "MR-1"}
		)
		name, codes, date = update.call_args.args
		self.assertEqual((name, sorted(codes), date), ("SCH-1", ["A", "B"], "2026-12-07"))

	def test_update_last_ordered_scopes_to_items(self):
		qb = MagicMock()
		with patch(f"{MOD}.frappe.qb", qb):
			ps._update_last_ordered("SCH-1", ["A", "B"], "2026-12-07")
		update = qb.update.return_value
		update.set.assert_called_once()
		self.assertEqual(update.set.call_args.args[1], "2026-12-07")
		isin = qb.DocType.return_value.item_code.isin
		isin.assert_called_once_with(["A", "B"])

	def test_update_last_ordered_noop_without_items(self):
		qb = MagicMock()
		with patch(f"{MOD}.frappe.qb", qb):
			ps._update_last_ordered("SCH-1", [], "2026-12-07")
		qb.update.assert_not_called()


class TestScheduler(FrappeTestCase):
	def test_failure_logs_and_continues(self):
		good = schedule(name="SCH-OK", items=[row("A")])
		docs = {"SCH-BAD": RuntimeError("boom"), "SCH-OK": good}

		def get_doc(doctype, name):
			value = docs[name]
			if isinstance(value, Exception):
				raise value
			return value

		with patch(f"{MOD}.frappe.get_all", return_value=["SCH-BAD", "SCH-OK"]), \
				patch(f"{MOD}.frappe.get_doc", side_effect=get_doc), \
				patch(f"{MOD}.nowdate", return_value="2026-12-07"), \
				patch(f"{MOD}._draft_item_codes", return_value=set()), \
				patch(f"{MOD}._create_cycle") as create, \
				patch(f"{MOD}.frappe.log_error") as log_error, \
				patch(f"{MOD}.frappe.db.commit") as commit, \
				patch(f"{MOD}.frappe.db.rollback"):
			ps.create_due_purchase_cycles()
		log_error.assert_called_once()
		create.assert_called_once()
		self.assertEqual(create.call_args.args[0].name, "SCH-OK")
		commit.assert_called_once()

	def test_not_due_or_no_rows_skipped(self):
		wrong_day = schedule(name="S1", weekday="Tuesday", items=[row("A")])
		no_rows = schedule(name="S2", items=[row("A")])
		docs = {"S1": wrong_day, "S2": no_rows}
		with patch(f"{MOD}.frappe.get_all", return_value=["S1", "S2"]), \
				patch(f"{MOD}.frappe.get_doc", side_effect=lambda d, n: docs[n]), \
				patch(f"{MOD}.nowdate", return_value="2026-12-07"), \
				patch(f"{MOD}._draft_item_codes", return_value={"A"}), \
				patch(f"{MOD}._create_cycle") as create, \
				patch(f"{MOD}.frappe.db.commit"):
			ps.create_due_purchase_cycles()
		create.assert_not_called()
