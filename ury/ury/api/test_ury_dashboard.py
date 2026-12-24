import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import get_datetime
from unittest.mock import patch, MagicMock
from ury.ury.api.ury_dashboard import (
    get_dashboard_stats,
    get_department_activity,
    get_needs_attention,
    get_shift_metrics,
    get_baseline,
    get_floor_load,
    resolve_scope_currency,
)


@patch("ury.ury.api.ury_dashboard.get_branch_scope", new=lambda branch=None: [branch] if branch else None)
class TestGetDashboardStats(FrappeTestCase):

    def setUp(self):
        super().setUp()
        patcher = patch("ury.ury.api.ury_dashboard._sales_masked_for_user", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    @patch("ury.ury.api.ury_dashboard.frappe.get_all", return_value=["URY Barsha", "URY JVC"])
    @patch("ury.ury.api.ury_dashboard.frappe.db.count", return_value=0)
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql")
    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    def test_company_scopes_tables_through_branches(self, mock_cache, mock_sql, mock_count, mock_branches):
        mock_cache.return_value.get_value.return_value = None
        mock_sql.return_value = [frappe._dict(currency="AED", total_invoices=4, grand_total=1509.9)]
        result = get_dashboard_stats(company="URY UAE")
        self.assertEqual(result["orders_today"], 4)
        mock_branches.assert_called_once_with("Branch", filters={"company": "URY UAE"}, pluck="name")
        mock_count.assert_any_call("URY Table", {"branch": ["in", ["URY Barsha", "URY JVC"]]})
        for args, _kwargs in mock_count.call_args_list:
            self.assertNotIn("company", args[1])

    @patch("ury.ury.api.ury_dashboard.frappe.get_all", return_value=[])
    @patch("ury.ury.api.ury_dashboard.resolve_scope_currency", return_value="AED")
    @patch("ury.ury.api.ury_dashboard.frappe.db.count", return_value=0)
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql", return_value=[])
    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    def test_company_branch_mismatch_does_not_count_another_companys_tables(self, mock_cache, mock_sql, mock_count, mock_currency, mock_branches):
        mock_cache.return_value.get_value.return_value = None
        get_dashboard_stats(branch="URY Salalah", company="URY UAE")
        mock_branches.assert_called_once_with("Branch", filters={"company": "URY UAE", "name": ["in", ["URY Salalah"]]}, pluck="name")
        mock_count.assert_any_call("URY Table", {"branch": ["in", []]})

    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    def test_cache_hit_returns_immediately(self, mock_cache_obj):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        cached_data = {"todays_sales": 5000, "orders_today": 10}
        mock_cache_instance.get_value.return_value = cached_data

        result = get_dashboard_stats(branch="URY Branch")

        self.assertEqual(result, cached_data)
        mock_cache_instance.get_value.assert_called_once_with("ury_dashboard_stats:['URY Branch']:None")

    @patch("ury.ury.api.ury_dashboard.resolve_scope_currency", return_value="INR")
    @patch("ury.ury.api.ury_dashboard.frappe.db.count")
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql")
    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    def test_cache_miss_with_branch(self, mock_cache_obj, mock_sql, mock_count, mock_currency):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        mock_cache_instance.get_value.return_value = None

        mock_sql.return_value = [frappe._dict({"total_invoices": 10, "grand_total": 1000.0})]
        mock_count.side_effect = [5, 10]

        result = get_dashboard_stats(branch="URY Branch")

        self.assertEqual(result["todays_sales"], 1000.0)
        self.assertEqual(result["orders_today"], 10)
        self.assertEqual(result["avg_order_value"], 100.0)
        self.assertEqual(result["active_tables"], 5)
        self.assertEqual(result["total_tables"], 10)
        mock_cache_instance.set_value.assert_called_once()

    @patch("ury.ury.api.ury_dashboard.resolve_scope_currency", return_value="INR")
    @patch("ury.ury.api.ury_dashboard.frappe.db.count")
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql")
    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    def test_cache_miss_zero_invoices_no_division_error(self, mock_cache_obj, mock_sql, mock_count, mock_currency):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        mock_cache_instance.get_value.return_value = None

        mock_sql.return_value = [frappe._dict({"total_invoices": 0, "grand_total": None})]
        mock_count.side_effect = [2, 5]

        result = get_dashboard_stats(branch="URY Branch")

        self.assertEqual(result["todays_sales"], 0)
        self.assertEqual(result["orders_today"], 0)
        self.assertEqual(result["avg_order_value"], 0)

    @patch("ury.ury.api.ury_dashboard.resolve_scope_currency", return_value="INR")
    @patch("ury.ury.api.ury_dashboard.frappe.db.count")
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql")
    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    def test_cache_miss_no_branch(self, mock_cache_obj, mock_sql, mock_count, _mock_resolve):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        mock_cache_instance.get_value.return_value = None

        mock_sql.return_value = [frappe._dict({"total_invoices": 5, "grand_total": 500.0})]
        mock_count.side_effect = [3, 8]

        result = get_dashboard_stats(branch=None)

        self.assertEqual(result["todays_sales"], 500.0)
        self.assertEqual(result["orders_today"], 5)
        self.assertIn("active_tables", result)
        mock_sql.assert_called_once()


    @patch("ury.ury.api.ury_dashboard.frappe.db.count")
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql")
    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    def test_single_currency_reports_that_currency(self, mock_cache_obj, mock_sql, mock_count):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        mock_cache_instance.get_value.return_value = None
        mock_sql.return_value = [frappe._dict({"currency": "OMR", "total_invoices": 4, "grand_total": 50.5})]
        mock_count.side_effect = [0, 4]

        result = get_dashboard_stats(branch="Muscat")

        self.assertEqual(result["currency"], "OMR")
        self.assertEqual(result["todays_sales"], 50.5)
        self.assertEqual(result["currency_breakdown"], [])

    @patch("ury.ury.api.ury_dashboard.frappe.db.count")
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql")
    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    def test_mixed_currencies_are_not_summed(self, mock_cache_obj, mock_sql, mock_count):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        mock_cache_instance.get_value.return_value = None
        mock_sql.return_value = [
            frappe._dict({"currency": "AED", "total_invoices": 3, "grand_total": 300.0}),
            frappe._dict({"currency": "OMR", "total_invoices": 2, "grand_total": 40.0}),
        ]
        mock_count.side_effect = [1, 8]

        result = get_dashboard_stats()

        self.assertIsNone(result["currency"])
        self.assertIsNone(result["todays_sales"])
        self.assertIsNone(result["avg_order_value"])
        self.assertEqual(result["orders_today"], 5)
        self.assertEqual(
            result["currency_breakdown"],
            [
                {"currency": "AED", "sales": 300.0, "orders": 3, "avg_order_value": 100.0},
                {"currency": "OMR", "sales": 40.0, "orders": 2, "avg_order_value": 20.0},
            ],
        )

    @patch("ury.ury.api.ury_dashboard.frappe.get_all", return_value=[])
    @patch("ury.ury.api.ury_dashboard.resolve_scope_currency", return_value="AED")
    @patch("ury.ury.api.ury_dashboard.frappe.db.count")
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql")
    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    def test_no_invoices_still_reports_scope_currency(self, mock_cache_obj, mock_sql, mock_count, mock_resolve, _mock_branches):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        mock_cache_instance.get_value.return_value = None
        mock_sql.return_value = []
        mock_count.side_effect = [0, 3]

        result = get_dashboard_stats(company="URY UAE")

        self.assertEqual(result["currency"], "AED")
        self.assertEqual(result["todays_sales"], 0)
        mock_resolve.assert_called_once_with(None, "URY UAE")


class TestResolveScopeCurrency(FrappeTestCase):

    @patch("ury.ury.api.ury_dashboard.frappe.get_cached_value", return_value="OMR")
    @patch("ury.ury.api.ury_dashboard.frappe.db.get_value", return_value="URY Oman")
    def test_branch_resolves_through_branch_company(self, mock_get_value, mock_cached):
        self.assertEqual(resolve_scope_currency(branch="Muscat"), "OMR")
        mock_get_value.assert_called_once_with("Branch", "Muscat", "company")
        mock_cached.assert_called_once_with("Company", "URY Oman", "default_currency")

    @patch("ury.ury.api.ury_dashboard.frappe.get_all", return_value=["AED", "OMR", "AED"])
    def test_all_companies_with_mixed_currencies_is_none(self, _mock_get_all):
        self.assertIsNone(resolve_scope_currency())

    @patch("ury.ury.api.ury_dashboard.frappe.get_all", return_value=["AED", "AED"])
    def test_all_companies_sharing_a_currency(self, _mock_get_all):
        self.assertEqual(resolve_scope_currency(), "AED")


@patch("ury.ury.api.ury_dashboard.check_branch_access", new=lambda branch: None)
class TestGetNeedsAttention(FrappeTestCase):

    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    def test_cache_hit_returns_immediately(self, mock_cache_obj):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        cached_items = [{"type": "pending_payment", "severity": "high"}]
        mock_cache_instance.get_value.return_value = cached_items

        result = get_needs_attention(branch="URY Branch")

        self.assertEqual(result, cached_items)
        mock_cache_instance.get_value.assert_called_once_with("ury_dashboard_needs_attention:URY Branch")

    @patch("ury.ury.api.ury_dashboard.frappe.get_all")
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql")
    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    @patch("ury.ury.api.ury_dashboard.add_to_date")
    @patch("ury.ury.api.ury_dashboard.get_datetime")
    @patch("ury.ury.api.ury_dashboard.today")
    def test_cache_miss_with_pending_payments(self, mock_today, mock_get_datetime, mock_add_to_date, mock_cache_obj, mock_sql, mock_get_all):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        mock_cache_instance.get_value.return_value = None

        mock_today.return_value = "2026-08-19"
        mock_get_datetime.return_value = "2026-08-19 10:00:00"
        mock_add_to_date.return_value = "2026-08-19 09:45:00"

        mock_sql.return_value = [{"name": "INV-001", "creation": "2026-08-19 09:00:00"}]
        mock_get_all.side_effect = [[], [], []]

        result = get_needs_attention(branch="URY Branch")

        pending_items = [item for item in result if item["type"] == "pending_payment"]
        self.assertEqual(len(pending_items), 1)
        self.assertEqual(pending_items[0]["severity"], "high")
        mock_cache_instance.set_value.assert_called_once()

    @patch("ury.ury.api.ury_dashboard.frappe.get_all")
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql")
    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    @patch("ury.ury.api.ury_dashboard.add_to_date")
    @patch("ury.ury.api.ury_dashboard.get_datetime")
    @patch("ury.ury.api.ury_dashboard.today")
    def test_cache_miss_all_empty(self, mock_today, mock_get_datetime, mock_add_to_date, mock_cache_obj, mock_sql, mock_get_all):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        mock_cache_instance.get_value.return_value = None

        mock_today.return_value = "2026-08-19"
        mock_get_datetime.return_value = "2026-08-19 10:00:00"
        mock_add_to_date.return_value = "2026-08-19 09:45:00"

        mock_sql.return_value = []
        mock_get_all.side_effect = [[], [], []]

        result = get_needs_attention(branch=None)

        self.assertEqual(result, [])

    @patch("ury.ury.api.ury_dashboard.frappe.get_all")
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql")
    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    @patch("ury.ury.api.ury_dashboard.add_to_date")
    @patch("ury.ury.api.ury_dashboard.get_datetime")
    @patch("ury.ury.api.ury_dashboard._business_day_bounds")
    def test_pending_payment_query_is_capped_to_business_day_window(
        self, mock_bounds, mock_get_datetime, mock_add_to_date, mock_cache_obj, mock_sql, mock_get_all
    ):
        """Regression test for the unpaid-orders age-cap bug: the pending-
        payment query must bound `creation` on both sides (>= shift_start,
        < shift_end), not just the 15-minute-old lower bound — otherwise a
        months-old seed draft outside the current shift window is picked up.
        """
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        mock_cache_instance.get_value.return_value = None

        mock_get_datetime.return_value = "2026-08-19 10:00:00"
        mock_add_to_date.return_value = "2026-08-19 09:45:00"
        mock_bounds.return_value = ("2026-08-19 06:00:00", "2026-08-20 06:00:00")

        mock_sql.return_value = []
        mock_get_all.side_effect = [[], [], []]

        get_needs_attention(branch="URY Branch")

        mock_bounds.assert_called_once_with("URY Branch")

        query, params = mock_sql.call_args[0][0], mock_sql.call_args[0][1]
        self.assertIn("creation >= %(shift_start)s", query)
        self.assertIn("creation < %(shift_end)s", query)
        self.assertEqual(params["shift_start"], "2026-08-19 06:00:00")
        self.assertEqual(params["shift_end"], "2026-08-20 06:00:00")

    def test_business_day_window_excludes_old_draft_includes_recent_one(self):
        """Focused unit test of the date-window condition itself (no DB): a
        draft created before `shift_start` must fall outside the
        [shift_start, shift_end) window used by the pending-payment query,
        while one created just after `shift_start` must fall inside it.
        """
        shift_start = get_datetime("2026-08-19 06:00:00")
        shift_end = get_datetime("2026-08-20 06:00:00")

        old_draft_creation = get_datetime("2026-06-01 12:00:00")
        recent_draft_creation = get_datetime("2026-08-19 09:00:00")

        def in_window(creation):
            return shift_start <= creation < shift_end

        self.assertFalse(in_window(old_draft_creation))
        self.assertTrue(in_window(recent_draft_creation))


@patch("ury.ury.api.ury_dashboard.check_branch_access", new=lambda branch: None)
class TestGetShiftMetrics(FrappeTestCase):

    def setUp(self):
        super().setUp()
        patcher = patch("ury.ury.api.ury_dashboard._sales_masked_for_user", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    def test_cache_hit_returns_immediately(self, mock_cache_obj):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        cached_metrics = {"sales": 500.0, "covers": 10, "avg_per_cover": 50.0, "avg_ticket_minutes": 12.5}
        mock_cache_instance.get_value.return_value = cached_metrics

        result = get_shift_metrics(branch="URY Branch")

        self.assertEqual(result, cached_metrics)
        mock_cache_instance.get_value.assert_called_once()

    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql")
    @patch("ury.ury.api.ury_dashboard.frappe.db.get_value")
    def test_cache_miss_with_metrics(self, mock_get_value, mock_sql, mock_cache_obj):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        mock_cache_instance.get_value.return_value = None

        mock_get_value.return_value = None

        mock_sql.side_effect = [
            [frappe._dict({"invoice_count": 5, "sales": 500.0, "covers": 10})],
            [frappe._dict({"avg_ticket_minutes": 12.5})],
        ]

        result = get_shift_metrics(branch="URY Branch")

        self.assertEqual(result["sales"], 500.0)
        self.assertEqual(result["covers"], 10)
        self.assertEqual(result["avg_per_cover"], 50.0)
        self.assertEqual(result["avg_ticket_minutes"], 12.5)

    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql")
    @patch("ury.ury.api.ury_dashboard.frappe.db.get_value")
    def test_cache_miss_zero_covers_no_division_error(self, mock_get_value, mock_sql, mock_cache_obj):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        mock_cache_instance.get_value.return_value = None

        mock_get_value.return_value = None

        mock_sql.side_effect = [
            [frappe._dict({"invoice_count": 0, "sales": 0, "covers": 0})],
            [frappe._dict({"avg_ticket_minutes": None})],
        ]

        result = get_shift_metrics(branch=None)

        self.assertEqual(result["covers"], 0)
        self.assertEqual(result["avg_per_cover"], 0)


@patch("ury.ury.api.ury_dashboard.check_branch_access", new=lambda branch: None)
class TestGetDepartmentActivity(FrappeTestCase):

    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    def test_cache_hit_returns_immediately(self, mock_cache_obj):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        cached_activity = {"branch": "URY Branch", "as_of": "now", "rows": []}
        mock_cache_instance.get_value.return_value = cached_activity

        result = get_department_activity(branch="URY Branch")

        self.assertEqual(result, cached_activity)
        mock_cache_instance.get_value.assert_called_once()

    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql")
    @patch("ury.ury.api.ury_dashboard.frappe.db.get_value")
    def test_combines_kot_and_work_order_rows_for_the_same_department(
        self, mock_get_value, mock_sql, mock_cache_obj
    ):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        mock_cache_instance.get_value.return_value = None
        mock_get_value.return_value = None

        mock_sql.side_effect = [
            [frappe._dict({"department": "Kitchen", "tickets_fired": 10, "tickets_served": 6})],
            [frappe._dict({"department": "Kitchen", "work_orders_completed": 12, "qty_produced": 108.0})],
        ]

        result = get_department_activity(branch="URY Branch")

        self.assertEqual(len(result["rows"]), 1)
        row = result["rows"][0]
        self.assertEqual(row["department"], "Kitchen")
        self.assertEqual(row["tickets_fired"], 10)
        self.assertEqual(row["tickets_served"], 6)
        self.assertEqual(row["work_orders_completed"], 12)
        self.assertEqual(row["qty_produced"], 108.0)

    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql")
    @patch("ury.ury.api.ury_dashboard.frappe.db.get_value")
    def test_department_with_only_kot_activity_has_zeroed_production_fields(
        self, mock_get_value, mock_sql, mock_cache_obj
    ):
        """A department can fire/serve KOTs without a Work Order ever
        completing in the window (e.g. a DIRECT_RETAIL department) -- that
        must render as zero, not be dropped or crash on a missing key."""
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        mock_cache_instance.get_value.return_value = None
        mock_get_value.return_value = None

        mock_sql.side_effect = [
            [frappe._dict({"department": "Bar", "tickets_fired": 3, "tickets_served": 1})],
            [],
        ]

        result = get_department_activity(branch="URY Branch")

        row = result["rows"][0]
        self.assertEqual(row["department"], "Bar")
        self.assertEqual(row["tickets_fired"], 3)
        self.assertEqual(row["work_orders_completed"], 0)
        self.assertEqual(row["qty_produced"], 0)

    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql")
    @patch("ury.ury.api.ury_dashboard.frappe.db.get_value")
    def test_department_with_only_production_has_zeroed_kot_fields(self, mock_get_value, mock_sql, mock_cache_obj):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        mock_cache_instance.get_value.return_value = None
        mock_get_value.return_value = None

        mock_sql.side_effect = [
            [],
            [frappe._dict({"department": "Salad", "work_orders_completed": 4, "qty_produced": 40.0})],
        ]

        result = get_department_activity(branch="URY Branch")

        row = result["rows"][0]
        self.assertEqual(row["department"], "Salad")
        self.assertEqual(row["tickets_fired"], 0)
        self.assertEqual(row["tickets_served"], 0)
        self.assertEqual(row["work_orders_completed"], 4)

    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql")
    @patch("ury.ury.api.ury_dashboard.frappe.db.get_value")
    def test_no_activity_returns_empty_rows_not_an_error(self, mock_get_value, mock_sql, mock_cache_obj):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        mock_cache_instance.get_value.return_value = None
        mock_get_value.return_value = None

        mock_sql.side_effect = [[], []]

        result = get_department_activity(branch="URY Branch")

        self.assertEqual(result["rows"], [])
        self.assertEqual(result["branch"], "URY Branch")

    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql")
    @patch("ury.ury.api.ury_dashboard.frappe.db.get_value")
    def test_rows_are_sorted_by_department(self, mock_get_value, mock_sql, mock_cache_obj):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        mock_cache_instance.get_value.return_value = None
        mock_get_value.return_value = None

        mock_sql.side_effect = [
            [
                frappe._dict({"department": "Salad", "tickets_fired": 1, "tickets_served": 1}),
                frappe._dict({"department": "Bar", "tickets_fired": 2, "tickets_served": 2}),
            ],
            [],
        ]

        result = get_department_activity(branch="URY Branch")

        self.assertEqual([row["department"] for row in result["rows"]], ["Bar", "Salad"])


@patch("ury.ury.api.ury_dashboard.check_branch_access", new=lambda branch: None)
class TestGetBaseline(FrappeTestCase):

    def setUp(self):
        super().setUp()
        patcher = patch("ury.ury.api.ury_dashboard._sales_masked_for_user", return_value=False)
        patcher.start()
        self.addCleanup(patcher.stop)

    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql")
    @patch("ury.ury.api.ury_dashboard.get_datetime")
    def test_empty_rows_returns_zeros(self, mock_get_datetime, mock_sql, mock_cache_obj):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        mock_cache_instance.get_value.return_value = None

        mock_get_datetime.return_value = MagicMock(weekday=MagicMock(return_value=2), hour=14)
        mock_get_datetime.return_value.weekday.return_value = 2
        mock_get_datetime.return_value.hour = 14

        mock_sql.return_value = []

        result = get_baseline(branch="URY Branch", weeks=6)

        self.assertEqual(result["sample_days"], 0)
        self.assertEqual(result["median_sales"], 0)
        self.assertEqual(result["median_covers"], 0)

    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql")
    @patch("ury.ury.api.ury_dashboard.get_datetime")
    def test_three_rows_median_calculation(self, mock_get_datetime, mock_sql, mock_cache_obj):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        mock_cache_instance.get_value.return_value = None

        mock_get_datetime.return_value = MagicMock(weekday=MagicMock(return_value=3), hour=12)
        mock_get_datetime.return_value.weekday.return_value = 3
        mock_get_datetime.return_value.hour = 12

        mock_sql.return_value = [
            frappe._dict({"d": "2026-08-12", "sales": 100, "covers": 5}),
            frappe._dict({"d": "2026-08-05", "sales": 300, "covers": 15}),
            frappe._dict({"d": "2026-08-19", "sales": 200, "covers": 10}),
        ]

        result = get_baseline(branch=None, weeks=6)

        self.assertEqual(result["sample_days"], 3)
        self.assertEqual(result["median_sales"], 200)
        self.assertEqual(result["median_covers"], 10)

    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql")
    @patch("ury.ury.api.ury_dashboard.get_datetime")
    def test_two_rows_median_average_of_two_middle_values(self, mock_get_datetime, mock_sql, mock_cache_obj):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        mock_cache_instance.get_value.return_value = None

        mock_get_datetime.return_value = MagicMock(weekday=MagicMock(return_value=1), hour=10)
        mock_get_datetime.return_value.weekday.return_value = 1
        mock_get_datetime.return_value.hour = 10

        mock_sql.return_value = [
            frappe._dict({"d": "2026-08-12", "sales": 100, "covers": 5}),
            frappe._dict({"d": "2026-08-05", "sales": 300, "covers": 15}),
        ]

        result = get_baseline(branch="URY Branch", weeks=6)

        self.assertEqual(result["sample_days"], 2)
        self.assertEqual(result["median_sales"], 200.0)
        self.assertEqual(result["median_covers"], 10.0)


@patch("ury.ury.api.ury_dashboard.check_branch_access", new=lambda branch: None)
class TestGetFloorLoad(FrappeTestCase):

    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql")
    def test_floor_load_returns_waiter_data(self, mock_sql, mock_cache_obj):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        mock_cache_instance.get_value.return_value = None

        mock_sql.return_value = [
            {"waiter": "John", "table_count": 3},
            {"waiter": "Jane", "table_count": 1},
        ]

        result = get_floor_load(branch="URY Branch")

        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["waiter"], "John")
        self.assertEqual(result[0]["table_count"], 3)
        mock_cache_instance.set_value.assert_called_once()

    @patch("ury.ury.api.ury_dashboard.frappe.cache")
    @patch("ury.ury.api.ury_dashboard.frappe.db.sql")
    def test_floor_load_cache_hit(self, mock_sql, mock_cache_obj):
        mock_cache_instance = MagicMock()
        mock_cache_obj.return_value = mock_cache_instance
        cached_data = [{"waiter": "Alice", "table_count": 2}]
        mock_cache_instance.get_value.return_value = cached_data

        result = get_floor_load(branch="URY Branch")

        self.assertEqual(result, cached_data)
        mock_sql.assert_not_called()
