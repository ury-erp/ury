# Copyright (c) 2026, Tridz Technologies Pvt. Ltd and Contributors
# See license.txt

"""Priority-3 whitelisted-function audit: ury_pos/api.py cashier surface.

Covers functions with zero prior coverage (per grep against test_api.py):
  - _trim_to_requested_limit: page size and `next` flag of getPosInvoice.
  - searchPosInvoice: branch scoping + Administrator/System Manager bypass
    when getBranch() raises (no branch assigned).

Pattern follows test_api.py: patch frappe.db.sql / frappe.get_all /
frappe.session / frappe.get_roles directly on the ury.ury_pos.api module.
"""

import frappe
from frappe.tests.utils import FrappeTestCase
from unittest.mock import patch

from ury.ury_pos import api


class TestTrimToRequestedLimit(FrappeTestCase):
    def test_trim_helper_other_statuses_keep_next_flag(self):
        rows = [{"name": f"INV-{i}"} for i in range(3)]
        self.assertTrue(api._trim_to_requested_limit(rows, 3, "Draft"))
        self.assertEqual(len(rows), 2)

        rows = [{"name": "INV-0"}]
        self.assertFalse(api._trim_to_requested_limit(rows, 3, "Draft"))
        self.assertEqual(len(rows), 1)

    def test_trim_helper_recently_paid_caps_at_requested(self):
        rows = [{"name": f"INV-{i}"} for i in range(6)]
        self.assertFalse(api._trim_to_requested_limit(rows, 6, "Recently Paid"))
        self.assertEqual(len(rows), 5)


class TestSearchPosInvoiceBranchScoping(FrappeTestCase):
    """searchPosInvoice(): empty-query short-circuit, branch scoping, and the
    Administrator/System Manager bypass when getBranch() raises."""

    def test_empty_query_returns_empty_without_touching_db(self):
        result = api.searchPosInvoice(query="", status="Draft")
        self.assertEqual(result, {"data": [], "next": False})

    @patch("ury.ury_pos.api._enrich_split_group_meta", side_effect=lambda rows: rows)
    @patch("ury.ury_pos.api.frappe.get_all")
    @patch("ury.ury_pos.api.getBranch")
    def test_branch_filter_applied_for_normal_user(
        self, mock_get_branch, mock_get_all, mock_enrich
    ):
        mock_get_branch.return_value = "Branch A"
        mock_get_all.return_value = []

        api.searchPosInvoice(query="9999", status="Draft")

        _, kwargs = mock_get_all.call_args
        self.assertEqual(kwargs["filters"]["branch"], "Branch A")

    @patch("ury.ury_pos.api._enrich_split_group_meta", side_effect=lambda rows: rows)
    @patch("ury.ury_pos.api.frappe.get_all")
    @patch("ury.ury_pos.api.getBranch", side_effect=frappe.ValidationError)
    @patch("ury.ury_pos.api.frappe.get_roles")
    @patch("ury.ury_pos.api.frappe.session")
    def test_administrator_without_branch_searches_all_branches(
        self, mock_session, mock_get_roles, mock_get_branch, mock_get_all, mock_enrich
    ):
        mock_session.user = "Administrator"
        mock_get_roles.return_value = ["System Manager"]
        mock_get_all.return_value = []

        api.searchPosInvoice(query="9999", status="Draft")

        _, kwargs = mock_get_all.call_args
        self.assertNotIn("branch", kwargs["filters"])

    @patch("ury.ury_pos.api._enrich_split_group_meta", side_effect=lambda rows: rows)
    @patch("ury.ury_pos.api.frappe.get_all")
    @patch("ury.ury_pos.api.getBranch", side_effect=frappe.ValidationError)
    @patch("ury.ury_pos.api.frappe.get_roles")
    @patch("ury.ury_pos.api.frappe.session")
    def test_non_admin_without_branch_reraises(
        self, mock_session, mock_get_roles, mock_get_branch, mock_get_all, mock_enrich
    ):
        mock_session.user = "waiter@test.com"
        mock_get_roles.return_value = ["URY Waiter"]

        with self.assertRaises(frappe.ValidationError):
            api.searchPosInvoice(query="9999", status="Draft")

        mock_get_all.assert_not_called()

    @patch("ury.ury_pos.api._enrich_split_group_meta", side_effect=lambda rows: rows)
    @patch("ury.ury_pos.api.frappe.get_all")
    @patch("ury.ury_pos.api.getBranch")
    def test_unbilled_status_overrides_filters(
        self, mock_get_branch, mock_get_all, mock_enrich
    ):
        mock_get_branch.return_value = "Branch A"
        mock_get_all.return_value = []

        api.searchPosInvoice(query="abc", status="Unbilled")

        _, kwargs = mock_get_all.call_args
        self.assertEqual(kwargs["filters"]["status"], "draft")
        self.assertEqual(kwargs["filters"]["invoice_printed"], 0)

    @patch("ury.ury_pos.api._enrich_split_group_meta", side_effect=lambda rows: rows)
    @patch("ury.ury_pos.api.frappe.get_all")
    @patch("ury.ury_pos.api.getBranch")
    def test_next_true_when_page_full(self, mock_get_branch, mock_get_all, mock_enrich):
        mock_get_branch.return_value = "Branch A"
        mock_get_all.return_value = [{"name": f"INV-{i}"} for i in range(10)]

        result = api.searchPosInvoice(query="abc", status="Draft")

        self.assertTrue(result["next"])

    @patch("ury.ury_pos.api._enrich_split_group_meta", side_effect=lambda rows: rows)
    @patch("ury.ury_pos.api.frappe.get_all")
    @patch("ury.ury_pos.api.getBranch")
    def test_next_false_when_page_not_full(self, mock_get_branch, mock_get_all, mock_enrich):
        mock_get_branch.return_value = "Branch A"
        mock_get_all.return_value = [{"name": "INV-1"}]

        result = api.searchPosInvoice(query="abc", status="Draft")

        self.assertFalse(result["next"])
