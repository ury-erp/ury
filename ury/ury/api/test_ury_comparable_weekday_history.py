import re
from datetime import date
from unittest.mock import patch

import frappe
from frappe.tests import UnitTestCase
from frappe.utils import add_days, getdate

from ury.ury.api.ury_dashboard import (
	_fetch_item_day_rows,
	_fetch_traded_dates,
	_forecast_from_slots,
	_wrap_comparable_weekday_history,
	assign_forecast_slots,
	compute_weighted_forecast,
	get_comparable_weekday_history,
)

PLAN_DATE = "2026-12-14"
DEFAULT_WEEKS = [(1, 50.0), (2, 30.0), (3, 20.0)]
WEEK1 = "2026-12-07"
WEEK2 = "2026-11-30"
WEEK3 = "2026-11-23"
WEEK4 = "2026-11-16"
WEEK5 = "2026-11-09"
WEEK6 = "2026-11-02"
WEEK7 = "2026-10-26"
WEEK8 = "2026-10-19"
NORMAL = {"state": "normal", "holiday": False, "dip": False, "labels": []}


def _state(state, holiday=False, labels=None, dip=False):
	return {"state": state, "holiday": holiday, "dip": dip, "labels": labels or []}


def _normal_states(*days):
	return {day: dict(NORMAL) for day in days}


def _plan_ctx(**overrides):
	ctx = {"holiday": False, "closed": False, "modified_hours": False, "dip_percent": 0.0, "labels": []}
	ctx.update(overrides)
	return ctx


def _row(item_code, posting_date, net_qty):
	return {"item_code": item_code, "posting_date": posting_date, "net_qty": net_qty}


def _week_dates(plan_date, weeks):
	plan = getdate(plan_date)
	return [(weeks_ago, weight, add_days(plan, -7 * weeks_ago)) for weeks_ago, weight in weeks]


class TestComparableWeekdayHistory(UnitTestCase):
	def _allow_history_access(self):
		patches = [
			patch("ury.ury.api.ury_dashboard.frappe.has_permission", return_value=True),
			patch("ury.ury.api.ury_dashboard.frappe.db.get_value", return_value="Company A"),
			patch("ury.ury.api.ury_dashboard._has_dashboard_cross_branch_access", return_value=False),
			patch("ury.ury.api.ury_dashboard.getBranch", return_value="Branch A"),
		]
		for active_patch in patches:
			active_patch.start()
			self.addCleanup(active_patch.stop)

	def test_target_dates_come_from_configured_weeks(self):
		with patch(
			"ury.ury.api.ury_dashboard._validate_comparable_history_access"
		) as validate, patch(
			"ury.ury.api.ury_dashboard.get_sales_forecast_weeks", return_value=DEFAULT_WEEKS
		), patch(
			"ury.ury.api.ury_dashboard._fetch_item_day_rows", return_value=[]
		) as fetch_rows, patch(
			"ury.ury.api.ury_dashboard.get_day_states", return_value={}
		) as day_states, patch(
			"ury.ury.api.ury_dashboard.get_plan_date_context", return_value=_plan_ctx()
		), patch(
			"ury.ury.api.ury_dashboard._wrap_comparable_weekday_history", return_value={"items": []}
		) as wrap:
			result = get_comparable_weekday_history(PLAN_DATE, "Branch A", "Company A", ["ITEM-1"])

		self.assertEqual(result, {"items": []})
		validate.assert_called_once_with("Branch A", "Company A")

		expected_dates = [date(2026, 12, 7), date(2026, 11, 30), date(2026, 11, 23)]
		rows_args = fetch_rows.call_args.args
		self.assertEqual(rows_args[0], "Branch A")
		self.assertEqual(rows_args[1], "Company A")
		# Slot dates first, then the substitute pool of 4 older same weekdays.
		pool_dates = [date(2026, 11, 16), date(2026, 11, 9), date(2026, 11, 2), date(2026, 10, 26)]
		self.assertEqual(rows_args[2], expected_dates + pool_dates)
		self.assertEqual(rows_args[3], ["ITEM-1"])

		self.assertEqual(day_states.call_args.args, ("Branch A", expected_dates + pool_dates, "Company A"))

		wrap_plan_date, wrap_branch, wrap_company, forecast = wrap.call_args.args
		self.assertEqual(str(wrap_plan_date), PLAN_DATE)
		self.assertEqual(wrap_branch, "Branch A")
		self.assertEqual(wrap_company, "Company A")
		self.assertEqual(forecast["items"], [])

	def test_missing_scope_fails_closed(self):
		with patch("ury.ury.api.ury_dashboard._fetch_item_day_rows") as fetch_rows:
			with self.assertRaises(frappe.ValidationError):
				get_comparable_weekday_history(PLAN_DATE, "", "Company A")

		fetch_rows.assert_not_called()

	def test_permission_denial_fails_before_fetch(self):
		with patch(
			"ury.ury.api.ury_dashboard.frappe.has_permission", return_value=False
		) as has_permission, patch(
			"ury.ury.api.ury_dashboard._fetch_item_day_rows"
		) as fetch_rows:
			with self.assertRaises(frappe.PermissionError):
				get_comparable_weekday_history(PLAN_DATE, "Branch A", "Company A")

		has_permission.assert_called_once_with("POS Invoice", "read")
		fetch_rows.assert_not_called()

	def test_missing_company_fails_before_fetch(self):
		with patch(
			"ury.ury.api.ury_dashboard.frappe.has_permission", return_value=True
		), patch(
			"ury.ury.api.ury_dashboard.frappe.db.get_value", return_value=None
		) as get_value, patch(
			"ury.ury.api.ury_dashboard._fetch_item_day_rows"
		) as fetch_rows:
			with self.assertRaises(frappe.PermissionError):
				get_comparable_weekday_history(PLAN_DATE, "Branch A", "Company A")

		get_value.assert_called_once_with("Branch", "Branch A", "company")
		fetch_rows.assert_not_called()

	def test_unassigned_branch_fails_before_fetch(self):
		with patch(
			"ury.ury.api.ury_dashboard.frappe.has_permission", return_value=True
		), patch(
			"ury.ury.api.ury_dashboard.frappe.db.get_value", return_value="Company A"
		), patch(
			"ury.ury.api.ury_dashboard._has_dashboard_cross_branch_access", return_value=False
		), patch(
			"ury.ury.api.ury_dashboard.getBranch", return_value="Branch B"
		) as get_branch, patch(
			"ury.ury.api.ury_dashboard._fetch_item_day_rows"
		) as fetch_rows:
			with self.assertRaises(frappe.PermissionError):
				get_comparable_weekday_history(PLAN_DATE, "Branch A", "Company A")

		get_branch.assert_called_once()
		fetch_rows.assert_not_called()

	def test_company_mismatch_fails_before_fetch(self):
		with patch(
			"ury.ury.api.ury_dashboard.frappe.has_permission", return_value=True
		), patch(
			"ury.ury.api.ury_dashboard.frappe.db.get_value", return_value="Company B"
		), patch(
			"ury.ury.api.ury_dashboard._fetch_item_day_rows"
		) as fetch_rows:
			with self.assertRaises(frappe.PermissionError):
				get_comparable_weekday_history(PLAN_DATE, "Branch A", "Company A")

		fetch_rows.assert_not_called()

	def test_item_filter_json_string_is_parsed_and_passed_through(self):
		self._allow_history_access()

		with patch(
			"ury.ury.api.ury_dashboard.get_sales_forecast_weeks", return_value=DEFAULT_WEEKS
		), patch(
			"ury.ury.api.ury_dashboard._fetch_item_day_rows", return_value=[]
		) as fetch_rows, patch(
			"ury.ury.api.ury_dashboard.get_day_states", return_value={}
		), patch(
			"ury.ury.api.ury_dashboard.get_plan_date_context", return_value=_plan_ctx()
		), patch("ury.ury.api.ury_sales_plan.get_off_menu_items", return_value=set()), patch(
			"ury.ury.api.ury_dashboard.frappe.db.get_all", return_value=[]
		), patch("ury.ury.api.ury_sales_plan_rate.resolve_item_rates", return_value={}):
			get_comparable_weekday_history(PLAN_DATE, "Branch A", "Company A", '["ITEM-1", "ITEM-2"]')

		self.assertEqual(fetch_rows.call_args.args[3], ["ITEM-1", "ITEM-2"])

	def test_response_wraps_forecast_into_expected_shape(self):
		self._allow_history_access()

		rows = [
			_row("ITEM-1", WEEK1, 10),
			_row("ITEM-1", WEEK2, 20),
			_row("ITEM-1", WEEK3, 30),
			_row("ITEM-2", WEEK1, 3),
		]
		states = _normal_states(WEEK1, WEEK2, WEEK3, WEEK4, WEEK5, WEEK6, WEEK7)

		def fake_get_all(doctype, **kwargs):
			if doctype == "Item":
				return [
					{"item_code": "ITEM-1", "item_name": "Item One", "stock_uom": "Nos"},
					{"item_code": "ITEM-2", "item_name": "Item Two", "stock_uom": "Nos"},
				]
			return [
				{
					"item": "ITEM-1",
					"department": "Kitchen",
					"production_unit": "Main",
					"production_policy": "Make to Order",
					"bom": "BOM-1",
				}
			]

		with patch(
			"ury.ury.api.ury_dashboard.get_sales_forecast_weeks", return_value=DEFAULT_WEEKS
		), patch(
			"ury.ury.api.ury_dashboard._fetch_item_day_rows", return_value=rows
		), patch(
			"ury.ury.api.ury_dashboard.get_day_states", return_value=states
		), patch(
			"ury.ury.api.ury_dashboard.get_plan_date_context", return_value=_plan_ctx()
		), patch(
			"ury.ury.api.ury_dashboard.frappe.db.get_all", side_effect=fake_get_all
		), patch(
			"ury.ury.api.ury_sales_plan_rate.resolve_item_rates", return_value={"ITEM-1": 12.5}
		), patch("ury.ury.api.ury_sales_plan.get_off_menu_items", return_value=set()):
			result = get_comparable_weekday_history(PLAN_DATE, "Branch A", "Company A")

		self.assertEqual(result["plan_date"], PLAN_DATE)
		self.assertEqual(result["branch"], "Branch A")
		self.assertEqual(result["company"], "Company A")
		self.assertEqual(result["sample_dates"], [WEEK3, WEEK2, WEEK1])
		self.assertEqual(len(result["forecast_weeks"]), 3)
		self.assertEqual(len(result["items"]), 2)

		item_one = next(i for i in result["items"] if i["item_code"] == "ITEM-1")
		self.assertEqual(item_one["item_name"], "Item One")
		self.assertEqual(item_one["department"], "Kitchen")
		self.assertEqual(item_one["bom"], "BOM-1")
		self.assertEqual(item_one["rate"], 12.5)
		self.assertEqual(item_one["forecast_qty"], 17.0)
		self.assertEqual(item_one["average_qty"], item_one["forecast_qty"])
		self.assertEqual(item_one["sample_days"], 3)
		self.assertEqual(item_one["total_qty"], 60)
		self.assertEqual(len(item_one["history"]), 3)

		item_two = next(i for i in result["items"] if i["item_code"] == "ITEM-2")
		self.assertEqual(item_two["rate"], 0)
		self.assertIsNone(item_two["department"])
		self.assertEqual(item_two["forecast_qty"], 1.5)


class TestComputeWeightedForecast(UnitTestCase):
	def _traded(self, *dates):
		return {date.fromisoformat(d) for d in dates}

	def test_default_weights_weighted_average(self):
		rows = [_row("ITEM-1", WEEK1, 10), _row("ITEM-1", WEEK2, 20), _row("ITEM-1", WEEK3, 30)]

		result = compute_weighted_forecast(
			rows, _week_dates(PLAN_DATE, DEFAULT_WEEKS), self._traded(WEEK1, WEEK2, WEEK3)
		)

		self.assertEqual(len(result["items"]), 1)
		item = result["items"][0]
		self.assertEqual(item["item_code"], "ITEM-1")
		self.assertEqual(item["forecast_qty"], 17.0)
		self.assertEqual(item["sample_days"], 3)
		self.assertEqual(item["total_qty"], 60)
		self.assertEqual(
			item["history"][0],
			{
				"date": WEEK1,
				"slot_date": WEEK1,
				"weeks_ago": 1,
				"weight": 50.0,
				"qty": 10,
				"used": True,
				"substituted": False,
				"state": "normal",
				"holiday": False,
				"dip": False,
				"labels": [],
			},
		)
		self.assertEqual([h["qty"] for h in item["history"]], [10, 20, 30])
		self.assertEqual(result["sample_dates"], [WEEK3, WEEK2, WEEK1])
		self.assertEqual([w["effective_weight"] for w in result["weeks"]], [50.0, 30.0, 20.0])

	def test_custom_four_week_weights(self):
		weeks = [(1, 25), (2, 25), (3, 25), (4, 25)]
		rows = [
			_row("ITEM-1", WEEK1, 10),
			_row("ITEM-1", WEEK2, 20),
			_row("ITEM-1", WEEK3, 30),
			_row("ITEM-1", WEEK4, 40),
		]

		result = compute_weighted_forecast(
			rows, _week_dates(PLAN_DATE, weeks), self._traded(WEEK1, WEEK2, WEEK3, WEEK4)
		)

		item = result["items"][0]
		self.assertEqual(item["forecast_qty"], 25.0)
		self.assertEqual(item["sample_days"], 4)
		self.assertEqual(len(item["history"]), 4)

	def test_single_week_uses_full_weight(self):
		rows = [_row("ITEM-1", WEEK1, 7)]

		result = compute_weighted_forecast(rows, _week_dates(PLAN_DATE, [(1, 100)]), self._traded(WEEK1))

		item = result["items"][0]
		self.assertEqual(item["forecast_qty"], 7.0)
		self.assertEqual(item["sample_days"], 1)
		self.assertEqual(result["weeks"][0]["effective_weight"], 100)

	def test_untraded_week_renormalises_weights(self):
		rows = [_row("ITEM-1", WEEK1, 10), _row("ITEM-1", WEEK3, 30)]

		result = compute_weighted_forecast(
			rows, _week_dates(PLAN_DATE, DEFAULT_WEEKS), self._traded(WEEK1, WEEK3)
		)

		item = result["items"][0]
		# 50/70 of week 1 and 20/70 of week 3 (week 2 untraded).
		self.assertAlmostEqual(item["forecast_qty"], 15.714, places=3)
		self.assertEqual(item["sample_days"], 2)
		self.assertEqual(item["total_qty"], 40)

		week2 = result["weeks"][1]
		self.assertEqual(week2["date"], WEEK2)
		self.assertFalse(week2["used"])
		self.assertEqual(week2["effective_weight"], 0)

		self.assertAlmostEqual(result["weeks"][0]["effective_weight"], 71.43, places=2)
		self.assertAlmostEqual(result["weeks"][2]["effective_weight"], 28.57, places=2)
		self.assertEqual(result["sample_dates"], [WEEK3, WEEK1])

		week2_history = item["history"][1]
		self.assertFalse(week2_history["used"])
		self.assertEqual(week2_history["qty"], 0)

	def test_all_weeks_untraded_returns_no_items(self):
		rows = [_row("ITEM-1", WEEK1, 10)]

		result = compute_weighted_forecast(rows, _week_dates(PLAN_DATE, DEFAULT_WEEKS), set())

		self.assertEqual(result["items"], [])
		self.assertEqual(result["sample_dates"], [])
		self.assertTrue(all(not w["used"] for w in result["weeks"]))

	def test_zero_sale_days_on_traded_dates_count_as_zero(self):
		rows = [
			_row("ITEM-1", WEEK1, 10),
			_row("ITEM-2", WEEK2, 5),
			_row("ITEM-2", WEEK3, 5),
		]

		result = compute_weighted_forecast(
			rows, _week_dates(PLAN_DATE, DEFAULT_WEEKS), self._traded(WEEK1, WEEK2, WEEK3)
		)

		item_one = next(i for i in result["items"] if i["item_code"] == "ITEM-1")
		self.assertEqual(item_one["forecast_qty"], 5.0)
		self.assertEqual(item_one["sample_days"], 1)
		self.assertEqual(len(item_one["history"]), 3)
		self.assertEqual([h["qty"] for h in item_one["history"]], [10, 0, 0])

	def test_items_keep_first_appearance_order(self):
		rows = [
			_row("ITEM-2", WEEK2, 5),
			_row("ITEM-1", WEEK1, 10),
			_row("ITEM-2", WEEK1, 1),
		]

		result = compute_weighted_forecast(
			rows, _week_dates(PLAN_DATE, DEFAULT_WEEKS), self._traded(WEEK1, WEEK2, WEEK3)
		)

		self.assertEqual([i["item_code"] for i in result["items"]], ["ITEM-2", "ITEM-1"])

	def test_negative_net_quantity_reduces_forecast(self):
		rows = [
			_row("ITEM-1", WEEK1, 10),
			_row("ITEM-1", WEEK2, 20),
			_row("ITEM-1", WEEK3, -5),
		]

		result = compute_weighted_forecast(
			rows, _week_dates(PLAN_DATE, DEFAULT_WEEKS), self._traded(WEEK1, WEEK2, WEEK3)
		)

		item = result["items"][0]
		# 0.5 * 10 + 0.3 * 20 + 0.2 * -5
		self.assertEqual(item["forecast_qty"], 10.0)
		self.assertEqual(item["total_qty"], 25)
		self.assertEqual(item["history"][2]["qty"], -5)


class TestAssignForecastSlots(UnitTestCase):
	def _weeks(self):
		return _week_dates(PLAN_DATE, DEFAULT_WEEKS)

	def _pool(self, n=4):
		return [add_days(getdate(PLAN_DATE), -7 * (3 + i)) for i in range(1, n + 1)]

	def test_worked_example_forecast_is_47_1(self):
		states = _normal_states(WEEK2, WEEK4, WEEK5)
		states[WEEK1] = _state("closed", holiday=True, labels=["Public Holiday"])
		states[WEEK3] = _state("modified_hours")
		slots = assign_forecast_slots(self._weeks(), self._pool(), states)

		self.assertEqual([s["date"] for s in slots], [getdate(WEEK4), getdate(WEEK2), getdate(WEEK5)])
		self.assertEqual([s["substituted"] for s in slots], [True, False, True])
		self.assertEqual([s["weight"] for s in slots], [50.0, 30.0, 20.0])
		self.assertTrue(slots[0]["slot_holiday"])
		self.assertEqual(slots[0]["slot_state"], "closed")
		self.assertEqual(slots[0]["slot_date"], getdate(WEEK1))

		rows = [
			_row("ITEM-1", WEEK1, 999),
			_row("ITEM-1", WEEK2, 47),
			_row("ITEM-1", WEEK3, 999),
			_row("ITEM-1", WEEK4, 48),
			_row("ITEM-1", WEEK5, 45),
		]
		result = _forecast_from_slots(rows, slots)
		item = result["items"][0]
		# 0.5 * 48 + 0.3 * 47 + 0.2 * 45
		self.assertAlmostEqual(item["forecast_qty"], 47.1, places=6)
		self.assertEqual([h["qty"] for h in item["history"]], [48, 47, 45])
		self.assertEqual(item["history"][0]["date"], WEEK4)
		self.assertEqual(item["history"][0]["slot_date"], WEEK1)
		self.assertTrue(item["history"][0]["substituted"])
		self.assertEqual(result["weeks"][0]["effective_weight"], 50.0)
		self.assertEqual(result["sample_dates"], [WEEK5, WEEK4, WEEK2])

	def test_consecutive_skips_take_pool_in_order(self):
		states = _normal_states(WEEK3, WEEK4, WEEK5)
		states[WEEK1] = _state("closed")
		states[WEEK2] = _state("closed")
		slots = assign_forecast_slots(self._weeks(), self._pool(), states)

		self.assertEqual([s["date"] for s in slots], [getdate(WEEK4), getdate(WEEK5), getdate(WEEK3)])

	def test_abnormal_pool_date_is_skipped(self):
		states = _normal_states(WEEK2, WEEK3, WEEK5)
		states[WEEK1] = _state("closed")
		states[WEEK4] = _state("exceptional_demand")
		slots = assign_forecast_slots(self._weeks(), self._pool(), states)

		self.assertEqual(slots[0]["date"], getdate(WEEK5))

	def test_pool_exhausted_renormalises(self):
		states = _normal_states(WEEK3)
		states[WEEK1] = _state("closed")
		states[WEEK2] = _state("closed")
		slots = assign_forecast_slots(self._weeks(), self._pool(), states)

		self.assertEqual([s["used"] for s in slots], [False, False, True])
		rows = [_row("ITEM-1", WEEK3, 30)]
		result = _forecast_from_slots(rows, slots)
		self.assertEqual(result["items"][0]["forecast_qty"], 30.0)
		self.assertEqual(result["weeks"][2]["effective_weight"], 100.0)
		self.assertEqual(result["weeks"][0]["effective_weight"], 0)
		# Unused slot keeps its own date for display.
		self.assertEqual(result["weeks"][0]["date"], WEEK1)

	def test_max_extra_limits_pool(self):
		states = _normal_states(WEEK2, WEEK3, WEEK5)
		states[WEEK1] = _state("closed")
		slots = assign_forecast_slots(self._weeks(), self._pool(), states, max_extra=1)

		self.assertFalse(slots[0]["used"])

	def test_all_normal_no_substitution(self):
		states = _normal_states(WEEK1, WEEK2, WEEK3, WEEK4)
		slots = assign_forecast_slots(self._weeks(), self._pool(), states)

		self.assertTrue(all(s["used"] and not s["substituted"] for s in slots))
		self.assertEqual([s["date"] for s in slots], [getdate(WEEK1), getdate(WEEK2), getdate(WEEK3)])


class TestPlanDateReduction(UnitTestCase):
	def _run(self, ctx):
		rows = [_row("ITEM-1", WEEK1, 50), _row("ITEM-1", WEEK2, 50), _row("ITEM-1", WEEK3, 50)]
		states = _normal_states(WEEK1, WEEK2, WEEK3, WEEK4, WEEK5, WEEK6, WEEK7)
		with patch("ury.ury.api.ury_dashboard._validate_comparable_history_access"), patch(
			"ury.ury.api.ury_dashboard.get_sales_forecast_weeks", return_value=DEFAULT_WEEKS
		), patch("ury.ury.api.ury_dashboard._fetch_item_day_rows", return_value=rows), patch(
			"ury.ury.api.ury_dashboard.get_day_states", return_value=states
		), patch("ury.ury.api.ury_dashboard.get_plan_date_context", return_value=ctx), patch(
			"ury.ury.api.ury_sales_plan.get_off_menu_items", return_value=set()
		), patch("ury.ury.api.ury_dashboard.frappe.db.get_all", return_value=[]), patch(
			"ury.ury.api.ury_sales_plan_rate.resolve_item_rates", return_value={}
		):
			return get_comparable_weekday_history(PLAN_DATE, "Branch A", "Company A")

	def test_dip_plan_date_lowers_forecast(self):
		result = self._run(_plan_ctx(dip_percent=20.0, labels=["Expected Low Sales (Dip)"]))

		item = result["items"][0]
		self.assertAlmostEqual(item["base_forecast_qty"], 50.0)
		self.assertAlmostEqual(item["forecast_qty"], 40.0)
		self.assertEqual(item["average_qty"], item["forecast_qty"])
		exc = result["plan_date_exception"]
		self.assertEqual(exc["dip_percent"], 20.0)
		self.assertFalse(exc["closed"])
		self.assertEqual(exc["labels"], ["Expected Low Sales (Dip)"])

	def test_closed_plan_date_with_dip_is_not_reduced(self):
		result = self._run(_plan_ctx(closed=True, dip_percent=20.0))

		item = result["items"][0]
		self.assertAlmostEqual(item["forecast_qty"], 50.0)
		self.assertNotIn("base_forecast_qty", item)
		self.assertTrue(result["plan_date_exception"]["closed"])
		self.assertEqual(result["plan_date_exception"]["dip_percent"], 0)

	def test_holiday_plan_date_is_not_scaled(self):
		result = self._run(_plan_ctx(holiday=True))

		self.assertAlmostEqual(result["items"][0]["forecast_qty"], 50.0)
		self.assertTrue(result["plan_date_exception"]["holiday"])
		for key in ("closed", "modified_hours", "dip_percent", "labels"):
			self.assertIn(key, result["plan_date_exception"])


class TestComparableHistoryQueryBuilders(UnitTestCase):
	"""Run the real qb builders; only frappe.db.sql is patched.

	Values are rendered by frappe's NamedParameterWrapper as %(paramN)s placeholders,
	so literal values are checked through the params dict passed as the second
	positional argument of frappe.db.sql.
	"""

	def _capture(self, fetch, *args):
		with patch("ury.ury.api.ury_dashboard.frappe.db.sql", return_value=[]) as sql:
			fetch(*args)
		raw = sql.call_args.args[0]
		params = sql.call_args.args[1] if len(sql.call_args.args) > 1 else {}
		return raw, params

	def _param_for(self, raw, params, column):
		match = re.search(rf"{column}[`\"]?\s*=\s*%\((param\d+)\)s", raw, re.IGNORECASE)
		self.assertIsNotNone(match, f"no equality placeholder for {column}")
		return params[match.group(1)]

	def test_item_day_rows_sql_nets_returns_and_filters_scope(self):
		dates = [date(2026, 12, 7), date(2026, 11, 30)]
		with patch("ury.ury.api.ury_dashboard.get_business_day_hours", return_value=0):
			raw, params = self._capture(
				_fetch_item_day_rows, "Branch A", "Company A", dates, ["ITEM-1"]
			)

		sql = " ".join(raw.split()).upper()
		self.assertIn("ABS(", sql)
		self.assertIn("IS_RETURN", sql)
		self.assertIn("DOCSTATUS", sql)
		self.assertIn("GROUP BY", sql)
		# Returns are negated by absolute quantity.
		self.assertRegex(sql, r"THEN\s*-ABS\(")
		self.assertRegex(sql, r"-ABS\(")

		# Integers and dates are inlined; only strings are parameterised.
		self.assertIn("`IS_RETURN`=1", sql)
		self.assertIn("`DOCSTATUS`=1", sql)
		for day in dates:
			self.assertIn(f"'{day.isoformat()}'", sql)
		# Hours 0: the posting_date prefilter is an IN list of exactly the requested days.
		self.assertRegex(sql, r"POSTING_DATE`\s+IN\s*\(\s*'2026-11-30'\s*,\s*'2026-12-07'\s*\)")
		self.assertNotIn("POSTING_DATE`>=", sql)
		self.assertNotIn("SUBTIME", sql)

		self.assertEqual(self._param_for(raw, params, "branch"), "Branch A")
		self.assertEqual(self._param_for(raw, params, "company"), "Company A")

		values = list(params.values())
		self.assertIn("Consolidated", values)
		self.assertIn("Paid", values)
		self.assertIn("ITEM-1", values)

	def test_item_day_rows_groups_by_business_date_when_hours_set(self):
		dates = [date(2026, 12, 7)]
		with patch("ury.ury.api.ury_dashboard.get_business_day_hours", return_value=5):
			raw, _params = self._capture(_fetch_item_day_rows, "Branch A", "Company A", dates)

		sql = " ".join(raw.split()).upper()
		self.assertIn("SUBTIME", sql)
		self.assertIn("POSTING_DATE", sql)
		# Prefilter is an IN list of the requested day and the following posting day.
		self.assertRegex(sql, r"POSTING_DATE`\s+IN\s*\(\s*'2026-12-07'\s*,\s*'2026-12-08'\s*\)")

	def test_item_day_rows_uses_plain_posting_date_without_hours(self):
		dates = [date(2026, 12, 7)]
		with patch("ury.ury.api.ury_dashboard.get_business_day_hours", return_value=0):
			raw, _params = self._capture(_fetch_item_day_rows, "Branch A", "Company A", dates)

		sql = " ".join(raw.split()).upper()
		self.assertNotIn("SUBTIME", sql)
		self.assertNotIn("'2026-12-08'", sql)

	def test_item_day_rows_returns_early_without_dates(self):
		with patch("ury.ury.api.ury_dashboard.frappe.db.sql") as sql:
			result = _fetch_item_day_rows("Branch A", "Company A", [], ["ITEM-1"])

		self.assertEqual(result, [])
		sql.assert_not_called()

	def test_traded_dates_sql_is_distinct_and_scoped(self):
		dates = [date(2026, 12, 7), date(2026, 11, 30)]
		raw, params = self._capture(_fetch_traded_dates, "Branch A", "Company A", dates)

		sql = " ".join(raw.split()).upper()
		self.assertIn("DISTINCT", sql)
		self.assertIn("DOCSTATUS", sql)
		self.assertIn("STATUS", sql)
		self.assertNotIn("ABS(", sql)
		self.assertNotIn("GROUP BY", sql)

		# Integers and dates are inlined; only strings are parameterised.
		self.assertIn("`DOCSTATUS`=1", sql)
		for day in dates:
			self.assertIn(f"'{day.isoformat()}'", sql)

		self.assertEqual(self._param_for(raw, params, "branch"), "Branch A")
		self.assertEqual(self._param_for(raw, params, "company"), "Company A")

		values = list(params.values())
		self.assertIn("Consolidated", values)
		self.assertIn("Paid", values)

	def test_traded_dates_returns_early_without_dates(self):
		with patch("ury.ury.api.ury_dashboard.frappe.db.sql") as sql:
			result = _fetch_traded_dates("Branch A", "Company A", [])

		self.assertEqual(result, set())
		sql.assert_not_called()


class TestHistoryOnlyListsActiveMenuItems(UnitTestCase):
	def _forecast(self):
		rows = [_row("ON-MENU", WEEK1, 4), _row("OFF-MENU", WEEK1, 9)]
		return compute_weighted_forecast(rows, _week_dates(PLAN_DATE, DEFAULT_WEEKS), {date(2026, 12, 7)})

	def _wrap(self, off_menu):
		with patch(
			"ury.ury.api.ury_sales_plan.get_off_menu_items", return_value=off_menu
		) as get_off_menu, patch(
			"ury.ury.api.ury_dashboard.frappe.db.get_all", return_value=[]
		), patch(
			"ury.ury.api.ury_sales_plan_rate.resolve_item_rates", return_value={}
		):
			result = _wrap_comparable_weekday_history("2026-09-12", "Branch A", "Company A", self._forecast())
		return result, get_off_menu

	def test_items_off_the_active_menu_are_dropped(self):
		result, get_off_menu = self._wrap({"OFF-MENU"})

		self.assertEqual([i["item_code"] for i in result["items"]], ["ON-MENU"])
		args = get_off_menu.call_args.args
		self.assertEqual(args[0], "Branch A")
		self.assertEqual(set(args[1]), {"ON-MENU", "OFF-MENU"})

	def test_nothing_dropped_when_every_item_is_on_the_menu(self):
		result, _get_off_menu = self._wrap(set())

		self.assertEqual({i["item_code"] for i in result["items"]}, {"ON-MENU", "OFF-MENU"})


class TestHistoricalDipFlag(UnitTestCase):
	def test_dip_day_is_flagged_on_slot_week_and_history(self):
		weeks = _week_dates(PLAN_DATE, DEFAULT_WEEKS)
		states = _normal_states(WEEK2, WEEK3)
		states[WEEK1] = _state("normal", dip=True, labels=["Expected Low Sales (Dip)"])
		slots = assign_forecast_slots(weeks, [], states)

		self.assertTrue(slots[0]["slot_dip"])
		self.assertFalse(slots[1]["slot_dip"])

		rows = [_row("ITEM-1", WEEK1, 10), _row("ITEM-1", WEEK2, 20), _row("ITEM-1", WEEK3, 30)]
		result = _forecast_from_slots(rows, slots)

		self.assertTrue(result["weeks"][0]["dip"])
		self.assertFalse(result["weeks"][1]["dip"])
		self.assertTrue(result["items"][0]["history"][0]["dip"])
		self.assertFalse(result["items"][0]["history"][1]["dip"])
		self.assertNotIn("slot_dip", result["weeks"][0])
		self.assertNotIn("slot_dip", result["items"][0]["history"][0])

	def test_unknown_date_is_not_dip(self):
		slots = assign_forecast_slots(_week_dates(PLAN_DATE, DEFAULT_WEEKS), [], {})
		self.assertFalse(any(s["slot_dip"] for s in slots))
