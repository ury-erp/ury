import frappe
from frappe.tests.utils import FrappeTestCase
from unittest.mock import patch, MagicMock
from datetime import datetime
from ury.ury.api.ury_kot_display import (
    confirm_cancel_kot,
    serve_kot,
    _apply_cancellations,
    _ensure_ready_before_serve,
)
from frappe.utils import add_to_date, get_datetime, now_datetime
from ury.ury.api.ury_kot_display import _kot_display_filters


class TestServeKotBlocksCancelled(FrappeTestCase):

    @patch("ury.ury.api.ury_kot_display.frappe.db.set_value")
    @patch("ury.ury.api.ury_kot_display.frappe.has_permission")
    @patch("ury.ury.api.ury_kot_display.frappe.get_doc")
    @patch("ury.ury.api.ury_kot_display.frappe.request", None)
    def test_serve_rejects_cancelled_kot(self, mock_get_doc, mock_has_permission, mock_set_value):
        mock_doc = MagicMock()
        mock_doc.type = "Cancelled"
        mock_get_doc.return_value = mock_doc
        mock_has_permission.return_value = True

        with self.assertRaisesRegex(frappe.ValidationError, "KOT has been cancelled and cannot be served"):
            serve_kot("KOT-001")

        mock_set_value.assert_not_called()

    @patch("ury.ury.api.ury_kot_display.frappe.db.set_value")
    @patch("ury.ury.api.ury_kot_display.frappe.has_permission")
    @patch("ury.ury.api.ury_kot_display.frappe.get_doc")
    @patch("ury.ury.api.ury_kot_display.frappe.request", None)
    def test_serve_rejects_partially_cancelled_kot(self, mock_get_doc, mock_has_permission, mock_set_value):
        mock_doc = MagicMock()
        mock_doc.type = "Partially cancelled"
        mock_get_doc.return_value = mock_doc
        mock_has_permission.return_value = True

        with self.assertRaisesRegex(frappe.ValidationError, "KOT has been cancelled and cannot be served"):
            serve_kot("KOT-001")

        mock_set_value.assert_not_called()

    @patch("ury.ury.api.ury_kot_display.get_datetime")
    @patch("ury.ury.api.ury_kot_display.frappe.db.set_value")
    @patch("ury.ury.api.ury_kot_display.frappe.has_permission")
    @patch("ury.ury.api.ury_kot_display.frappe.get_doc")
    @patch("ury.ury.api.ury_kot_display.frappe.request", None)
    def test_serve_allows_non_cancelled_kot(self, mock_get_doc, mock_has_permission, mock_set_value, mock_get_datetime):
        mock_doc = MagicMock()
        mock_doc.type = "New Order"
        mock_doc.creation = datetime(2024, 1, 1)
        mock_get_doc.return_value = mock_doc
        mock_get_datetime.return_value = datetime(2024, 1, 1, 0, 5)
        mock_has_permission.return_value = True

        serve_kot("KOT-001")

        mock_set_value.assert_any_call("URY KOT", "KOT-001", "order_status", "Served")


class TestApplyCancellations(FrappeTestCase):

    def _apply(self, kots, reduced):
        with patch(
            "ury.ury.api.ury_kot_display.get_reduced_quantities", return_value=reduced
        ):
            return _apply_cancellations(kots)

    def _order(self):
        return {
            "name": "KOT-1",
            "invoice": "INV-1",
            "type": "New Order",
            "kot_items": [
                {"name": "ROW-1", "item": "Chicken Biryani", "quantity": 3},
                {"name": "ROW-2", "item": "Mutton Biryani", "quantity": 2},
            ],
        }

    def test_partial_cancel_keeps_ticket_with_remaining_quantity(self):
        result = self._apply([self._order()], {"ROW-1": 2})

        self.assertEqual([i["quantity"] for i in result[0]["kot_items"]], [2, 2])

    def test_removed_item_is_dropped_and_the_rest_stays(self):
        result = self._apply([self._order()], {"ROW-1": 0})

        self.assertEqual([i["name"] for i in result[0]["kot_items"]], ["ROW-2"])

    def test_ticket_is_hidden_only_when_nothing_is_left(self):
        self.assertEqual(self._apply([self._order()], {"ROW-1": 0, "ROW-2": 0}), [])

    def test_cancel_ticket_is_left_unchanged(self):
        cancel = {
            "name": "CNCL-1",
            "invoice": "INV-1",
            "type": "Partially cancelled",
            "kot_items": [{"name": "C-ROW", "quantity": 3, "cancelled_qty": 1}],
        }
        result = self._apply([cancel], {"ROW-1": 0})

        self.assertEqual(result, [cancel])

    def _cancel(self, *dispositions):
        return {
            "name": "CNCL-1",
            "invoice": "INV-1",
            "type": "Partially cancelled",
            "kot_items": [
                {"name": f"C-{i}", "cancelled_qty": 1, "disposition": d}
                for i, d in enumerate(dispositions)
            ],
        }

    def test_cancel_ticket_resolved_before_the_release_is_hidden(self):
        self.assertEqual(self._apply([self._cancel("Wasted", "Returned to Stock")], {}), [])

    def test_cancel_ticket_with_a_pending_row_stays(self):
        cancel = self._cancel("Wasted", "Pending")

        self.assertEqual(self._apply([cancel], {}), [cancel])


class TestServeSkipsRemovedItems(FrappeTestCase):

    def test_an_item_removed_from_the_order_is_not_marked_ready(self):
        with patch("ury.ury.api.ury_kot_display.frappe.get_all", return_value=["ROW-1", "ROW-2", "ROW-3"]), patch(
            "ury.ury.api.ury_kot_display.frappe.db.get_value", return_value="INV-1"
        ), patch(
            "ury.ury.api.ury_kot_display.get_reduced_quantities", return_value={"ROW-1": 2, "ROW-2": 0}
        ), patch("ury.ury.api.ury_kot_item_execution_service.mark_item_ready") as mark_ready:
            _ensure_ready_before_serve("KOT-1")

        self.assertEqual([c.args[0] for c in mark_ready.call_args_list], ["ROW-1", "ROW-3"])


class TestURYKOTDisplaySEC06(FrappeTestCase):

    @patch("ury.ury.api.ury_kot_display.frappe.db.set_value")
    @patch("ury.ury.api.ury_kot_display.getBranch")
    @patch("ury.ury.api.ury_kot_display.frappe.has_permission")
    @patch("ury.ury.api.ury_kot_display.frappe.get_doc")
    @patch("ury.ury.api.ury_kot_display.frappe.get_roles")
    @patch("ury.ury.api.ury_kot_display.frappe.session")
    def test_user_without_write_access_is_refused(self, mock_session, mock_get_roles, mock_get_doc, mock_has_permission, mock_get_branch, mock_set_value):
        mock_session.user = "normal_user@test.com"
        mock_get_roles.return_value = ["Cashier"]
        
        mock_has_permission.return_value = False

        with self.assertRaisesRegex(frappe.PermissionError, "do not have permission"):
            confirm_cancel_kot("KOT-001")

    @patch("ury.ury.api.ury_kot_display.frappe.db.set_value")
    @patch("ury.ury.api.ury_kot_display.getBranch")
    @patch("ury.ury.api.ury_kot_display.frappe.has_permission")
    @patch("ury.ury.api.ury_kot_display.frappe.get_doc")
    @patch("ury.ury.api.ury_kot_display.frappe.get_roles")
    @patch("ury.ury.api.ury_kot_display.frappe.session")
    def test_manager_success(self, mock_session, mock_get_roles, mock_get_doc, mock_has_permission, mock_get_branch, mock_set_value):
        mock_session.user = "manager@test.com"
        mock_get_roles.return_value = ["URY Manager"]
        
        mock_doc = MagicMock()
        mock_doc.branch = "Branch A"
        mock_get_doc.return_value = mock_doc
        
        mock_has_permission.return_value = True
        mock_get_branch.return_value = "Branch A"
        
        confirm_cancel_kot("KOT-001")
        
        # Verify set_value was called to set verified and verified_by
        self.assertEqual(mock_set_value.call_count, 2)
        mock_set_value.assert_any_call("URY KOT", "KOT-001", "verified", 1)
        mock_set_value.assert_any_call("URY KOT", "KOT-001", "verified_by", "manager@test.com")

    @patch("ury.ury.api.ury_kot_display.frappe.db.set_value")
    @patch("ury.ury.api.ury_kot_display.getBranch")
    @patch("ury.ury.api.ury_kot_display.frappe.has_permission")
    @patch("ury.ury.api.ury_kot_display.frappe.get_doc")
    @patch("ury.ury.api.ury_kot_display.frappe.get_roles")
    @patch("ury.ury.api.ury_kot_display.frappe.session")
    def test_document_permission_fails(self, mock_session, mock_get_roles, mock_get_doc, mock_has_permission, mock_get_branch, mock_set_value):
        mock_session.user = "manager@test.com"
        mock_get_roles.return_value = ["URY Manager"]
        
        mock_doc = MagicMock()
        mock_get_doc.return_value = mock_doc
        
        mock_has_permission.return_value = False # Document permission denied
        
        with self.assertRaisesRegex(frappe.PermissionError, "You do not have permission to modify this KOT"):
            confirm_cancel_kot("KOT-001")

    @patch("ury.ury.api.ury_kot_display.frappe.db.set_value")
    @patch("ury.ury.api.ury_kot_display.getBranch")
    @patch("ury.ury.api.ury_kot_display.frappe.has_permission")
    @patch("ury.ury.api.ury_kot_display.frappe.get_doc")
    @patch("ury.ury.api.ury_kot_display.frappe.get_roles")
    @patch("ury.ury.api.ury_kot_display.frappe.session")
    def test_branch_permission_fails(self, mock_session, mock_get_roles, mock_get_doc, mock_has_permission, mock_get_branch, mock_set_value):
        mock_session.user = "manager@test.com"
        mock_get_roles.return_value = ["URY Manager"]
        
        mock_doc = MagicMock()
        mock_doc.branch = "Branch B"
        mock_get_doc.return_value = mock_doc
        
        mock_has_permission.return_value = True
        mock_get_branch.return_value = "Branch A" # Mismatched branch
        
        with self.assertRaisesRegex(frappe.PermissionError, "You do not have permission to modify KOTs from other branches"):
            confirm_cancel_kot("KOT-001")

    @patch("ury.ury.api.ury_kot_display.frappe.db.set_value")
    @patch("ury.ury.api.ury_kot_display.getBranch")
    @patch("ury.ury.api.ury_kot_display.frappe.has_permission")
    @patch("ury.ury.api.ury_kot_display.frappe.get_doc")
    @patch("ury.ury.api.ury_kot_display.frappe.get_roles")
    @patch("ury.ury.api.ury_kot_display.frappe.session")
    def test_administrator_bypasses_branch(self, mock_session, mock_get_roles, mock_get_doc, mock_has_permission, mock_get_branch, mock_set_value):
        mock_session.user = "Administrator"
        mock_get_roles.return_value = ["Administrator"]
        
        mock_doc = MagicMock()
        mock_doc.branch = "Branch C"
        mock_get_doc.return_value = mock_doc
        
        mock_has_permission.return_value = True
        mock_get_branch.side_effect = frappe.ValidationError("No branch")
        
        confirm_cancel_kot("KOT-001")
        
        # Verify set_value was called to set verified and verified_by
        self.assertEqual(mock_set_value.call_count, 2)
        mock_set_value.assert_any_call("URY KOT", "KOT-001", "verified", 1)
        mock_set_value.assert_any_call("URY KOT", "KOT-001", "verified_by", "Administrator")


class TestKOTDisplayWindow(FrappeTestCase):
    def _since(self, order_status, shift_start):
        with patch.object(frappe.db, "get_value", return_value=shift_start):
            return _kot_display_filters(order_status, "Branch A")["creation"][1]

    def test_unserved_tickets_stay_from_the_start_of_the_open_shift(self):
        shift = add_to_date(now_datetime(), days=-2)
        self.assertEqual(get_datetime(self._since("Ready For Prepare", shift)), shift)

    def test_never_shorter_than_three_hours(self):
        limit = add_to_date(now_datetime(), hours=-2, minutes=-59)
        for shift in (None, add_to_date(now_datetime(), minutes=-10)):
            self.assertLess(get_datetime(self._since("Ready For Prepare", shift)), limit)

    def test_served_tickets_keep_the_three_hour_window(self):
        since = get_datetime(self._since("Served", add_to_date(now_datetime(), days=-2)))
        self.assertGreater(since, add_to_date(now_datetime(), hours=-3, minutes=-1))
