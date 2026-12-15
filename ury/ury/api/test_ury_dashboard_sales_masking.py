from unittest.mock import MagicMock, patch

from frappe.tests.utils import FrappeTestCase

from ury.ury.api.ury_dashboard import (
    _mask_sales,
    _sales_masked_for_user,
    get_baseline,
    get_dashboard_stats,
    get_shift_metrics,
)

MODULE = "ury.ury.api.ury_dashboard"


class TestSalesMaskedForUser(FrappeTestCase):

    @patch(f"{MODULE}.frappe.get_roles", return_value=["URY Cashier", "All"])
    @patch(f"{MODULE}.frappe.get_all")
    def test_masked_when_user_role_configured(self, mock_get_all, _roles):
        mock_get_all.side_effect = [["Profile A"], ["URY Cashier"]]
        self.assertTrue(_sales_masked_for_user("Branch A"))

    @patch(f"{MODULE}.frappe.get_roles", return_value=["URY Manager"])
    @patch(f"{MODULE}.frappe.get_all")
    def test_not_masked_for_other_roles(self, mock_get_all, _roles):
        mock_get_all.side_effect = [["Profile A"], ["URY Cashier"]]
        self.assertFalse(_sales_masked_for_user("Branch A"))

    @patch(f"{MODULE}.frappe.get_all", return_value=[])
    def test_fails_open_without_profile(self, _get_all):
        self.assertFalse(_sales_masked_for_user("Branch A"))

    @patch(f"{MODULE}.frappe.get_roles", return_value=["URY Cashier"])
    @patch(f"{MODULE}.frappe.get_all")
    def test_scopes_profiles_to_branch(self, mock_get_all, _roles):
        mock_get_all.side_effect = [["Profile A"], []]
        self.assertFalse(_sales_masked_for_user("Branch A"))
        self.assertEqual(
            mock_get_all.call_args_list[0].kwargs["filters"], {"disabled": 0, "branch": "Branch A"}
        )


class TestMaskSales(FrappeTestCase):

    @patch(f"{MODULE}._sales_masked_for_user", return_value=True)
    def test_masked_copy_leaves_source_untouched(self, _masked):
        source = {"todays_sales": 90.0, "orders_today": 3, "currency_breakdown": [{"currency": "AED", "sales": 90.0}]}
        out = _mask_sales(source, ("todays_sales",), "B", "currency_breakdown")
        self.assertIsNone(out["todays_sales"])
        self.assertIsNone(out["currency_breakdown"][0]["sales"])
        self.assertTrue(out["sales_masked"])
        self.assertEqual(out["orders_today"], 3)
        self.assertEqual(source["todays_sales"], 90.0)
        self.assertEqual(source["currency_breakdown"][0]["sales"], 90.0)

    @patch(f"{MODULE}._sales_masked_for_user", return_value=False)
    def test_unmasked_returns_values(self, _masked):
        source = {"todays_sales": 90.0}
        self.assertEqual(_mask_sales(source, ("todays_sales",), "B"), {"todays_sales": 90.0})


class TestEndpointsMaskCachedValues(FrappeTestCase):

    def _cache(self, mock_cache, value):
        mock_cache.return_value = MagicMock(get_value=MagicMock(return_value=value))

    @patch(f"{MODULE}._sales_masked_for_user", return_value=True)
    @patch(f"{MODULE}.frappe.cache")
    def test_dashboard_stats(self, mock_cache, _masked):
        cached = {"todays_sales": 500.0, "orders_today": 5, "avg_order_value": 100.0, "currency_breakdown": []}
        self._cache(mock_cache, cached)
        result = get_dashboard_stats(branch="B")
        self.assertIsNone(result["todays_sales"])
        self.assertTrue(result["sales_masked"])
        self.assertEqual(result["avg_order_value"], 100.0)
        self.assertEqual(cached["todays_sales"], 500.0)

    @patch(f"{MODULE}._sales_masked_for_user", return_value=True)
    @patch(f"{MODULE}.frappe.cache")
    def test_shift_metrics(self, mock_cache, _masked):
        self._cache(mock_cache, {"sales": 500.0, "covers": 10, "avg_per_cover": 50.0, "avg_ticket_minutes": 12.5})
        result = get_shift_metrics(branch="B")
        self.assertIsNone(result["sales"])
        self.assertEqual(result["avg_per_cover"], 50.0)
        self.assertEqual(result["covers"], 10)

    @patch(f"{MODULE}._sales_masked_for_user", return_value=True)
    @patch(f"{MODULE}.frappe.cache")
    def test_baseline(self, mock_cache, _masked):
        self._cache(mock_cache, {"sample_days": 4, "median_sales": 800.0, "median_covers": 20})
        result = get_baseline(branch="B")
        self.assertIsNone(result["median_sales"])
        self.assertEqual(result["median_covers"], 20)

    @patch(f"{MODULE}._sales_masked_for_user", return_value=False)
    @patch(f"{MODULE}.frappe.cache")
    def test_unmasked_user_gets_values(self, mock_cache, _masked):
        self._cache(mock_cache, {"sales": 500.0, "covers": 10})
        self.assertEqual(get_shift_metrics(branch="B")["sales"], 500.0)
