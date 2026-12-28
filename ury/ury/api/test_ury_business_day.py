from datetime import date
from unittest.mock import patch

from frappe.tests import UnitTestCase

from ury.ury.api import ury_business_day as bd

EXCL = bd.EXCLUDE_TREATMENT


def ev(name="E1", event_type="Other", treatment="Keep in history", adj=0, notes=None, f="2026-12-01", t="2026-12-01"):
	return {
		"name": name, "event_type": event_type, "history_treatment": treatment,
		"forecast_adjustment_percent": adj, "notes": notes,
		"from_date": date.fromisoformat(f), "to_date": date.fromisoformat(t),
	}


class TestClassifyDay(UnitTestCase):
	def test_closed(self):
		r = bd.classify_day({"name": "X1", "is_closed": 1, "reason": "Pipe burst"}, [], False)
		self.assertEqual(r["state"], bd.DAY_CLOSED)
		self.assertEqual(r["exception"], "X1")
		self.assertIn("Pipe burst", r["labels"])

	def test_modified_hours(self):
		r = bd.classify_day({"name": "X", "is_closed": 0, "open_time": "10:00:00", "close_time": "15:00:00"}, [], True)
		self.assertEqual(r["state"], bd.DAY_MODIFIED_HOURS)
		self.assertIn("Opening hours 10:00-15:00", r["labels"])

	def test_normal_and_no_trading(self):
		self.assertEqual(bd.classify_day(None, [], True)["state"], bd.DAY_NORMAL)
		self.assertEqual(bd.classify_day(None, [], False)["state"], bd.DAY_NO_TRADING)

	def test_public_holiday_event_excluded(self):
		r = bd.classify_day(None, [ev(event_type="Public Holiday", treatment=EXCL)], True)
		self.assertEqual(r["state"], bd.DAY_EXCEPTIONAL)
		self.assertTrue(r["holiday"])

	def test_closed_public_holiday_exception(self):
		r = bd.classify_day({"name": "X", "is_closed": 1, "reason_category": "Public Holiday"}, [], False)
		self.assertEqual(r["state"], bd.DAY_CLOSED)
		self.assertTrue(r["holiday"])

	def test_unplanned_promotion(self):
		r = bd.classify_day(None, [ev(event_type="Unplanned Promotion", treatment=EXCL)], True)
		self.assertEqual(r["state"], bd.DAY_EXCEPTIONAL)
		self.assertFalse(r["holiday"])

	def test_keep_in_history(self):
		self.assertEqual(bd.classify_day(None, [ev(event_type="Festival")], True)["state"], bd.DAY_NORMAL)

	def test_closed_beats_event(self):
		r = bd.classify_day({"name": "X", "is_closed": 1}, [ev(treatment=EXCL)], True)
		self.assertEqual(r["state"], bd.DAY_CLOSED)

	def test_dip_flag(self):
		r = bd.classify_day(None, [ev(event_type=bd.DIP_EVENT_TYPE, notes="Rain")], True)
		self.assertTrue(r["dip"])
		self.assertIn(f"{bd.DIP_EVENT_TYPE}: Rain", r["labels"])



class TestGetDayStates(UnitTestCase):
	def test_assignment_and_branch_passthrough(self):
		d1, d2, d3 = date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)
		events = [ev("E1", "Public Holiday", EXCL, f="2026-12-01", t="2026-12-02")]
		with (
			patch.object(bd, "_load_exceptions", return_value={d3: {"name": "X", "is_closed": 1}}) as le,
			patch.object(bd, "_load_events", return_value=events) as lv,
			patch.object(bd, "get_traded_business_dates", return_value={d1, d2}) as lt,
		):
			r = bd.get_day_states("BR1", ["2026-12-01", d2, "2026-12-03"], company="C")
		self.assertEqual(r["2026-12-01"]["state"], bd.DAY_EXCEPTIONAL)
		self.assertEqual(r["2026-12-02"]["events"], ["E1"])
		self.assertEqual(r["2026-12-03"]["state"], bd.DAY_CLOSED)
		self.assertEqual(le.call_args[0][0], "BR1")
		self.assertEqual(lv.call_args[0][0], "BR1")
		self.assertEqual(lt.call_args[0][0], "BR1")
		self.assertEqual(lt.call_args[0][2], "C")


class TestPlanDateContext(UnitTestCase):
	def _ctx(self, events):
		with (
			patch.object(bd, "_load_exceptions", return_value={}),
			patch.object(bd, "_load_events", return_value=events),
			patch.object(bd, "get_dip_downlift_percent", return_value=20),
		):
			return bd.get_plan_date_context("BR1", "2026-12-01")

	def test_dip_negative(self):
		self.assertEqual(self._ctx([ev(event_type=bd.DIP_EVENT_TYPE, adj=-30)])["dip_percent"], 30)

	def test_dip_default(self):
		self.assertEqual(self._ctx([ev(event_type=bd.DIP_EVENT_TYPE, adj=0)])["dip_percent"], 20)

	def test_dip_clamped(self):
		self.assertEqual(self._ctx([ev(event_type=bd.DIP_EVENT_TYPE, adj=-95)])["dip_percent"], 90)

	def test_holiday(self):
		r = self._ctx([ev(event_type="Public Holiday")])
		self.assertTrue(r["holiday"])
		self.assertEqual(r["dip_percent"], 0)


class TestCandidatePostingDates(UnitTestCase):
	def test_zero_hours_returns_requested_days_sorted_and_unique(self):
		days = ["2026-12-03", date(2026, 12, 1), "2026-12-03"]
		self.assertEqual(bd.candidate_posting_dates(days, 0), [date(2026, 12, 1), date(2026, 12, 3)])

	def test_no_hours_value_behaves_like_zero(self):
		self.assertEqual(bd.candidate_posting_dates(["2026-12-01"], None), [date(2026, 12, 1)])

	def test_offset_adds_following_posting_day(self):
		days = ["2026-12-03", date(2026, 12, 1)]
		self.assertEqual(
			bd.candidate_posting_dates(days, 5),
			[date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3), date(2026, 12, 4)],
		)

	def test_empty_days(self):
		self.assertEqual(bd.candidate_posting_dates([], 5), [])


class TestTradedBusinessDatesQuery(UnitTestCase):
	def _capture(self, hours, dates):
		with (
			patch.object(bd, "get_business_day_hours", return_value=hours),
			patch.object(bd.frappe.db, "sql", return_value=[]) as sql,
		):
			bd.get_traded_business_dates("BR1", dates, "C")
		return sql.call_args.args[0]

	def test_zero_hours_uses_in_list_of_requested_days(self):
		raw = self._capture(0, ["2026-12-01", "2026-12-03"])
		sql = " ".join(raw.split()).upper()
		self.assertRegex(sql, r"POSTING_DATE`\s+IN\s*\(\s*'2026-12-01'\s*,\s*'2026-12-03'\s*\)")
		self.assertNotIn("SUBTIME", sql)
		self.assertNotIn("POSTING_DATE`>=", sql)

	def test_offset_hours_include_following_day_and_subtime(self):
		raw = self._capture(5, ["2026-12-01"])
		sql = " ".join(raw.split()).upper()
		self.assertIn("SUBTIME", sql)
		self.assertRegex(sql, r"POSTING_DATE`\s+IN\s*\(\s*'2026-12-01'\s*,\s*'2026-12-02'\s*\)")


class TestBusinessDate(UnitTestCase):
	def test_field(self):
		import frappe

		PInv = frappe.qb.DocType("POS Invoice")
		self.assertIs(bd.business_date_field(PInv, 0).name, "posting_date")
		sql = bd.business_date_field(PInv, 5).get_sql()
		self.assertIn("posting_time", sql)
		self.assertIn("5", sql)

	def test_range(self):
		days = ["2026-12-01", "2026-12-03"]
		self.assertEqual(bd.business_date_range(days, 0), (date(2026, 12, 1), date(2026, 12, 3)))
		self.assertEqual(bd.business_date_range(days, 5), (date(2026, 12, 1), date(2026, 12, 4)))

	def test_hours(self):
		for value, expected in ((None, 0), (6, 6), (-1, 0)):
			with patch.object(bd.frappe.db, "get_value", return_value=value):
				self.assertEqual(bd.get_business_day_hours("BR1"), expected)

	def test_hours_capped_at_23(self):
		with patch.object(bd.frappe.db, "get_value", return_value=30):
			self.assertEqual(bd.get_business_day_hours("BR1"), 23)

	def test_event_without_to_date_covers_only_from_date(self):
		d1, d2 = date(2026, 12, 1), date(2026, 12, 2)
		event = ev("E1", "Public Holiday", EXCL, f="2026-12-01", t="2026-12-01")
		event["to_date"] = None
		with (
			patch.object(bd, "_load_exceptions", return_value={}),
			patch.object(bd, "_load_events", return_value=[event]),
			patch.object(bd, "get_traded_business_dates", return_value={d1, d2}),
		):
			r = bd.get_day_states("BR1", [d1, d2])
		self.assertEqual(r["2026-12-01"]["state"], bd.DAY_EXCEPTIONAL)
		self.assertEqual(r["2026-12-02"]["state"], bd.DAY_NORMAL)
