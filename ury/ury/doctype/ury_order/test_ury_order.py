# Copyright (c) 2023, Tridz Technologies Pvt. Ltd. and contributors
# See license.txt

import unittest
import json
import frappe
from types import SimpleNamespace
from frappe.tests.utils import FrappeTestCase
from unittest.mock import patch, MagicMock

from ury.ury.doctype.ury_order.ury_order import cancel_order, sync_order, price_items_for_invoice, reconcile_order_reservations, _resolve_or_create_pos_invoice, split_bill
from ury.ury.doctype.ury_order.ury_order import (
    _align_line_keys,
    _normalize_current_line_keys,
    _previous_line_snapshot,
)
from ury.ury.api.ury_stock_policy import StockPolicy

from unittest.mock import patch, MagicMock
from ury.ury.doctype.ury_order.ury_order import get_order_invoice
from ury.ury.doctype.ury_order.ury_order import get_table_order_context, get_captain_context
from ury.ury.doctype.ury_order.ury_order import (
    captain_transfer,
    get_captain_transfer_candidates,
    table_transfer,
)

def _branch_settings(**overrides):
    """Shape returned by `get_branch_settings` (one Branch `get_value(as_dict=True)`)."""
    settings = frappe._dict(
        company="Company A",
        custom_invoice_series_prefix=None,
        custom_aggregator_series_prefix=None,
        custom_active_menu=None,
        custom_default_tax_template=None,
        custom_default_room=None,
        custom_room_wise_menu=0,
        custom_order_type_wise_menu=0,
    )
    settings.update(overrides)
    return settings


class TestURYOrderSEC11(FrappeTestCase):
    @patch("ury.ury.doctype.ury_order.ury_order.getBranch")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_value")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_all")
    def test_get_order_invoice_unauthorized(self, mock_get_all, mock_get_value, mock_get_doc, mock_has_permission, mock_getBranch):
        mock_invoice = MagicMock()
        mock_invoice.branch = "Test Branch"
        mock_get_doc.return_value = mock_invoice
        mock_get_value.return_value = "POS-INV-001"
        
        # When table is not passed, but invoiceNo is passed
        mock_has_permission.return_value = False
        with self.assertRaises(frappe.PermissionError) as context:
            get_order_invoice(invoiceNo="POS-INV-001")
        self.assertIn("Not permitted to view this order", str(context.exception))
        
        mock_has_permission.return_value = True
        mock_getBranch.return_value = "Other Branch"
        with self.assertRaises(frappe.PermissionError) as context:
            get_order_invoice(invoiceNo="POS-INV-001")
        self.assertIn("outside your active branch", str(context.exception))
class TestURYOrder(FrappeTestCase):
    def setUp(self):
        # T3: reconcile_order_reservations() is now gated behind
        # get_branch_stock_policy(...).reservation_control_enabled. These
        # pre-existing tests all assert reservation-control-ON behavior, so
        # default the policy to enabled here; individual tests that need to
        # exercise the OFF/no-row path patch this again locally.
        patcher = patch(
            "ury.ury.doctype.ury_order.ury_order.get_branch_stock_policy",
            return_value=StockPolicy(True, False, False),
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    @patch("ury.ury.doctype.ury_order.ury_order.get_order_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.get_value")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.session")
    def test_sync_order_authorized(self, mock_session, mock_get_roles, mock_get_doc, mock_get_value, mock_has_permission, mock_get_order_invoice):
        # Setup mock invoice
        mock_invoice = MagicMock()
        mock_invoice.name = "POS-INV-001"
        mock_invoice.branch = "Test Branch"
        mock_invoice.restaurant_table = "Table 1"
        mock_invoice.invoice_printed = 0
        mock_invoice.items = []
        mock_invoice.waiter = "existing_waiter"

        mock_get_order_invoice.return_value = mock_invoice

        # Setup mock pos profile. transfer_role_permissions grants this
        # session user elevated access, modeling a legitimately-authorized
        # Manager/elevated Captain acting on another user's table order (the
        # Phase 3 ownership check would otherwise deny a plain role-mismatch
        # between session user and invoice.waiter).
        mock_pos_profile = MagicMock()
        mock_pos_profile.custom_enable_multiple_cashier = 0
        mock_pos_profile.applicable_for_users = []
        mock_pos_profile.transfer_role_permissions = _role_rows("URY Manager")
        mock_pos_profile.role_allowed_for_billing = _role_rows("URY Manager")
        mock_pos_profile.role_restricted_for_table_order = _role_rows()
        mock_pos_profile.applicable_for_users = []
        mock_get_doc.return_value = mock_pos_profile

        mock_get_roles.return_value = ["URY Manager"]

        # Setup session user
        mock_session.user = "authorized@example.com"

        # Setup has_permission to return True
        mock_has_permission.return_value = True

        # Call sync_order
        try:
            # We mock frappe.db.sql as well in another patch if needed
            with patch("ury.ury.doctype.ury_order.ury_order.frappe.db.sql") as mock_sql:
                # We expect this to not raise a PermissionError
                # It might raise other errors due to missing items etc, but we just want to ensure
                # it passes the permission check.
                # Actually, let's catch everything and just assert has_permission was called.
                try:
                    sync_order(
                        items="[]",
                        cashier="fake_cashier",
                        owner="fake_owner",
                        mode_of_payment="Cash",
                        customer="Test Customer",
                        no_of_pax=2,
                        last_invoice=None,
                        waiter="fake_waiter",
                        pos_profile="Test Profile"
                    )
                except Exception as e:
                    pass
                
                mock_has_permission.assert_any_call("POS Invoice", "write", doc=mock_invoice)
                
                # Verify fake cashier/waiter were ignored
                self.assertEqual(mock_invoice.cashier, "authorized@example.com")
                # Waiter should remain "existing_waiter" because it was an existing invoice and we don't overwrite
                self.assertEqual(mock_invoice.waiter, "existing_waiter")
        except Exception as e:
            self.fail(f"Test failed with {e}")

    @patch("ury.ury.doctype.ury_order.ury_order.get_order_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    def test_sync_order_unauthorized(self, mock_get_doc, mock_has_permission, mock_get_order_invoice):
        mock_pos_profile = MagicMock()
        mock_pos_profile.role_allowed_for_billing = _role_rows()
        mock_get_doc.return_value = mock_pos_profile

        mock_invoice = MagicMock()
        mock_invoice.name = "POS-INV-001"
        mock_get_order_invoice.return_value = mock_invoice
        
        # Setup has_permission to return False
        mock_has_permission.return_value = False
        
        with self.assertRaises(frappe.PermissionError):
            sync_order(
                items="[]",
                cashier="fake_cashier",
                owner="fake_owner",
                mode_of_payment="Cash",
                customer="Test Customer",
                no_of_pax=2,
                last_invoice=None,
                waiter="fake_waiter",
                pos_profile="Test Profile"
            )

    @patch("ury.ury.doctype.ury_order.ury_order.cancel_kot")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    def test_cancel_order_propagates_kot_cancellation_failure(
        self, mock_has_permission, mock_get_doc, mock_cancel_kot
    ):
        mock_invoice = MagicMock()
        mock_invoice.name = "POS-INV-001"
        mock_invoice.branch = "Test Branch"
        mock_invoice.restaurant_table = None
        mock_invoice.docstatus = 1
        mock_get_doc.return_value = mock_invoice
        mock_has_permission.return_value = True
        mock_cancel_kot.side_effect = Exception("kot cancellation failed")

        with self.assertRaisesRegex(Exception, "kot cancellation failed"):
            cancel_order("POS-INV-001", "customer changed mind")

        mock_invoice.db_set.assert_not_called()
        mock_invoice.cancel.assert_not_called()
        mock_cancel_kot.assert_called_once_with("POS-INV-001")

    @patch("ury.ury.doctype.ury_order.ury_order.release_order_reservations")
    @patch("ury.ury.doctype.ury_order.ury_order.cancel_kot")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    def test_cancel_order_releases_active_reservations(
        self, mock_has_permission, mock_get_doc, mock_cancel_kot, mock_release
    ):
        """cancel_order() must release the order's active stock reservations,
        not just cancel the KOT/invoice -- otherwise cancellation leaks
        reserved capacity indefinitely (sa-post-373-review-fixes Blocker 3)."""
        mock_invoice = MagicMock()
        mock_invoice.name = "POS-INV-001"
        mock_invoice.branch = "Test Branch"
        mock_invoice.restaurant_table = None
        mock_invoice.docstatus = 1
        mock_get_doc.return_value = mock_invoice
        mock_has_permission.return_value = True

        cancel_order("POS-INV-001", "customer changed mind")

        mock_cancel_kot.assert_called_once_with("POS-INV-001")
        mock_release.assert_called_once_with(
            "POS-INV-001", reason="Order cancelled: customer changed mind"
        )
        mock_invoice.cancel.assert_called_once()

    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    def test_cancel_order_unauthorized_permission_error(
        self, mock_has_permission, mock_get_doc
    ):
        mock_invoice = MagicMock()
        mock_invoice.name = "POS-INV-999"
        mock_invoice.branch = "Test Branch"
        mock_invoice.docstatus = 1
        mock_get_doc.return_value = mock_invoice
        mock_has_permission.return_value = False

        with self.assertRaises(frappe.PermissionError):
            cancel_order("POS-INV-999", "Unauthorized test")

        mock_invoice.cancel.assert_not_called()

    @patch("ury.ury.doctype.ury_order.ury_order.release_order_reservations")
    @patch("ury.ury.doctype.ury_order.ury_order.cancel_kot")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    def test_cancel_order_draft_uses_lifecycle_methods(
        self, mock_has_permission, mock_get_doc, mock_cancel_kot, mock_release
    ):
        mock_invoice = MagicMock()
        mock_invoice.name = "POS-INV-DRAFT"
        mock_invoice.branch = "Test Branch"
        mock_invoice.restaurant_table = None
        mock_invoice.docstatus = 0
        mock_get_doc.return_value = mock_invoice
        mock_has_permission.return_value = True

        cancel_order("POS-INV-DRAFT", "draft cancellation")

        mock_invoice.submit.assert_called_once()
        mock_invoice.cancel.assert_called_once()
        mock_invoice.db_set.assert_called_once_with("cancel_reason", "draft cancellation")

    @patch("ury.ury.doctype.ury_order.ury_order.frappe.cache")
    @patch("ury.ury.doctype.ury_order.ury_order.get_order_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.get_value")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.session")
    def test_sync_order_fake_cashier_waiter_new_invoice(self, mock_session, mock_get_doc, mock_get_value, mock_has_permission, mock_get_order_invoice, mock_cache):
        mock_get_value.return_value = ("Branch 1", "Room 1")
        # Setup new invoice
        mock_invoice = MagicMock()
        mock_invoice.name = None # New invoice
        mock_invoice.branch = "Test Branch"
        mock_invoice.restaurant_table = "Table 1"
        mock_invoice.invoice_printed = 0
        mock_invoice.items = []
        mock_invoice.waiter = None # Not set yet
        
        mock_get_order_invoice.return_value = mock_invoice
        
        mock_pos_profile = MagicMock()
        mock_pos_profile.custom_enable_multiple_cashier = 0
        mock_pos_profile.applicable_for_users = []
        mock_get_doc.return_value = mock_pos_profile
        
        mock_session.user = "newuser@example.com"
        
        with patch("ury.ury.doctype.ury_order.ury_order.frappe.db.sql") as mock_sql:
            try:
                sync_order(
                    items="[]",
                    cashier="fake_cashier",
                    owner="fake_owner",
                    mode_of_payment="Cash",
                    customer="Test Customer",
                    no_of_pax=2,
                    last_invoice=None,
                    waiter="fake_waiter",
                    pos_profile="Test Profile"
                )
            except Exception:
                pass
            
            # Waiter and cashier should be set to session user, ignoring "fake_waiter" and "fake_cashier"
            self.assertEqual(mock_invoice.cashier, "newuser@example.com")
            self.assertEqual(mock_invoice.waiter, "newuser@example.com")

    @patch("ury.ury.doctype.ury_order.ury_order.getBranch")
    @patch("ury.ury.doctype.ury_order.ury_order.reconcile_order_reservations")
    @patch("ury.ury.doctype.ury_order.ury_order.kot_execute")
    @patch("ury.ury.doctype.ury_order.ury_order.price_items_for_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.get_order_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.get_value")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.session")
    def test_sync_order_reconciles_reservations_for_delta(self, mock_session, mock_get_roles, mock_get_doc, mock_get_value, mock_has_permission, mock_get_order_invoice, mock_price_items, mock_kot_execute, mock_reconcile, mock_get_branch):
        events = []
        mock_invoice = MagicMock()
        mock_invoice.name = "POS-INV-001"
        mock_invoice.branch = "Test Branch"
        mock_invoice.company = "Company A"
        mock_invoice.restaurant_table = "Table 1"
        mock_invoice.invoice_printed = 0
        mock_invoice.invoice_created = 1
        previous_item = MagicMock(item_code="ITEM-1", item_name="Item 1", qty=1, name="INVITEM-1")
        # .get() is a separate mock, not derived from the attributes above --
        # it must know about item_code too, or sync_order's historic_codes
        # set (built via prev.get("item_code")) comes back empty and ITEM-1
        # is wrongly treated as a brand-new code instead of an existing one.
        previous_item.get.side_effect = lambda field, default=None: {
            "reservation_line_key": "INVITEM-1",
            "item_code": "ITEM-1",
        }.get(field, default)
        mock_invoice.items = [previous_item]
        mock_invoice.waiter = "existing_waiter"
        mock_invoice.creation = "2026-09-03 10:00:00"
        mock_invoice.selling_price_list = "Standard Selling"
        mock_invoice.save = MagicMock(side_effect=lambda: events.append("save"))
        mock_invoice.as_dict = MagicMock(return_value={"name": "POS-INV-001"})
        mock_reconcile.side_effect = lambda **kwargs: events.append("reconcile")

        mock_get_order_invoice.return_value = mock_invoice
        mock_price_items.return_value = [{"item_code": "ITEM-1", "qty": 3}]
        mock_get_doc.return_value = _make_pos_profile(
            transfer_role_permissions=("URY Manager",),
            role_allowed_for_billing=("URY Manager",),
            remove_items=1,
        )
        mock_get_roles.return_value = ["URY Manager"]
        mock_session.user = "manager@example.com"
        mock_has_permission.return_value = True
        mock_get_branch.return_value = "Test Branch"

        def get_value_side_effect(doctype, filters=None, fieldname=None, **kwargs):
            if doctype == "Branch":
                return _branch_settings(custom_active_menu="Menu A")
            if doctype == "URY Table" and fieldname == ["branch", "restaurant_room"]:
                return ("Test Branch", "Main Hall")
            if doctype == "URY Menu":
                return "Menu A"
            return "Test Customer"

        mock_get_value.side_effect = get_value_side_effect

        # _require_open_cashier_session() (a fail-closed POS-open check
        # sync_order() now runs before reservation) wasn't mocked here, so
        # it hit the real (empty) test DB and threw before this test's own
        # assertions ever ran. get_restaurant_and_menu_name() also calls the
        # top-level frappe.get_value() (distinct from frappe.db.get_value,
        # already mocked above) to unpack (branch, room) for
        # the table -- also unmocked, also hitting the real empty test DB.
        with patch("ury.ury.doctype.ury_order.ury_order.frappe.db.sql"), \
             patch("ury.ury.doctype.ury_order.ury_order.frappe.db.exists", return_value=True), \
             patch("ury.ury.doctype.ury_order.ury_order.frappe.get_value", return_value=("Test Branch", "Main Hall")):
            sync_order(
                items='[{"item": "ITEM-1", "qty": 3}]',
                cashier="fake_cashier",
                owner="fake_owner",
                mode_of_payment="Cash",
                customer="Test Customer",
                no_of_pax=2,
                last_invoice=None,
                waiter="fake_waiter",
                pos_profile="Test Profile",
                table="Table 1",
                invoice="POS-INV-001",
            )

        mock_reconcile.assert_called_once_with(
            order_ref="POS-INV-001",
            previous_items=[{
                "reservation_line_key": "INVITEM-1",
                "item_code": "ITEM-1",
                "item_name": "Item 1",
                "qty": 1,
                "comments": "",
            }],
            accepted_items=[{"item": "ITEM-1", "qty": 3}],
            branch="Test Branch",
            company="Company A",
            actor="manager@example.com",
        )
        self.assertEqual(events, ["reconcile", "save"])

    @patch("ury.ury.doctype.ury_order.ury_order.getBranch")
    @patch("ury.ury.doctype.ury_order.ury_order.get_branch_stock_policy")
    @patch("ury.ury.doctype.ury_order.ury_order.reconcile_order_reservations")
    @patch("ury.ury.doctype.ury_order.ury_order.kot_execute")
    @patch("ury.ury.doctype.ury_order.ury_order.price_items_for_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.get_order_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.get_value")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.session")
    def test_sync_order_skips_reconciliation_when_reservation_control_disabled(
        self, mock_session, mock_get_roles, mock_get_doc, mock_get_value, mock_has_permission,
        mock_get_order_invoice, mock_price_items, mock_kot_execute, mock_reconcile,
        mock_get_branch_stock_policy, mock_get_branch,
    ):
        # Tier 1 (or any branch with reservation_control_enabled=False):
        # reconcile_order_reservations() must not be called at all -- no
        # reservation row, no side effects.
        mock_get_branch_stock_policy.return_value = StockPolicy(False, False, False)

        mock_invoice = MagicMock()
        mock_invoice.name = "POS-INV-001"
        mock_invoice.branch = "Test Branch"
        mock_invoice.company = "Company A"
        mock_invoice.restaurant_table = "Table 1"
        mock_invoice.invoice_printed = 0
        mock_invoice.invoice_created = 1
        previous_item = MagicMock(item_code="ITEM-1", item_name="Item 1", qty=1, name="INVITEM-1")
        previous_item.get.side_effect = lambda field, default=None: {
            "reservation_line_key": "INVITEM-1",
        }.get(field, default)
        mock_invoice.items = [previous_item]
        mock_invoice.waiter = "existing_waiter"
        mock_invoice.creation = "2026-09-03 10:00:00"
        mock_invoice.selling_price_list = "Standard Selling"
        mock_invoice.save = MagicMock()
        mock_invoice.as_dict = MagicMock(return_value={"name": "POS-INV-001"})

        mock_get_order_invoice.return_value = mock_invoice
        mock_price_items.return_value = [{"item_code": "ITEM-1", "qty": 3}]
        mock_get_doc.return_value = _make_pos_profile(
            transfer_role_permissions=("URY Manager",),
            role_allowed_for_billing=("URY Manager",),
            remove_items=1,
        )
        mock_get_roles.return_value = ["URY Manager"]
        mock_session.user = "manager@example.com"
        mock_has_permission.return_value = True
        mock_get_branch.return_value = "Test Branch"

        def get_value_side_effect(doctype, filters=None, fieldname=None, **kwargs):
            if doctype == "Branch":
                return _branch_settings(custom_active_menu="Menu A")
            if doctype == "URY Table" and fieldname == ["branch", "restaurant_room"]:
                return ("Test Branch", "Main Hall")
            if doctype == "URY Menu":
                return "Menu A"
            return "Test Customer"

        mock_get_value.side_effect = get_value_side_effect

        with patch("ury.ury.doctype.ury_order.ury_order.frappe.db.sql"):
            sync_order(
                items='[{"item": "ITEM-1", "qty": 3}]',
                cashier="fake_cashier",
                owner="fake_owner",
                mode_of_payment="Cash",
                customer="Test Customer",
                no_of_pax=2,
                last_invoice=None,
                waiter="fake_waiter",
                pos_profile="Test Profile",
                table="Table 1",
                invoice="POS-INV-001",
            )

        mock_reconcile.assert_not_called()
        mock_invoice.save.assert_called_once()

    @patch("ury.ury.doctype.ury_order.ury_order.getBranch")
    @patch("ury.ury.doctype.ury_order.ury_order.get_branch_stock_policy")
    @patch("ury.ury.doctype.ury_order.ury_order.reconcile_order_reservations")
    @patch("ury.ury.doctype.ury_order.ury_order.kot_execute")
    @patch("ury.ury.doctype.ury_order.ury_order.price_items_for_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.get_order_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.get_value")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.session")
    def test_sync_order_skips_reconciliation_for_branch_with_no_policy_row(
        self, mock_session, mock_get_roles, mock_get_doc, mock_get_value, mock_has_permission,
        mock_get_order_invoice, mock_price_items, mock_kot_execute, mock_reconcile,
        mock_get_branch_stock_policy, mock_get_branch,
    ):
        # A branch with no `URY Branch Stock Policy` row at all resolves to
        # POLICY_ALL_OFF per T1's fail-closed design -- must behave
        # identically to the explicit-OFF case above.
        mock_get_branch_stock_policy.return_value = StockPolicy(False, False, False)

        mock_invoice = MagicMock()
        mock_invoice.name = "POS-INV-002"
        mock_invoice.branch = "Untouched Branch"
        mock_invoice.company = "Company A"
        mock_invoice.restaurant_table = "Table 1"
        mock_invoice.invoice_printed = 0
        mock_invoice.invoice_created = 1
        previous_item = MagicMock(item_code="ITEM-1", item_name="Item 1", qty=1, name="INVITEM-1")
        previous_item.get.side_effect = lambda field, default=None: {
            "reservation_line_key": "INVITEM-1",
        }.get(field, default)
        mock_invoice.items = [previous_item]
        mock_invoice.waiter = "existing_waiter"
        mock_invoice.creation = "2026-09-03 10:00:00"
        mock_invoice.selling_price_list = "Standard Selling"
        mock_invoice.save = MagicMock()
        mock_invoice.as_dict = MagicMock(return_value={"name": "POS-INV-002"})

        mock_get_order_invoice.return_value = mock_invoice
        mock_price_items.return_value = [{"item_code": "ITEM-1", "qty": 3}]
        mock_get_doc.return_value = _make_pos_profile(
            transfer_role_permissions=("URY Manager",),
            role_allowed_for_billing=("URY Manager",),
            remove_items=1,
        )
        mock_get_roles.return_value = ["URY Manager"]
        mock_session.user = "manager@example.com"
        mock_has_permission.return_value = True
        mock_get_branch.return_value = "Untouched Branch"

        def get_value_side_effect(doctype, filters=None, fieldname=None, **kwargs):
            if doctype == "Branch":
                return _branch_settings(custom_active_menu="Menu A")
            if doctype == "URY Table" and fieldname == ["branch", "restaurant_room"]:
                return ("Untouched Branch", "Main Hall")
            if doctype == "URY Menu":
                return "Menu A"
            return "Test Customer"

        mock_get_value.side_effect = get_value_side_effect

        with patch("ury.ury.doctype.ury_order.ury_order.frappe.db.sql"):
            sync_order(
                items='[{"item": "ITEM-1", "qty": 3}]',
                cashier="fake_cashier",
                owner="fake_owner",
                mode_of_payment="Cash",
                customer="Test Customer",
                no_of_pax=2,
                last_invoice=None,
                waiter="fake_waiter",
                pos_profile="Test Profile",
                table="Table 1",
                invoice="POS-INV-002",
            )

        mock_reconcile.assert_not_called()
        mock_invoice.save.assert_called_once()

    @patch("ury.ury.doctype.ury_order.ury_order.get_restaurant_and_menu_name")
    @patch("ury.ury.doctype.ury_order.ury_order._validate_sync_items_against_menu")
    @patch("ury.ury.doctype.ury_order.ury_order.getBranch")
    @patch("ury.ury.doctype.ury_order.ury_order.reconcile_order_reservations")
    @patch("ury.ury.doctype.ury_order.ury_order.kot_execute")
    @patch("ury.ury.doctype.ury_order.ury_order.price_items_for_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.get_order_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.get_value")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.session")
    def test_sync_order_kot_failure_raises_instead_of_swallowing(
        self,
        mock_session,
        mock_get_roles,
        mock_get_doc,
        mock_get_value,
        mock_has_permission,
        mock_get_order_invoice,
        mock_price_items,
        mock_kot_execute,
        mock_reconcile,
        mock_get_branch,
        mock_validate_menu,
        mock_get_restaurant_and_menu_name,
    ):
        mock_get_restaurant_and_menu_name.return_value = ("Test Branch", "Menu A", None)
        """A KOT/routing failure must abort sync_order loudly instead of being
        logged and swallowed -- otherwise a customer can be charged (invoice
        saved) while the kitchen never receives the item
        (sa-post-373-review-fixes Blocker 2)."""
        mock_invoice = MagicMock()
        mock_invoice.name = "POS-INV-001"
        mock_invoice.branch = "Test Branch"
        mock_invoice.company = "Company A"
        mock_invoice.restaurant_table = "Table 1"
        mock_invoice.invoice_printed = 0
        mock_invoice.invoice_created = 1
        mock_invoice.items = []
        mock_invoice.waiter = "existing_waiter"
        mock_invoice.creation = "2026-09-03 10:00:00"
        mock_invoice.selling_price_list = "Standard Selling"
        mock_invoice.save = MagicMock()
        mock_reconcile.return_value = None
        mock_kot_execute.side_effect = Exception("Routing error: ITEM-1 has no production unit configured")

        mock_get_order_invoice.return_value = mock_invoice
        mock_price_items.return_value = [{"item_code": "ITEM-1", "qty": 1}]
        mock_get_doc.return_value = _make_pos_profile(
            transfer_role_permissions=("URY Manager",),
            role_allowed_for_billing=("URY Manager",),
            remove_items=1,
        )
        mock_get_roles.return_value = ["URY Manager"]
        mock_session.user = "manager@example.com"
        mock_has_permission.return_value = True
        mock_get_branch.return_value = "Test Branch"

        def get_value_side_effect(doctype, filters=None, fieldname=None, **kwargs):
            # `**kwargs` absorbs `ignore=True` (and any other keyword) that
            # `frappe.db.exists()` now internally passes through to
            # `get_value()` on this frappe version -- without it, the mock's
            # positional-only signature raises TypeError before sync_order's
            # own logic ever runs, masking what this test is actually meant
            # to prove (see the same drift noted for other tests in this
            # file, sa-post-373-review-fixes verification).
            if doctype == "Branch":
                return _branch_settings(custom_active_menu="Menu A")
            if doctype == "URY Table" and fieldname == ["branch", "restaurant_room"]:
                return ("Test Branch", "Main Hall")
            if doctype == "URY Menu":
                return "Menu A"
            return "Test Customer"

        mock_get_value.side_effect = get_value_side_effect

        with patch("ury.ury.doctype.ury_order.ury_order.frappe.db.sql"), patch(
            "ury.ury.doctype.ury_order.ury_order.frappe.log_error"
        ):
            with self.assertRaises(Exception):
                sync_order(
                    items='[{"item": "ITEM-1", "qty": 1}]',
                    cashier="fake_cashier",
                    owner="fake_owner",
                    mode_of_payment="Cash",
                    customer="Test Customer",
                    no_of_pax=2,
                    last_invoice=None,
                    waiter="fake_waiter",
                    pos_profile="Test Profile",
                    table="Table 1",
                    invoice="POS-INV-001",
                )

        # The invoice save already happened (it precedes kot_execute); the
        # failure must still be raised, not swallowed into a log-only path.
        mock_invoice.save.assert_called_once()
        mock_kot_execute.assert_called_once()

    @patch("ury.ury.doctype.ury_order.ury_order.reconcile_order_reservations")
    @patch("ury.ury.doctype.ury_order.ury_order.kot_execute")
    @patch("ury.ury.doctype.ury_order.ury_order.price_items_for_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.get_order_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.get_value")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.session")
    def test_sync_order_reservation_failure_rolls_back_before_invoice_save(self, mock_session, mock_get_roles, mock_get_doc, mock_get_value, mock_has_permission, mock_get_order_invoice, mock_price_items, mock_kot_execute, mock_reconcile):
        existing_line = MagicMock(item_code="ITEM-1", item_name="Item One", qty=1)
        mock_invoice = MagicMock()
        mock_invoice.name = "POS-INV-002"
        mock_invoice.branch = "Test Branch"
        mock_invoice.company = "Company A"
        mock_invoice.restaurant_table = None
        mock_invoice.invoice_printed = 0
        mock_invoice.invoice_created = 1
        mock_invoice.items = [existing_line]
        mock_invoice.waiter = "manager@example.com"
        mock_invoice.selling_price_list = "Standard Selling"

        mock_get_order_invoice.return_value = mock_invoice
        mock_price_items.return_value = [{"item_code": "ITEM-1", "qty": 3}]
        mock_reconcile.side_effect = frappe.ValidationError("insufficient stock")
        mock_get_doc.return_value = _make_pos_profile(
            transfer_role_permissions=("URY Manager",),
            role_allowed_for_billing=("URY Manager",),
            remove_items=1,
        )
        mock_get_roles.return_value = ["URY Manager"]
        mock_session.user = "manager@example.com"
        mock_has_permission.return_value = True
        mock_get_value.side_effect = lambda doctype, *args, **kwargs: (
            _branch_settings(custom_active_menu="Menu A") if doctype == "Branch" else "Menu A"
        )

        # The menu check has its own tests; this one is about the reservation.
        with patch("ury.ury.doctype.ury_order.ury_order.frappe.db.sql"), patch(
            "ury.ury.doctype.ury_order.ury_order._validate_sync_items_against_menu"
        ):
            with self.assertRaisesRegex(frappe.ValidationError, "insufficient stock"):
                sync_order(
                    items='[{"item": "ITEM-1", "qty": 3}]',
                    cashier="fake_cashier",
                    owner="fake_owner",
                    mode_of_payment="Cash",
                    customer="Test Customer",
                    no_of_pax=2,
                    last_invoice=None,
                    waiter="fake_waiter",
                    pos_profile="Test Profile",
                )

        mock_invoice.save.assert_not_called()
        mock_kot_execute.assert_not_called()
        self.assertEqual(mock_invoice.items, [existing_line])

    @patch("ury.ury.doctype.ury_order.ury_order.get_menu_name", return_value="Menu A")
    @patch("ury.ury.doctype.ury_order.ury_order.get_branch_settings", return_value=_branch_settings())
    @patch("ury.ury.doctype.ury_order.ury_order.getBranch")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_value")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.new_doc")
    def test_resolve_or_create_pos_invoice_sets_branch_for_no_table_new_invoice(
        self, mock_new_doc, mock_get_value, mock_getBranch, mock_settings, mock_menu
    ):
        """Regression for the 'Order reservation scope is incomplete' bug:
        the no-table (Take Away/Delivery) path built a new invoice but never
        assigned invoice.branch, so downstream reconcile_order_reservations
        threw on the missing branch. See tracks/sa-nontable-production-gap.
        """
        mock_invoice = MagicMock()
        mock_invoice.restaurant_table = None
        mock_new_doc.return_value = mock_invoice
        mock_getBranch.return_value = "Test Branch"

        def get_value_side_effect(doctype, *args, **kwargs):
            # The no-table path's first frappe.get_value call looks up an
            # existing open invoice by name (invoiceNo=None here, so there
            # is none); a blanket return_value would make that lookup
            # truthy and send the code into the "existing invoice" branch,
            # which calls the real (unmocked) frappe.get_doc and blows up
            # against whatever data this bench happens to have.
            if doctype == "POS Invoice":
                return None
            return "Menu A"

        mock_get_value.side_effect = get_value_side_effect

        with patch("ury.ury.doctype.ury_order.ury_order.frappe.get_all", return_value=[]):
            invoice, invoice_name = _resolve_or_create_pos_invoice(
                table=None, invoiceNo=None, order_type="Take Away", is_payment=None
            )

        self.assertIsNone(invoice_name)
        self.assertEqual(invoice.branch, "Test Branch")

    def _resolve_no_table_new_invoice(self, settings, order_type="Take Away"):
        """Run the no-table new-invoice path with Branch settings mocked at the
        helper boundary (`get_branch_settings` as imported by ury_order)."""
        mock_invoice = MagicMock()
        mock_invoice.restaurant_table = None
        with patch("ury.ury.doctype.ury_order.ury_order.getBranch", return_value="Test Branch"), \
             patch("ury.ury.doctype.ury_order.ury_order.frappe.get_value", return_value=None), \
             patch("ury.ury.doctype.ury_order.ury_order.frappe.db.get_value", return_value=0), \
             patch("ury.ury.doctype.ury_order.ury_order.frappe.new_doc", return_value=mock_invoice), \
             patch("ury.ury.doctype.ury_order.ury_order.get_menu_name", return_value="Menu A"), \
             patch("ury.ury.doctype.ury_order.ury_order.get_branch_settings", return_value=settings):
            invoice, invoice_name = _resolve_or_create_pos_invoice(
                table=None, invoiceNo=None, order_type=order_type, is_payment=None
            )
        self.assertIsNone(invoice_name)
        return invoice

    def test_resolve_or_create_pos_invoice_sets_naming_series_for_no_table_new_invoice(self):
        """Regression for B01: a new non-dine-in (Take Away/Aggregator) POS
        Invoice must resolve `naming_series` from the Branch's
        `custom_invoice_series_prefix` the same way the dine-in (table) path
        does, instead of silently falling back to the POS Profile default.
        """
        invoice = self._resolve_no_table_new_invoice(
            _branch_settings(custom_invoice_series_prefix="TR-INV-")
        )
        self.assertEqual(invoice.naming_series, "TR-INV-")

    def test_resolve_or_create_pos_invoice_naming_series_none_when_unconfigured(self):
        """A branch with no `custom_invoice_series_prefix` configured must not
        crash order creation for the non-dine-in path -- naming_series is left
        as None (POS Profile default), no invented fallback.
        """
        invoice = self._resolve_no_table_new_invoice(_branch_settings())
        self.assertIsNone(invoice.naming_series)

    def test_resolve_or_create_pos_invoice_no_table_uses_branch_tax_template(self):
        invoice = self._resolve_no_table_new_invoice(
            _branch_settings(custom_default_tax_template="VAT 5% - T")
        )
        self.assertEqual(invoice.taxes_and_charges, "VAT 5% - T")

    def test_resolve_or_create_pos_invoice_no_table_aggregator_skips_tax_when_no_taxes(self):
        """Aggregator orders on a branch with `custom_no_taxes` = 1 keep no tax
        template (the template is only applied when custom_no_taxes == 0)."""
        mock_invoice = MagicMock()
        mock_invoice.restaurant_table = None
        mock_invoice.taxes_and_charges = None
        with patch("ury.ury.doctype.ury_order.ury_order.getBranch", return_value="Test Branch"), \
             patch("ury.ury.doctype.ury_order.ury_order.frappe.get_value", return_value=None), \
             patch("ury.ury.doctype.ury_order.ury_order.frappe.db.get_value", return_value=1), \
             patch("ury.ury.doctype.ury_order.ury_order.frappe.new_doc", return_value=mock_invoice), \
             patch("ury.ury.doctype.ury_order.ury_order.get_menu_name", return_value="Menu A"), \
             patch(
                 "ury.ury.doctype.ury_order.ury_order.get_branch_settings",
                 return_value=_branch_settings(custom_default_tax_template="VAT 5% - T"),
             ):
            invoice, _name = _resolve_or_create_pos_invoice(
                table=None, invoiceNo=None, order_type="Aggregators", is_payment=None
            )
        self.assertNotEqual(invoice.taxes_and_charges, "VAT 5% - T")

    def test_resolve_or_create_pos_invoice_table_path_uses_branch_settings(self):
        """Dine-in (table) path: naming series and tax template come from the
        Branch; menu from `get_restaurant_and_menu_name` (branch, menu, None)."""
        mock_invoice = MagicMock()
        mock_invoice.restaurant_table = "T1"
        with patch("ury.ury.doctype.ury_order.ury_order.frappe.get_all", return_value=[]), \
             patch("ury.ury.doctype.ury_order.ury_order.frappe.db.get_value", return_value=0), \
             patch("ury.ury.doctype.ury_order.ury_order.frappe.new_doc", return_value=mock_invoice), \
             patch(
                 "ury.ury.doctype.ury_order.ury_order.get_restaurant_and_menu_name",
                 return_value=("Test Branch", "Menu A", None),
             ), \
             patch(
                 "ury.ury.doctype.ury_order.ury_order.get_branch_settings",
                 return_value=_branch_settings(
                     custom_invoice_series_prefix="TR-INV-", custom_default_tax_template="VAT 5% - T"
                 ),
             ), \
             patch(
                 "ury.ury.api.table_reservation.get_completed_reservation_for_table", return_value=None
             ):
            invoice, invoice_name = _resolve_or_create_pos_invoice(
                table="T1", invoiceNo=None, order_type="Dine In", is_payment=None
            )
        self.assertIsNone(invoice_name)
        self.assertEqual(invoice.naming_series, "TR-INV-")
        self.assertEqual(invoice.taxes_and_charges, "VAT 5% - T")
        self.assertEqual(invoice.branch, "Test Branch")

    @patch("ury.ury.doctype.ury_order.ury_order.reconcile_order_reservations")
    @patch("ury.ury.doctype.ury_order.ury_order.kot_execute")
    @patch("ury.ury.doctype.ury_order.ury_order.price_items_for_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.get_order_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.get_value")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.session")
    def test_sync_order_allocates_new_invoice_ref_before_reservation(self, mock_session, mock_get_roles, mock_get_doc, mock_get_value, mock_get_order_invoice, mock_price_items, mock_kot_execute, mock_reconcile):
        events = []
        mock_invoice = MagicMock()
        mock_invoice.name = None
        mock_invoice.branch = "Test Branch"
        mock_invoice.company = "Company A"
        mock_invoice.restaurant_table = None
        mock_invoice.invoice_printed = 0
        mock_invoice.invoice_created = 1
        mock_invoice.items = []
        mock_invoice.waiter = None
        mock_invoice.selling_price_list = "Standard Selling"
        mock_invoice.order_type = "Take Away"
        mock_invoice.set_new_name = MagicMock(side_effect=lambda: setattr(mock_invoice, "name", "POS-INV-NEW"))
        mock_invoice.save = MagicMock(side_effect=lambda: events.append("save"))
        mock_invoice.as_dict = MagicMock(return_value={"name": "POS-INV-NEW"})
        mock_reconcile.side_effect = lambda **kwargs: events.append(("reconcile", kwargs["order_ref"]))

        mock_get_order_invoice.return_value = mock_invoice
        mock_price_items.return_value = [{"item_code": "ITEM-1", "qty": 1}]
        mock_get_doc.return_value = _make_pos_profile(
            transfer_role_permissions=("URY Manager",),
            role_allowed_for_billing=("URY Manager",),
            remove_items=1,
        )
        mock_get_roles.return_value = ["URY Manager"]
        mock_session.user = "manager@example.com"
        # A single blanket return_value would also answer the new-items-on-
        # menu check's Item.disabled lookup truthily (since "Menu A" is a
        # non-empty string), wrongly throwing "Item ITEM-1 is disabled".
        mock_get_value.side_effect = lambda doctype, *args, **kwargs: (
            _branch_settings(custom_active_menu="Menu A") if doctype == "Branch"
            else 0 if doctype == "Item" else "Menu A"
        )

        # _require_open_cashier_session() (fail-closed POS-open check) and the
        # new-items-on-menu validation are both real checks sync_order() now
        # runs before reservation -- neither was mocked here, so they hit the
        # real (empty) test DB and threw before this test's own assertions
        # ever ran. Mock both open: a real open POS session, and ITEM-1
        # available on the menu.
        with patch("ury.ury.doctype.ury_order.ury_order.frappe.db.sql"), \
             patch("ury.ury.doctype.ury_order.ury_order.frappe.db.exists", return_value=True), \
             patch("ury.ury.doctype.ury_order.ury_order.frappe.get_all", return_value=[frappe._dict(item="ITEM-1")]):
            sync_order(
                items='[{"item": "ITEM-1", "qty": 1}]',
                cashier="fake_cashier",
                owner="fake_owner",
                mode_of_payment="Cash",
                customer="Test Customer",
                no_of_pax=2,
                last_invoice=None,
                waiter="fake_waiter",
                pos_profile="Test Profile",
                order_type="Take Away",
            )

        mock_invoice.set_new_name.assert_called_once()
        mock_reconcile.assert_called_once()
        self.assertEqual(events, [("reconcile", "POS-INV-NEW"), "save"])


def _role_rows(*roles):
    """Build fake POS Profile Table MultiSelect ("Role Permitted") rows."""
    return [SimpleNamespace(role=r) for r in roles]


def _make_pos_profile(
    transfer_role_permissions=(),
    role_allowed_for_table_transfer=(),
    role_allowed_for_billing=(),
    role_restricted_for_table_order=(),
    remove_items=0,
    show_image=0,
    custom_enable_kot_reprint=0,
    custom_enable_multiple_cashier=0,
    name="Test POS Profile",
):
    profile = MagicMock()
    profile.name = name
    profile.transfer_role_permissions = _role_rows(*transfer_role_permissions)
    profile.role_allowed_for_table_transfer = _role_rows(*role_allowed_for_table_transfer)
    # Production code reads the table-transfer list via .get() so profiles
    # that have not migrated yet do not raise; route that key to the rows.
    default_get = profile.get

    def _get(key, *args):
        if key == "role_allowed_for_table_transfer":
            return profile.role_allowed_for_table_transfer
        return default_get(key, *args)

    profile.get = MagicMock(side_effect=_get)
    profile.role_allowed_for_billing = _role_rows(*role_allowed_for_billing)
    profile.role_restricted_for_table_order = _role_rows(*role_restricted_for_table_order)
    profile.remove_items = remove_items
    profile.show_image = show_image
    profile.custom_enable_kot_reprint = custom_enable_kot_reprint
    profile.custom_enable_multiple_cashier = custom_enable_multiple_cashier
    return profile


class TestPriceItemsForInvoicePhase1(unittest.TestCase):
    """Phase 1 regression: price_items_for_invoice() must return the same
    dict shape sync_order() used to build inline, and sync_order() must
    delegate to it rather than re-deriving prices itself."""

    @patch("ury.ury.doctype.ury_order.ury_order._department_warehouse_for_item", return_value=None)
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_all")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.get_list")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.get_value")
    def test_price_items_for_invoice_shape(self, mock_get_value, mock_get_list, mock_get_all, _mock_wh):
        def get_value_side_effect(doctype, filters, fieldname=None, **kwargs):
            if doctype == "POS Profile":
                return "Cost Center A"
            return None

        mock_get_value.side_effect = get_value_side_effect
        mock_get_all.return_value = [frappe._dict(item="Biryani", course="Starters")]
        mock_get_list.return_value = [frappe._dict(item_code="Biryani", price_list_rate=150)]

        items = [{"item": "Biryani", "item_name": "Biryani", "qty": 2, "comment": "less spicy", "reservation_line_key": "ref:Biryani:POS-1"}]
        result = price_items_for_invoice(items, "Standard Selling", "Test Profile", "Branch A", "Menu A")

        self.assertEqual(len(result), 1)
        row = result[0]
        self.assertEqual(row["item_code"], "Biryani")
        self.assertEqual(row["qty"], 2)
        self.assertEqual(row["comment"], "less spicy")
        self.assertEqual(row["rate"], 150)
        self.assertEqual(row["price_list_rate"], 150)
        self.assertEqual(row["base_price_list_rate"], 150)
        self.assertEqual(row["custom_course"], "Starters")
        self.assertEqual(row["cost_center"], "Cost Center A")
        self.assertEqual(row["reservation_line_key"], "ref:Biryani:POS-1")

    @patch("ury.ury.doctype.ury_order.ury_order._department_warehouse_for_item", return_value=None)
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_all")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.get_list")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.get_value")
    def test_price_items_for_invoice_reads_all_lines_at_once(self, mock_get_value, mock_get_list, mock_get_all, _mock_wh):
        mock_get_value.return_value = "Cost Center A"
        mock_get_all.return_value = [
            frappe._dict(item="Biryani", course="Mains"),
            frappe._dict(item="Biryani", course="Ignored second row"),
        ]
        mock_get_list.return_value = [
            frappe._dict(item_code="Tea", price_list_rate=20),
            frappe._dict(item_code="Biryani", price_list_rate=150),
            frappe._dict(item_code="Biryani", price_list_rate=999),
        ]

        items = [
            {"item": "Biryani", "item_name": "Biryani", "qty": 1},
            {"item": "Tea", "item_name": "Tea", "qty": 2},
            {"item": "Biryani", "item_name": "Biryani", "qty": 3},
        ]
        result = price_items_for_invoice(items, "Standard Selling", "Test Profile", "Branch A", "Menu A")

        self.assertEqual([row["rate"] for row in result], [150, 20, 150])
        self.assertEqual(result[0]["custom_course"], "Mains")
        self.assertNotIn("custom_course", result[1])
        self.assertEqual(mock_get_all.call_count, 1)
        self.assertEqual(mock_get_list.call_count, 1)
        self.assertEqual(mock_get_list.call_args.kwargs["filters"]["item_code"], ["in", ["Biryani", "Tea"]])
        cost_center_reads = [c for c in mock_get_value.call_args_list if c.args[0] == "POS Profile"]
        self.assertEqual(len(cost_center_reads), 1)

    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_all", return_value=[])
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.get_list")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.get_value")
    def test_price_items_for_invoice_throws_on_missing_price(self, mock_get_value, mock_get_list, _mock_get_all):
        mock_get_value.return_value = None
        mock_get_list.return_value = []

        with self.assertRaises(frappe.ValidationError):
            price_items_for_invoice(
                [{"item": "Biryani", "item_name": "Biryani", "qty": 1}],
                "Standard Selling", "Test Profile", "Branch A", "Menu A",
            )

    @patch("ury.ury.doctype.ury_order.ury_order.reconcile_order_reservations")
    @patch("ury.ury.doctype.ury_order.ury_order.kot_execute")
    @patch("ury.ury.doctype.ury_order.ury_order.get_order_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.price_items_for_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.get_value")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.session")
    def test_sync_order_delegates_pricing(
        self, mock_session, mock_get_roles, mock_get_doc, mock_get_value, mock_has_permission,
        mock_price_items, mock_get_order_invoice, mock_kot_execute, mock_reconcile,
    ):
        mock_invoice = MagicMock()
        mock_invoice.name = "POS-INV-002"
        mock_invoice.branch = "Test Branch"
        mock_invoice.restaurant_table = None
        mock_invoice.invoice_printed = 0
        mock_invoice.invoice_created = 1
        mock_invoice.items = []
        mock_invoice.waiter = "existing_waiter"
        mock_invoice.selling_price_list = "Standard Selling"
        mock_get_order_invoice.return_value = mock_invoice

        # billing_user must resolve True, or sync_order's early "Table
        # occupied" guard returns before ever reaching the pricing section.
        mock_get_roles.return_value = ["URY Cashier"]
        billing_role = MagicMock()
        billing_role.role = "URY Cashier"
        mock_pos_profile = MagicMock()
        mock_pos_profile.custom_enable_multiple_cashier = 0
        mock_pos_profile.applicable_for_users = []
        mock_pos_profile.role_allowed_for_billing = [billing_role]
        mock_get_doc.return_value = mock_pos_profile

        mock_session.user = "authorized@example.com"
        mock_has_permission.return_value = True
        # An unconfigured mock_get_value would return a truthy auto-generated
        # MagicMock for every frappe.db.get_value call -- including the new-
        # items-on-menu check's Item.disabled lookup, wrongly throwing "Item
        # Biryani is disabled". Restaurant/menu-name lookups just need a
        # truthy value; the disabled check specifically needs a falsy one.
        mock_get_value.side_effect = lambda doctype, *args, **kwargs: (
            _branch_settings(custom_active_menu="Menu A") if doctype == "Branch"
            else 0 if doctype == "Item" else "Menu A"
        )

        priced = [{"item_code": "Biryani", "item_name": "Biryani", "qty": 1, "comment": None,
                   "rate": 150, "price_list_rate": 150, "base_price_list_rate": 150, "cost_center": "CC-1"}]
        mock_price_items.return_value = priced
        mock_reconcile.return_value = {"status": "ok"}

        # _require_open_cashier_session() and the new-items-on-menu check
        # both run before pricing -- neither was mocked here, so they hit
        # the real (empty) test DB and threw before pricing was ever reached.
        with patch("ury.ury.doctype.ury_order.ury_order.frappe.db.sql"), \
             patch("ury.ury.doctype.ury_order.ury_order.frappe.db.exists", return_value=True), \
             patch("ury.ury.doctype.ury_order.ury_order.frappe.get_all", return_value=[frappe._dict(item="Biryani")]):
            sync_order(
                items=[{"item": "Biryani", "qty": 1}],
                cashier="fake_cashier", owner="fake_owner", mode_of_payment="Cash",
                customer="Test Customer", no_of_pax=2, last_invoice=None,
                waiter="fake_waiter", pos_profile="Test Profile",
            )

        mock_price_items.assert_called_once()
        appended_items = [
            call.args[1]
            for call in mock_invoice.append.call_args_list
            if call.args and call.args[0] == "items"
        ]
        self.assertEqual(appended_items, priced)


class TestGetTableOrderContext(FrappeTestCase):
    """Covers the ownership/permission matrix documented in PHASE0_PERMISSION_MATRIX.md:
    free table, own order, another Captain's order (with/without elevated access),
    Cashier access, and cross-branch denial."""

    def _table_doc(self, branch="Test Branch", room="Main Hall"):
        table_doc = MagicMock()
        table_doc.name = "T1"
        table_doc.branch = branch
        table_doc.restaurant_room = room
        table_doc.as_dict.return_value = {"name": "T1", "branch": branch}
        return table_doc

    def _invoice_doc(self, waiter, invoice_printed=0, pos_profile="Test POS Profile", branch="Test Branch"):
        invoice = MagicMock()
        invoice.name = "POS-INV-100"
        invoice.waiter = waiter
        invoice.invoice_printed = invoice_printed
        invoice.pos_profile = pos_profile
        invoice.branch = branch
        invoice.as_dict.return_value = {
            "name": "POS-INV-100",
            "waiter": waiter,
            "invoice_printed": invoice_printed,
            "branch": branch,
        }
        return invoice

    def _run(
        self,
        session_user,
        table_doc,
        invoice_doc,
        pos_profile,
        user_branch="Test Branch",
        user_roles=None,
        assigned_room="Main Hall",
    ):
        def get_doc_side_effect(doctype, name=None):
            if doctype == "URY Table":
                return table_doc
            if doctype == "POS Invoice":
                return invoice_doc
            if doctype == "POS Profile":
                return pos_profile
            raise AssertionError(f"Unexpected frappe.get_doc({doctype!r}, {name!r})")

        invoices = [SimpleNamespace(name=invoice_doc.name)] if invoice_doc else []

        with patch(
            "ury.ury.doctype.ury_order.ury_order.getBranch", return_value=user_branch
        ), patch(
            "ury.ury.doctype.ury_order.ury_order.frappe.get_doc",
            side_effect=get_doc_side_effect,
        ), patch(
            "ury.ury.doctype.ury_order.ury_order.frappe.has_permission",
            return_value=True,
        ), patch(
            "ury.ury.doctype.ury_order.ury_order.frappe.get_all",
            return_value=invoices,
        ), patch(
            "ury.ury.doctype.ury_order.ury_order.frappe.get_roles",
            return_value=list(user_roles or []),
        ), patch(
            "ury.ury.doctype.ury_order.ury_order.frappe.db.exists",
            return_value=pos_profile.name if pos_profile else None,
        ), patch(
            "ury.ury.doctype.ury_order.ury_order.frappe.db.sql",
            return_value=[],
        ), patch(
            "ury.ury.doctype.ury_order.ury_order.frappe.session",
            SimpleNamespace(user=session_user),
        ), patch(
            # get_table_order_context's room-scoping check (added to match
            # _enforce_order_access's existing room gate) calls getRoom()
            # for real if unmocked — defaults to the same room as
            # _table_doc()'s default so is-mine/own-order tests aren't
            # incidentally denied by a room mismatch they aren't testing.
            # Pass assigned_room=None to simulate a branch-level (not
            # room-specific) assignment, or a different room name to
            # exercise the room-mismatch denial path.
            "ury.ury.doctype.ury_order.ury_order.getRoom",
            return_value=[{"name": assigned_room, "branch": user_branch}],
        ):
            return get_table_order_context("T1")

    def test_reprint_kot_follows_profile_switch(self):
        table_doc = self._table_doc()
        invoice_doc = self._invoice_doc(waiter="captain@example.com")

        enabled = self._run(
            session_user="captain@example.com",
            table_doc=table_doc,
            invoice_doc=invoice_doc,
            pos_profile=_make_pos_profile(custom_enable_kot_reprint=1),
            user_roles=["URY Captain"],
        )
        self.assertTrue(enabled["permissions"]["reprint_kot"])

        disabled = self._run(
            session_user="captain@example.com",
            table_doc=table_doc,
            invoice_doc=invoice_doc,
            pos_profile=_make_pos_profile(custom_enable_kot_reprint=0),
            user_roles=["URY Captain"],
        )
        self.assertFalse(disabled["permissions"]["reprint_kot"])

    def test_reprint_kot_allowed_for_billing_user_on_other_captains_order(self):
        result = self._run(
            session_user="cashier@example.com",
            table_doc=self._table_doc(),
            invoice_doc=self._invoice_doc(waiter="captain_b@example.com"),
            pos_profile=_make_pos_profile(role_allowed_for_billing=["URY Cashier"], custom_enable_kot_reprint=1),
            user_roles=["URY Cashier"],
        )
        self.assertTrue(result["permissions"]["reprint_kot"])

    def test_reprint_kot_denied_for_other_captains_order_even_when_available(self):
        result = self._run(
            session_user="captain_a@example.com",
            table_doc=self._table_doc(),
            invoice_doc=self._invoice_doc(waiter="captain_b@example.com"),
            pos_profile=_make_pos_profile(custom_enable_kot_reprint=1),
            user_roles=["URY Captain"],
        )
        self.assertFalse(result["permissions"]["reprint_kot"])

    def test_free_table_no_order(self):
        """A free table has no owner to protect: view/modify default open."""
        table_doc = self._table_doc()
        pos_profile = _make_pos_profile()

        result = self._run(
            session_user="captain@example.com",
            table_doc=table_doc,
            invoice_doc=None,
            pos_profile=pos_profile,
            user_roles=["URY Captain"],
        )

        self.assertIsNone(result["order"])
        self.assertIsNone(result["assignment"])
        self.assertTrue(result["permissions"]["view"])
        self.assertTrue(result["permissions"]["modify"])

    def test_own_order_is_mine(self):
        table_doc = self._table_doc()
        invoice_doc = self._invoice_doc(waiter="captain@example.com")
        pos_profile = _make_pos_profile(remove_items=1)

        result = self._run(
            session_user="captain@example.com",
            table_doc=table_doc,
            invoice_doc=invoice_doc,
            pos_profile=pos_profile,
            user_roles=["URY Captain"],
        )

        self.assertTrue(result["assignment"]["is_mine"])
        self.assertTrue(result["permissions"]["view"])
        self.assertTrue(result["permissions"]["modify"])
        self.assertTrue(result["permissions"]["reduce_items"])
        self.assertTrue(result["permissions"]["remove_items"])
        # No submit/cancel DocType permission and not a billing user.
        self.assertFalse(result["permissions"]["settle"])
        self.assertFalse(result["permissions"]["cancel"])

    def test_captain_may_reduce_and_remove_sent_items_without_profile_flag(self):
        """remove_items=0 does not withhold reduce/remove from a captain."""
        result = self._run(
            session_user="captain@example.com",
            table_doc=self._table_doc(),
            invoice_doc=self._invoice_doc(waiter="captain@example.com"),
            pos_profile=_make_pos_profile(remove_items=0, role_allowed_for_billing=("URY Cashier",)),
            user_roles=["URY Captain"],
        )
        self.assertTrue(result["permissions"]["modify"])
        self.assertTrue(result["permissions"]["reduce_items"])
        self.assertTrue(result["permissions"]["remove_items"])

    def test_cashier_cannot_reduce_or_remove_sent_items_without_profile_flag(self):
        """A billing user (cashier) needs remove_items to reduce or remove."""
        result = self._run(
            session_user="cashier@example.com",
            table_doc=self._table_doc(),
            invoice_doc=self._invoice_doc(waiter="captain@example.com"),
            pos_profile=_make_pos_profile(remove_items=0, role_allowed_for_billing=("URY Cashier",)),
            user_roles=["URY Cashier"],
        )
        self.assertTrue(result["permissions"]["modify"])
        self.assertFalse(result["permissions"]["reduce_items"])
        self.assertFalse(result["permissions"]["remove_items"])

    def test_cashier_may_reduce_and_remove_with_profile_flag(self):
        result = self._run(
            session_user="cashier@example.com",
            table_doc=self._table_doc(),
            invoice_doc=self._invoice_doc(waiter="captain@example.com"),
            pos_profile=_make_pos_profile(remove_items=1, role_allowed_for_billing=("URY Cashier",)),
            user_roles=["URY Cashier"],
        )
        self.assertTrue(result["permissions"]["reduce_items"])
        self.assertTrue(result["permissions"]["remove_items"])

    def test_other_captains_order_without_elevated_access_denied(self):
        """Captain A viewing Captain B's table with no transfer/billing access:
        every permission must be false (the ported V1 ownership check)."""
        table_doc = self._table_doc()
        invoice_doc = self._invoice_doc(waiter="captain_b@example.com")
        pos_profile = _make_pos_profile(
            remove_items=1, custom_enable_kot_reprint=1
        )

        result = self._run(
            session_user="captain_a@example.com",
            table_doc=table_doc,
            invoice_doc=invoice_doc,
            pos_profile=pos_profile,
            user_roles=["URY Captain"],
        )

        self.assertFalse(result["assignment"]["is_mine"])
        for key, value in result["permissions"].items():
            self.assertFalse(value, f"expected permissions.{key} to be False")

    def test_other_captains_order_with_elevated_access_allowed(self):
        """Captain with transfer_role_permissions can view/modify another
        Captain's table (elevated access)."""
        table_doc = self._table_doc()
        invoice_doc = self._invoice_doc(waiter="captain_b@example.com")
        pos_profile = _make_pos_profile(
            transfer_role_permissions=["URY Manager"],
            remove_items=1,
        )

        result = self._run(
            session_user="manager@example.com",
            table_doc=table_doc,
            invoice_doc=invoice_doc,
            pos_profile=pos_profile,
            user_roles=["URY Manager"],
        )

        self.assertFalse(result["assignment"]["is_mine"])
        self.assertTrue(result["permissions"]["view"])
        self.assertTrue(result["permissions"]["modify"])
        # Captain-transfer roles no longer grant table transfer.
        self.assertFalse(result["permissions"]["transfer_table"])

    def test_transfer_table_follows_table_transfer_roles(self):
        """permissions.transfer_table comes from role_allowed_for_table_transfer."""
        table_doc = self._table_doc()
        invoice_doc = self._invoice_doc(waiter="manager@example.com")
        pos_profile = _make_pos_profile(role_allowed_for_table_transfer=["URY Manager"])

        result = self._run(
            session_user="manager@example.com",
            table_doc=table_doc,
            invoice_doc=invoice_doc,
            pos_profile=pos_profile,
            user_roles=["URY Manager"],
        )

        self.assertTrue(result["permissions"]["modify"])
        self.assertTrue(result["permissions"]["transfer_table"])
        self.assertFalse(result["permissions"]["transfer_captain"])

    def test_cashier_can_access_any_table(self):
        table_doc = self._table_doc()
        invoice_doc = self._invoice_doc(waiter="captain_b@example.com")
        pos_profile = _make_pos_profile(role_allowed_for_billing=["URY Cashier"])

        result = self._run(
            session_user="cashier@example.com",
            table_doc=table_doc,
            invoice_doc=invoice_doc,
            pos_profile=pos_profile,
            user_roles=["URY Cashier"],
        )

        self.assertFalse(result["assignment"]["is_mine"])
        self.assertTrue(result["permissions"]["view"])
        self.assertTrue(result["permissions"]["modify"])
        # settle/cancel additionally require real submit/cancel DocType
        # permission, which is mocked True here to isolate the billing gate.
        self.assertTrue(result["permissions"]["settle"])
        self.assertTrue(result["permissions"]["cancel"])

    def test_cross_branch_table_denied(self):
        """A table outside the session user's active branch must be denied
        outright, matching get_order_invoice's branch check."""
        table_doc = self._table_doc(branch="Other Branch")
        pos_profile = _make_pos_profile()

        result = self._run(
            session_user="captain@example.com",
            table_doc=table_doc,
            invoice_doc=None,
            pos_profile=pos_profile,
            user_branch="Test Branch",
            user_roles=["URY Captain"],
        )

        self.assertIsNone(result["order"])
        self.assertIsNone(result["assignment"])
        for key, value in result["permissions"].items():
            self.assertFalse(value, f"expected permissions.{key} to be False")


class TestGetCaptainContext(FrappeTestCase):
    @patch(
        "ury.ury.doctype.ury_order.ury_order.get_default_customer_config",
        return_value={},
    )
    @patch("ury.ury.doctype.ury_order.ury_order.posOpening")
    @patch("ury.ury.doctype.ury_order.ury_order.getRoom")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.exists")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    @patch("ury.ury.doctype.ury_order.ury_order.getBranch")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.session")
    def test_get_captain_context_shape(
        self,
        mock_session,
        mock_getBranch,
        mock_get_roles,
        mock_get_doc,
        mock_db_exists,
        mock_getRoom,
        mock_posOpening,
        _mock_default_customer_config,
    ):
        mock_session.user = "captain@example.com"
        mock_getBranch.return_value = "Test Branch"
        mock_get_roles.return_value = ["URY Captain"]
        mock_getRoom.return_value = [{"name": "Main Hall", "branch": "Test Branch"}]
        mock_db_exists.return_value = "Test POS Profile"
        mock_posOpening.return_value = 0  # POS is open

        pos_profile = _make_pos_profile(
            role_restricted_for_table_order=["URY Cashier"],
        )
        mock_get_doc.return_value = pos_profile

        result = get_captain_context()

        self.assertEqual(result["user"], "captain@example.com")
        self.assertEqual(result["branch"], "Test Branch")
        self.assertEqual(result["rooms"], [{"name": "Main Hall", "branch": "Test Branch"}])
        self.assertFalse(result["role_restricted_for_table_order"])
        self.assertFalse(result["pos_profile"]["role_allowed_for_table_transfer"])
        self.assertEqual(result["opening_state"], {"pos_open": True})
        self.assertIn("pos_profile", result)
        self.assertEqual(result["pos_profile"]["name"], "Test POS Profile")


class TestSyncOrderHardening(FrappeTestCase):
    """Phase 3: additional server-side authorization added to sync_order()
    on top of the pre-existing billing-role/write-permission/stale-write
    checks — ownership, billed-state, role-restricted Dine-In, table
    branch/room, and item reduction/removal."""

    @patch("ury.ury.doctype.ury_order.ury_order.get_order_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.session")
    def test_denies_other_captains_order(
        self, mock_session, mock_get_roles, mock_get_doc, mock_has_permission, mock_get_order_invoice
    ):
        mock_invoice = MagicMock()
        mock_invoice.name = "POS-INV-001"
        mock_invoice.waiter = "captain_b@example.com"
        mock_invoice.invoice_printed = 0
        mock_get_order_invoice.return_value = mock_invoice

        mock_pos_profile = _make_pos_profile()  # no elevated/billing roles configured
        mock_get_doc.return_value = mock_pos_profile

        mock_get_roles.return_value = ["URY Captain"]
        mock_session.user = "captain_a@example.com"
        mock_has_permission.return_value = True

        with self.assertRaises(frappe.PermissionError) as context:
            sync_order(
                items="[]",
                cashier="fake_cashier",
                owner="fake_owner",
                mode_of_payment="Cash",
                customer="Test Customer",
                no_of_pax=2,
                last_invoice=None,
                waiter="fake_waiter",
                pos_profile="Test Profile",
            )
        self.assertIn("Not permitted to modify this order", str(context.exception))

    @patch("ury.ury.doctype.ury_order.ury_order.get_order_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.session")
    def test_denies_modification_of_billed_invoice_for_non_billing_user(
        self, mock_session, mock_get_roles, mock_get_doc, mock_has_permission, mock_get_order_invoice
    ):
        mock_invoice = MagicMock()
        mock_invoice.name = "POS-INV-001"
        mock_invoice.waiter = "captain_a@example.com"  # is_mine True
        mock_invoice.invoice_printed = 1  # already billed/printed
        mock_get_order_invoice.return_value = mock_invoice

        mock_pos_profile = _make_pos_profile()  # not a billing user
        mock_get_doc.return_value = mock_pos_profile

        mock_get_roles.return_value = ["URY Captain"]
        mock_session.user = "captain_a@example.com"
        mock_has_permission.return_value = True

        with self.assertRaises(frappe.PermissionError) as context:
            sync_order(
                items="[]",
                cashier="fake_cashier",
                owner="fake_owner",
                mode_of_payment="Cash",
                customer="Test Customer",
                no_of_pax=2,
                last_invoice=None,
                waiter="fake_waiter",
                pos_profile="Test Profile",
            )
        self.assertIn("already been billed", str(context.exception))

    @patch("ury.ury.doctype.ury_order.ury_order.get_order_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.session")
    def test_denies_dine_in_for_table_order_restricted_role(
        self, mock_session, mock_get_roles, mock_get_doc, mock_has_permission, mock_get_order_invoice
    ):
        mock_invoice = MagicMock()
        mock_invoice.name = None  # new order, no ownership issue
        mock_invoice.waiter = None
        mock_invoice.invoice_printed = 0
        mock_get_order_invoice.return_value = mock_invoice

        mock_pos_profile = _make_pos_profile(
            role_restricted_for_table_order=["URY Captain"]
        )
        mock_get_doc.return_value = mock_pos_profile

        mock_get_roles.return_value = ["URY Captain"]
        mock_session.user = "restricted_captain@example.com"
        mock_has_permission.return_value = True

        with self.assertRaises(frappe.PermissionError) as context:
            sync_order(
                items="[]",
                cashier="fake_cashier",
                owner="fake_owner",
                mode_of_payment="Cash",
                customer="Test Customer",
                no_of_pax=2,
                last_invoice=None,
                waiter="fake_waiter",
                pos_profile="Test Profile",
                order_type="Dine In",
            )
        self.assertIn("not permitted to take Dine In table orders", str(context.exception))

    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.get_value", return_value=0)
    @patch("ury.ury.doctype.ury_order.ury_order._resolve_order_type_change", return_value=None)
    @patch("ury.ury.doctype.ury_order.ury_order.get_order_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.session")
    def test_restricted_role_may_modify_existing_dine_in_order(
        self, mock_session, mock_get_roles, mock_get_doc, mock_has_permission, mock_get_order_invoice, _mock_resolve, _mock_db_get_value
    ):
        """A restricted role is blocked from opening a Dine In order but may
        add items to an existing one: sync_order must get past the role check
        (it then stops at the Customer lookup, which we make raise)."""

        class PastRoleCheck(Exception):
            pass

        mock_invoice = MagicMock()
        mock_invoice.name = "POS-INV-1"
        mock_invoice.waiter = "cashier@example.com"
        mock_invoice.invoice_printed = 0
        mock_invoice.order_type = "Dine In"
        mock_invoice.modified = "2026-12-10 10:00:00"
        mock_get_order_invoice.return_value = mock_invoice

        mock_pos_profile = _make_pos_profile(role_restricted_for_table_order=["URY Cashier"])

        def get_doc_side_effect(doctype, name=None, *args, **kwargs):
            if doctype == "Customer":
                raise PastRoleCheck()
            return mock_pos_profile

        mock_get_doc.side_effect = get_doc_side_effect
        mock_get_roles.return_value = ["URY Cashier"]
        mock_session.user = "cashier@example.com"
        mock_has_permission.return_value = True

        with self.assertRaises(PastRoleCheck):
            sync_order(
                items="[]",
                cashier="fake_cashier",
                owner="fake_owner",
                mode_of_payment="Cash",
                customer="Test Customer",
                no_of_pax=2,
                last_invoice="POS-INV-1",
                waiter="fake_waiter",
                pos_profile="Test Profile",
                order_type="Dine In",
                invoice="POS-INV-1",
                last_modified_time="2026-12-10 10:00:00",
            )

    @patch("ury.ury.doctype.ury_order.ury_order.get_order_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.get_value")
    @patch("ury.ury.doctype.ury_order.ury_order.getBranch")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.session")
    def test_denies_table_outside_active_branch(
        self,
        mock_session,
        mock_get_roles,
        mock_get_doc,
        mock_getBranch,
        mock_db_get_value,
        mock_has_permission,
        mock_get_order_invoice,
    ):
        mock_invoice = MagicMock()
        mock_invoice.name = None  # skip ownership block, isolate the table/branch check
        mock_get_order_invoice.return_value = mock_invoice

        mock_pos_profile = _make_pos_profile()
        mock_get_doc.return_value = mock_pos_profile

        mock_get_roles.return_value = ["URY Captain"]
        mock_session.user = "captain@example.com"
        mock_has_permission.return_value = True
        mock_getBranch.return_value = "Test Branch"
        mock_db_get_value.return_value = ("Other Branch", "Main Hall")

        with self.assertRaises(frappe.PermissionError) as context:
            sync_order(
                items="[]",
                cashier="fake_cashier",
                owner="fake_owner",
                mode_of_payment="Cash",
                customer="Test Customer",
                no_of_pax=2,
                last_invoice=None,
                waiter="fake_waiter",
                pos_profile="Test Profile",
                table="T1",
            )
        self.assertIn("outside your active branch", str(context.exception))

    @patch("ury.ury.doctype.ury_order.ury_order.get_order_invoice")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.get_value")
    @patch("ury.ury.doctype.ury_order.ury_order.getRoom")
    @patch("ury.ury.doctype.ury_order.ury_order.getBranch")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.session")
    def test_denies_table_outside_assigned_room(
        self,
        mock_session,
        mock_get_roles,
        mock_get_doc,
        mock_getBranch,
        mock_getRoom,
        mock_db_get_value,
        mock_has_permission,
        mock_get_order_invoice,
    ):
        mock_invoice = MagicMock()
        mock_invoice.name = None
        mock_get_order_invoice.return_value = mock_invoice

        mock_pos_profile = _make_pos_profile()  # no elevated/billing access
        mock_get_doc.return_value = mock_pos_profile

        mock_get_roles.return_value = ["URY Captain"]
        mock_session.user = "captain@example.com"
        mock_has_permission.return_value = True
        mock_getBranch.return_value = "Test Branch"
        mock_db_get_value.return_value = ("Test Branch", "Back Room")
        mock_getRoom.return_value = [{"name": "Main Hall", "branch": "Test Branch"}]

        with self.assertRaises(frappe.PermissionError) as context:
            sync_order(
                items="[]",
                cashier="fake_cashier",
                owner="fake_owner",
                mode_of_payment="Cash",
                customer="Test Customer",
                no_of_pax=2,
                last_invoice=None,
                waiter="fake_waiter",
                pos_profile="Test Profile",
                table="T1",
            )
        self.assertIn("outside your assigned room", str(context.exception))

    class _ReachedMenuValidation(Exception):
        """Raised by a patched _validate_sync_items_against_menu to mark that
        sync_order got past the reduction gate."""

    def _sync_reduction(self, roles, requested, remove_items=0, billing_roles=("URY Cashier",),
                        elevated_roles=("URY Manager",)):
        """Run sync_order against a sent line (qty 3) and return the exception
        it raised: PermissionError when the reduction gate denies it,
        _ReachedMenuValidation when the gate let it through."""
        existing_item = MagicMock()
        existing_item.item_code = "ITEM-1"
        existing_item.item_name = "Item One"
        existing_item.qty = 3

        mock_invoice = MagicMock()
        mock_invoice.name = "POS-INV-001"
        mock_invoice.branch = "Test Branch"
        mock_invoice.restaurant_table = None
        mock_invoice.invoice_printed = 0
        mock_invoice.items = [existing_item]
        mock_invoice.waiter = "captain@example.com"
        # Matches last_modified_time below so the stale-write guard does not
        # short-circuit before the reduction check.
        mock_invoice.modified = "2024-01-01 10:00:00.123456"

        base = "ury.ury.doctype.ury_order.ury_order."
        with patch(base + "_reconcile_invoice_merged_tables"), \
             patch(base + "get_order_invoice", return_value=mock_invoice), \
             patch(base + "frappe.has_permission", return_value=True), \
             patch(base + "frappe.db.get_value", return_value=None), \
             patch(base + "frappe.get_doc", return_value=_make_pos_profile(
                 remove_items=remove_items,
                 role_allowed_for_billing=billing_roles,
                 transfer_role_permissions=elevated_roles,
             )), \
             patch(base + "frappe.get_roles", return_value=list(roles)), \
             patch(base + "frappe.session") as mock_session, \
             patch(base + "frappe.db.sql", return_value=[]), \
             patch(base + "frappe.db.exists", return_value=True), \
             patch(base + "_validate_sync_items_against_menu", side_effect=self._ReachedMenuValidation):
            mock_session.user = "captain@example.com"
            try:
                sync_order(
                    items=json.dumps(requested),
                    cashier="fake_cashier",
                    owner="fake_owner",
                    mode_of_payment="Cash",
                    customer="Test Customer",
                    no_of_pax=2,
                    last_invoice="POS-INV-001",
                    last_modified_time="2024-01-01 10:00:00.123456",
                    waiter="fake_waiter",
                    pos_profile="Test Profile",
                )
            except BaseException as exc:  # noqa: BLE001 - the outcome is the assertion
                return exc
        return None

    def test_denies_item_reduction_for_billing_user_without_remove_items(self):
        """A cashier (billing role) on a profile with remove_items off cannot
        reduce or remove a sent line."""
        for requested in ([{"item": "ITEM-1", "qty": 1}], []):
            with self.subTest(requested=requested):
                exc = self._sync_reduction(["URY Cashier"], requested)
                self.assertIsInstance(exc, frappe.PermissionError)
                self.assertIn("not permitted to reduce or remove items", str(exc))

    def test_allows_item_reduction_for_billing_user_with_remove_items(self):
        for requested in ([{"item": "ITEM-1", "qty": 1}], []):
            with self.subTest(requested=requested):
                exc = self._sync_reduction(["URY Cashier"], requested, remove_items=1)
                self.assertIsInstance(exc, self._ReachedMenuValidation)

    def test_allows_item_reduction_and_removal_for_captain_without_remove_items(self):
        """A captain (no billing role) may reduce or remove sent lines even
        when remove_items is off."""
        for requested in ([{"item": "ITEM-1", "qty": 1}], []):
            with self.subTest(requested=requested):
                exc = self._sync_reduction(["URY Captain"], requested)
                self.assertIsInstance(exc, self._ReachedMenuValidation)

    def test_allows_item_reduction_for_manager_without_remove_items(self):
        exc = self._sync_reduction(["URY Manager", "URY Cashier"], [{"item": "ITEM-1", "qty": 1}])
        self.assertIsInstance(exc, self._ReachedMenuValidation)


class TestGetOrderInvoiceOwnership(FrappeTestCase):
    """Phase 3: get_order_invoice() previously fetched/returned an invoice
    with only a DocType-level read-permission + branch check. These cover
    the added Captain/waiter ownership + room-access validation."""

    @patch("ury.ury.doctype.ury_order.ury_order.getBranch")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_value")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.session")
    def test_denies_other_captains_order(
        self,
        mock_session,
        mock_get_roles,
        mock_get_value,
        mock_get_doc,
        mock_has_permission,
        mock_getBranch,
    ):
        mock_invoice = MagicMock()
        mock_invoice.name = "POS-INV-001"
        mock_invoice.branch = "Test Branch"
        mock_invoice.waiter = "captain_b@example.com"
        mock_invoice.pos_profile = "Test POS Profile"
        mock_invoice.get = lambda key, default=None: getattr(mock_invoice, key, default)

        pos_profile = _make_pos_profile()  # no elevated/billing roles

        def get_doc_side_effect(doctype, name=None):
            if doctype == "POS Invoice":
                return mock_invoice
            if doctype == "POS Profile":
                return pos_profile
            raise AssertionError(f"Unexpected frappe.get_doc({doctype!r}, {name!r})")

        mock_get_doc.side_effect = get_doc_side_effect
        mock_get_value.return_value = "POS-INV-001"
        mock_has_permission.return_value = True
        mock_getBranch.return_value = "Test Branch"
        mock_get_roles.return_value = ["URY Captain"]
        mock_session.user = "captain_a@example.com"

        with self.assertRaises(frappe.PermissionError) as context:
            get_order_invoice(invoiceNo="POS-INV-001")
        self.assertIn("Not permitted to view this order", str(context.exception))

    @patch("ury.ury.doctype.ury_order.ury_order.getRoom")
    @patch("ury.ury.doctype.ury_order.ury_order.getBranch")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_value")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.session")
    def test_allows_elevated_user_without_room_check(
        self,
        mock_session,
        mock_get_roles,
        mock_get_value,
        mock_get_doc,
        mock_has_permission,
        mock_getBranch,
        mock_getRoom,
    ):
        mock_invoice = MagicMock()
        mock_invoice.name = "POS-INV-001"
        mock_invoice.branch = "Test Branch"
        mock_invoice.waiter = "captain_b@example.com"
        mock_invoice.restaurant_table = "T1"
        mock_invoice.pos_profile = "Test POS Profile"
        mock_invoice.get = lambda key, default=None: getattr(mock_invoice, key, default)

        pos_profile = _make_pos_profile(transfer_role_permissions=["URY Manager"])

        def get_doc_side_effect(doctype, name=None):
            if doctype == "POS Invoice":
                return mock_invoice
            if doctype == "POS Profile":
                return pos_profile
            raise AssertionError(f"Unexpected frappe.get_doc({doctype!r}, {name!r})")

        mock_get_doc.side_effect = get_doc_side_effect
        mock_get_value.return_value = "POS-INV-001"
        mock_has_permission.return_value = True
        mock_getBranch.return_value = "Test Branch"
        mock_get_roles.return_value = ["URY Manager"]
        mock_session.user = "manager@example.com"

        with patch("ury.ury.doctype.ury_order.ury_order.get_menu_name", return_value="Menu A"), \
             patch("ury.ury.doctype.ury_order.ury_order.get_branch_settings", return_value=_branch_settings()):
            result = get_order_invoice(invoiceNo="POS-INV-001")

        self.assertEqual(result.name, "POS-INV-001")
        # Elevated access short-circuits the room-membership lookup.
        mock_getRoom.assert_not_called()


class TestTableTransfer(FrappeTestCase):
    """table_transfer() is authorized server-side by the POS Profile's
    role_allowed_for_table_transfer list (not transfer_role_permissions)."""

    def _get_doc_side_effect(self, pos_profile, current_table, new_table, pos_invoice):
        def get_doc_side_effect(doctype, name=None):
            if doctype == "URY Table" and name == "T1":
                return current_table
            if doctype == "URY Table" and name == "T2":
                return new_table
            if doctype == "POS Invoice":
                return pos_invoice
            if doctype == "POS Profile":
                return pos_profile
            raise AssertionError(f"Unexpected frappe.get_doc({doctype!r}, {name!r})")

        return get_doc_side_effect

    @patch("ury.ury.doctype.ury_order.ury_order._get_merge_cluster")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    def test_denied_with_only_captain_transfer_role(
        self, mock_get_roles, mock_get_doc, mock_has_permission, mock_merge_cluster
    ):
        current_table = MagicMock(branch="Test Branch")
        new_table = MagicMock(branch="Test Branch", occupied=0)
        pos_invoice = MagicMock(pos_profile="Test POS Profile")
        pos_profile = _make_pos_profile(transfer_role_permissions=["URY Manager"])

        mock_get_doc.side_effect = self._get_doc_side_effect(
            pos_profile, current_table, new_table, pos_invoice
        )
        mock_has_permission.return_value = True
        mock_get_roles.return_value = ["URY Manager"]

        with self.assertRaises(frappe.PermissionError) as context:
            table_transfer("T1", "T2", "POS-INV-1")
        self.assertIn("not permitted to transfer tables", str(context.exception))
        mock_merge_cluster.assert_not_called()

    @patch("ury.ury.doctype.ury_order.ury_order._get_merge_cluster")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    def test_denied_without_transfer_role(
        self, mock_get_roles, mock_get_doc, mock_has_permission, mock_merge_cluster
    ):
        current_table = MagicMock()
        current_table.branch = "Test Branch"
        new_table = MagicMock()
        new_table.branch = "Test Branch"
        new_table.occupied = 0
        pos_invoice = MagicMock()
        pos_invoice.pos_profile = "Test POS Profile"

        pos_profile = _make_pos_profile()  # no transfer_role_permissions

        def get_doc_side_effect(doctype, name=None):
            if doctype == "URY Table" and name == "T1":
                return current_table
            if doctype == "URY Table" and name == "T2":
                return new_table
            if doctype == "POS Invoice":
                return pos_invoice
            if doctype == "POS Profile":
                return pos_profile
            raise AssertionError(f"Unexpected frappe.get_doc({doctype!r}, {name!r})")

        mock_get_doc.side_effect = get_doc_side_effect
        mock_has_permission.return_value = True
        mock_get_roles.return_value = ["URY Captain"]

        with self.assertRaises(frappe.PermissionError) as context:
            table_transfer("T1", "T2", "POS-INV-1")
        self.assertIn("not permitted to transfer tables", str(context.exception))
        mock_merge_cluster.assert_not_called()

    @patch("ury.ury.doctype.ury_order.ury_order.publish_table_occupancy_updates")
    @patch("ury.ury.doctype.ury_order.ury_order.change_table_in_kot")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.set_value")
    @patch("ury.ury.doctype.ury_order.ury_order._get_merge_cluster")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    def test_allowed_with_table_transfer_role(
        self,
        mock_get_roles,
        mock_get_doc,
        mock_has_permission,
        mock_merge_cluster,
        mock_set_value,
        mock_change_kot,
        _mock_publish_occupancy,
    ):
        current_table = MagicMock()
        current_table.branch = "Test Branch"
        new_table = MagicMock()
        new_table.branch = "Test Branch"
        new_table.occupied = 0
        new_table.name = "T2"
        new_table.restaurant_room = "Main Hall"
        pos_invoice = MagicMock()
        pos_invoice.pos_profile = "Test POS Profile"
        pos_invoice.name = "POS-INV-1"
        pos_invoice.branch = "Test Branch"

        pos_profile = _make_pos_profile(role_allowed_for_table_transfer=["URY Manager"])

        def get_doc_side_effect(doctype, name=None):
            if doctype == "URY Table" and name == "T1":
                return current_table
            if doctype == "URY Table" and name == "T2":
                return new_table
            if doctype == "POS Invoice":
                return pos_invoice
            if doctype == "POS Profile":
                return pos_profile
            raise AssertionError(f"Unexpected frappe.get_doc({doctype!r}, {name!r})")

        mock_get_doc.side_effect = get_doc_side_effect
        mock_has_permission.return_value = True
        mock_get_roles.return_value = ["URY Manager"]
        mock_merge_cluster.return_value = (["T1"], {})

        table_transfer("T1", "T2", "POS-INV-1")

        self.assertEqual(pos_invoice.restaurant_table, "T2")
        pos_invoice.save.assert_called_once()


class TestCaptainTransfer(FrappeTestCase):
    """Phase 3: captain_transfer() previously only enforced same-room
    assignment under multiple_cashier mode. These cover the added
    transfer-role authorization, invoice-write authorization, branch
    validation, and target-user eligibility."""

    def _pos_invoice(self, pos_profile="Test POS Profile", branch="Test Branch", restaurant_table="T1"):
        inv = MagicMock()
        inv.pos_profile = pos_profile
        inv.branch = branch
        inv.restaurant_table = restaurant_table
        inv.name = "POS-INV-1"
        return inv

    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.sql")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    def test_denied_without_transfer_role(self, mock_get_roles, mock_get_doc, mock_has_permission, mock_sql):
        pos_invoice = self._pos_invoice()
        pos_profile = _make_pos_profile()  # no transfer_role_permissions

        def get_doc_side_effect(doctype, name=None):
            if doctype == "POS Invoice":
                return pos_invoice
            if doctype == "POS Profile":
                return pos_profile
            raise AssertionError(f"Unexpected frappe.get_doc({doctype!r}, {name!r})")

        mock_get_doc.side_effect = get_doc_side_effect
        mock_has_permission.return_value = True
        mock_get_roles.side_effect = lambda user=None: ["URY Captain"]

        with self.assertRaises(frappe.PermissionError) as context:
            captain_transfer("captain_a@example.com", "captain_b@example.com", "POS-INV-1")
        self.assertIn("not permitted to transfer captains", str(context.exception))
        mock_sql.assert_not_called()

    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.sql")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    def test_denied_target_not_in_branch(self, mock_get_roles, mock_get_doc, mock_has_permission, mock_sql):
        pos_invoice = self._pos_invoice()
        pos_profile = _make_pos_profile(transfer_role_permissions=["URY Manager"])

        def get_doc_side_effect(doctype, name=None):
            if doctype == "POS Invoice":
                return pos_invoice
            if doctype == "POS Profile":
                return pos_profile
            raise AssertionError(f"Unexpected frappe.get_doc({doctype!r}, {name!r})")

        mock_get_doc.side_effect = get_doc_side_effect
        mock_has_permission.return_value = True
        mock_get_roles.side_effect = lambda user=None: ["URY Manager"]
        mock_sql.return_value = []  # target has no URY User row under this branch

        with self.assertRaises(frappe.PermissionError) as context:
            captain_transfer("captain_a@example.com", "captain_b@example.com", "POS-INV-1")
        self.assertIn("not assigned to this branch", str(context.exception))

    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.sql")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    def test_denied_ineligible_target_role(self, mock_get_roles, mock_get_doc, mock_has_permission, mock_sql):
        pos_invoice = self._pos_invoice()
        pos_profile = _make_pos_profile(
            transfer_role_permissions=["URY Manager"],
            role_restricted_for_table_order=["URY Cashier"],
        )

        def get_doc_side_effect(doctype, name=None):
            if doctype == "POS Invoice":
                return pos_invoice
            if doctype == "POS Profile":
                return pos_profile
            raise AssertionError(f"Unexpected frappe.get_doc({doctype!r}, {name!r})")

        mock_get_doc.side_effect = get_doc_side_effect
        mock_has_permission.return_value = True

        def get_roles_side_effect(user=None):
            if user == "captain_b@example.com":
                return ["URY Cashier"]
            return ["URY Manager"]

        mock_get_roles.side_effect = get_roles_side_effect
        mock_sql.return_value = [{"room": "Main Hall"}]

        with self.assertRaises(frappe.PermissionError) as context:
            captain_transfer("captain_a@example.com", "captain_b@example.com", "POS-INV-1")
        self.assertIn("not permitted to take table orders", str(context.exception))

    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.sql")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    def test_denied_target_without_pos_role(self, mock_get_roles, mock_get_doc, mock_has_permission, mock_sql):
        pos_invoice = self._pos_invoice()
        pos_profile = _make_pos_profile(transfer_role_permissions=["URY Manager"])

        def get_doc_side_effect(doctype, name=None):
            if doctype == "POS Invoice":
                return pos_invoice
            if doctype == "POS Profile":
                return pos_profile
            raise AssertionError(f"Unexpected frappe.get_doc({doctype!r}, {name!r})")

        mock_get_doc.side_effect = get_doc_side_effect
        mock_has_permission.return_value = True
        mock_get_roles.side_effect = (
            lambda user=None: ["Stock User"] if user == "clerk@example.com" else ["URY Manager"]
        )
        mock_sql.return_value = [{"room": "Main Hall"}]

        with self.assertRaises(frappe.PermissionError) as context:
            captain_transfer("captain_a@example.com", "clerk@example.com", "POS-INV-1")
        self.assertIn("URY Cashier, URY Captain or URY Manager", str(context.exception))
        pos_invoice.save.assert_not_called()

    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.sql")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_roles")
    def test_allowed(self, mock_get_roles, mock_get_doc, mock_has_permission, mock_sql):
        pos_invoice = self._pos_invoice(restaurant_table="T1")
        pos_profile = _make_pos_profile(transfer_role_permissions=["URY Manager"])

        user_docs = {}

        def get_doc_side_effect(doctype, name=None):
            if doctype == "POS Invoice":
                return pos_invoice
            if doctype == "POS Profile":
                return pos_profile
            if doctype == "User":
                doc = user_docs.setdefault(name, MagicMock())
                doc.name = name
                return doc
            raise AssertionError(f"Unexpected frappe.get_doc({doctype!r}, {name!r})")

        mock_get_doc.side_effect = get_doc_side_effect
        mock_has_permission.return_value = True
        mock_get_roles.side_effect = (
            lambda user=None: ["URY Manager"]
            if user in (None, "manager@example.com")
            else ["URY Captain"]
        )
        mock_sql.return_value = [{"room": "Main Hall"}]

        captain_transfer("captain_a@example.com", "captain_b@example.com", "POS-INV-1")

        self.assertEqual(pos_invoice.waiter, "captain_b@example.com")
        pos_invoice.save.assert_called_once()


class TestCaptainTransferCandidates(FrappeTestCase):
    """get_captain_transfer_candidates() lists only enabled branch users with a
    URY Cashier / URY Captain / URY Manager role."""

    BRANCH = "_Test Captain Candidates Branch"

    def setUp(self):
        if not frappe.db.exists("Branch", self.BRANCH):
            frappe.get_doc({"doctype": "Branch", "branch": self.BRANCH}).insert(
                ignore_permissions=True, ignore_mandatory=True
            )
        self.users = {
            "_tcc.captain@example.com": ["URY Captain"],
            "_tcc.cashier@example.com": ["URY Cashier"],
            "_tcc.manager@example.com": ["URY Manager"],
            "_tcc.clerk@example.com": ["Stock User"],
            "_tcc.disabled@example.com": ["URY Captain"],
        }
        for email, roles in self.users.items():
            if not frappe.db.exists("User", email):
                frappe.get_doc(
                    {
                        "doctype": "User",
                        "email": email,
                        "first_name": email.split("@")[0],
                        "send_welcome_email": 0,
                        "roles": [{"role": r} for r in roles],
                    }
                ).insert(ignore_permissions=True)
            frappe.get_doc(
                {
                    "doctype": "URY User",
                    "parent": self.BRANCH,
                    "parenttype": "Branch",
                    "parentfield": "user",
                    "user": email,
                }
            ).db_insert()
        frappe.db.set_value("User", "_tcc.disabled@example.com", "enabled", 0)

    def tearDown(self):
        frappe.db.rollback()

    def _names(self, **kwargs):
        with patch("ury.ury.doctype.ury_order.ury_order.getBranch", return_value=self.BRANCH):
            return {row["name"] for row in get_captain_transfer_candidates(**kwargs)}

    def test_only_pos_roles_listed(self):
        self.assertEqual(
            self._names(),
            {"_tcc.captain@example.com", "_tcc.cashier@example.com", "_tcc.manager@example.com"},
        )

    def test_exclude_and_search(self):
        self.assertNotIn("_tcc.captain@example.com", self._names(exclude="_tcc.captain@example.com"))
        self.assertEqual(self._names(search="cashier"), {"_tcc.cashier@example.com"})


class _FakeRow:
    """Minimal stand-in for a Frappe child-table row: attribute access plus
    a dict-like .get(), which is all split_bill()/reconcile_order_reservations
    touch on an invoice item row."""

    def __init__(self, **fields):
        self.__dict__.update(fields)

    def __getattr__(self, name):
        # A real (unsaved) Frappe child-table row returns None for a field
        # that was never set (e.g. .name before insert()), rather than
        # raising AttributeError -- split_bill() relies on this for rows it
        # constructs itself via _FakeInvoice.append() without a "name" key.
        # __getattr__ (not __getattribute__) only fires for names Python
        # couldn't already find in __dict__/the class, so explicitly-set
        # fields are unaffected.
        return None

    def get(self, key, default=None):
        return getattr(self, key, default)


class _FakeInvoice:
    """Minimal stand-in for a POS Invoice document. Supports exactly the
    surface split_bill() exercises: .get()/.set(), .append() onto a real
    list (so .remove() actually mutates it, unlike a MagicMock attribute),
    and no-op lifecycle hooks."""

    def __init__(self, **fields):
        self.items = fields.pop("items", [])
        self.payments = fields.pop("payments", [])
        for key, value in fields.items():
            setattr(self, key, value)

    def get(self, key, default=None):
        return getattr(self, key, default)

    def set(self, key, value):
        setattr(self, key, value)

    def append(self, table, row):
        row = _FakeRow(**row) if isinstance(row, dict) else row
        getattr(self, table).append(row)
        return row

    def set_paid_amount(self):
        pass

    def remove(self, row):
        self.items.remove(row)

    def set_missing_values(self):
        pass

    def run_method(self, method_name):
        pass

    def calculate_taxes_and_totals(self):
        self.rounded_total = getattr(self, "rounded_total", 0) or sum(
            flt_local(i.get("qty", 0)) * flt_local(i.get("rate", 0)) for i in self.items
        )

    def insert(self):
        if not getattr(self, "name", None):
            self.name = "POS-INV-NEW"

    def reload(self):
        pass

    def save(self):
        pass


def flt_local(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


class TestSplitBillReservations(FrappeTestCase):
    """sa-arch-splitbill: split_bill() must move reservation coverage (and,
    where safely determinable, KOT ownership) along with the invoice item
    rows it relocates to the new sibling invoice -- not just move item rows
    while leaving `URY Stock Reservation` pointed at deleted rows on the
    source invoice and giving the new invoice zero coverage."""

    def setUp(self):
        # T3: see TestURYOrder.setUp -- same gating default applies here.
        patcher = patch(
            "ury.ury.doctype.ury_order.ury_order.get_branch_stock_policy",
            return_value=StockPolicy(True, False, False),
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _build_source(self):
        item_a = _FakeRow(
            name="ITEM-ROW-A",
            item_code="ITEM-A",
            item_name="Item A",
            qty=2,
            rate=100,
            price_list_rate=100,
            base_price_list_rate=100,
            comment=None,
            custom_course=None,
            cost_center="Cost Center",
            uom="Nos",
            conversion_factor=1,
            warehouse="WH-A",
            reservation_line_key=None,
        )
        item_b = _FakeRow(
            name="ITEM-ROW-B",
            item_code="ITEM-B",
            item_name="Item B",
            qty=1,
            rate=50,
            price_list_rate=50,
            base_price_list_rate=50,
            comment=None,
            custom_course=None,
            cost_center="Cost Center",
            uom="Nos",
            conversion_factor=1,
            warehouse="WH-B",
            reservation_line_key=None,
        )
        return _FakeInvoice(
            name="POS-INV-SRC",
            docstatus=0,
            branch="Test Branch",
            company="Test Company",
            restaurant=None,
            restaurant_table=None,
            custom_restaurant_room=None,
            custom_merged_tables=None,
            waiter=None,
            cashier=None,
            pos_profile="Test Profile",
            order_type=None,
            no_of_pax=None,
            customer="Walk In",
            customer_name="Walk In",
            selling_price_list="Standard Selling",
            taxes_and_charges=None,
            currency="INR",
            conversion_rate=1,
            price_list_currency="INR",
            is_pos=1,
            update_stock=0,
            naming_series="POS-INV-.YYYY.-",
            custom_split_group=None,
            items=[item_a, item_b],
            rounded_total=250,
        )

    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_all", return_value=[])
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.set_value")
    @patch("ury.ury.doctype.ury_order.ury_order.reconcile_order_reservations")
    @patch("ury.ury.doctype.ury_order.ury_order._enforce_order_access")
    @patch("ury.ury.doctype.ury_order.ury_order.getBranch", return_value="Test Branch")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.new_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission", return_value=True)
    def test_splitting_a_printed_bill_requires_a_reprint(
        self, _perm, mock_get_doc, mock_new_doc, *_mocks
    ):
        source = self._build_source()
        source.invoice_printed = 1
        mock_get_doc.return_value = source
        mock_new_doc.return_value = _FakeInvoice(name=None, invoice_printed=0, invoice_created=0)

        split_bill("POS-INV-SRC", json.dumps([{"name": "ITEM-ROW-A", "qty": 1}]))

        self.assertEqual(source.custom_bill_changed_after_print, 1)

    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_all")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.set_value")
    @patch("ury.ury.doctype.ury_order.ury_order.reconcile_order_reservations")
    @patch("ury.ury.doctype.ury_order.ury_order._enforce_order_access")
    @patch("ury.ury.doctype.ury_order.ury_order.getBranch")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.new_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    def test_split_bill_reconciles_reservations_for_moved_and_remaining_items(
        self,
        mock_has_permission,
        mock_get_doc,
        mock_new_doc,
        mock_get_branch,
        mock_enforce_access,
        mock_reconcile,
        mock_db_set_value,
        mock_get_all,
    ):
        source = self._build_source()
        mock_get_doc.return_value = source
        mock_has_permission.return_value = True
        mock_get_branch.return_value = "Test Branch"

        new_invoice = _FakeInvoice(name=None, invoice_printed=0, invoice_created=0)
        mock_new_doc.return_value = new_invoice

        # No KOTs exist yet for this order -- reservation reconciliation is
        # the only thing under test here.
        mock_get_all.return_value = []

        result = split_bill(
            "POS-INV-SRC",
            json.dumps([{"name": "ITEM-ROW-A", "qty": 2}]),
        )

        self.assertEqual(result["source_invoice"], "POS-INV-SRC")
        self.assertEqual(result["new_invoice"], "POS-INV-NEW")

        # Item A fully moved off the source invoice; item B stays.
        self.assertEqual([i.item_code for i in source.items], ["ITEM-B"])
        self.assertEqual([i.item_code for i in new_invoice.items], ["ITEM-A"])
        # As of c84f782a (B02b) + 291e3a40 (B02b-followup),
        # _copy_invoice_item_fields() deliberately no longer falls back to
        # a row's own .name for reservation_line_key -- a legacy/unkeyed
        # row (like item_a here, built with reservation_line_key=None) is
        # left None on the new invoice too, rather than being given a
        # bogus name-derived key that a client can never match and that
        # would stop _align_line_keys from adopting the client's key for
        # this row. The split invoice's own alignment is expected to rescue
        # it on the next real sync,
        # the same way an un-split legacy invoice already gets rescued --
        # that rescue path isn't exercised by split_bill()'s mocked
        # reconcile_order_reservations() call here, so both this row-level
        # field and the reconciliation call's own key end up None.
        self.assertIsNone(new_invoice.items[0].get("reservation_line_key"))

        self.assertEqual(mock_reconcile.call_count, 2)
        source_call, new_call = mock_reconcile.call_args_list

        # Source-side reconciliation: item A drops out of the accepted set
        # entirely (moved away), item B is unchanged.
        self.assertEqual(source_call.kwargs["order_ref"], "POS-INV-SRC")
        previous_keys = {p["reservation_line_key"]: p["qty"] for p in source_call.kwargs["previous_items"]}
        accepted_keys = {p["reservation_line_key"]: p["qty"] for p in source_call.kwargs["accepted_items"]}
        self.assertEqual(previous_keys, {"ITEM-ROW-A": 2, "ITEM-ROW-B": 1})
        self.assertEqual(accepted_keys, {"ITEM-ROW-B": 1})

        # New-invoice-side reconciliation: item A's quantity is (re)claimed
        # under the new invoice. Since item_a started with no persisted
        # reservation_line_key, its identity here is also None (see above)
        # -- the backfill-rescue path, not this call, is what's meant to
        # re-key it against a real client-supplied identity on next sync.
        self.assertEqual(new_call.kwargs["order_ref"], "POS-INV-NEW")
        self.assertEqual(new_call.kwargs["previous_items"], [])
        new_accepted = {
            p["reservation_line_key"]: p["qty"] for p in new_call.kwargs["accepted_items"]
        }
        self.assertEqual(new_accepted, {None: 2})

    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_all")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.set_value")
    @patch("ury.ury.doctype.ury_order.ury_order.reconcile_order_reservations")
    @patch("ury.ury.doctype.ury_order.ury_order._enforce_order_access")
    @patch("ury.ury.doctype.ury_order.ury_order.getBranch")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.new_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    def test_split_bill_reassigns_kot_only_when_fully_moved(
        self,
        mock_has_permission,
        mock_get_doc,
        mock_new_doc,
        mock_get_branch,
        mock_enforce_access,
        mock_reconcile,
        mock_db_set_value,
        mock_get_all,
    ):
        source = self._build_source()
        mock_get_doc.return_value = source
        mock_has_permission.return_value = True
        mock_get_branch.return_value = "Test Branch"

        new_invoice = _FakeInvoice(name=None, invoice_printed=0, invoice_created=0)
        mock_new_doc.return_value = new_invoice

        # KOT-FULL: every one of its items shares item A's line key -- fully
        # moved, so its invoice reference must follow to the new invoice.
        # KOT-MIXED: has one moved and one staying item -- URY KOT has only
        # a single (whole-document) invoice link, so a mixed KOT cannot be
        # correctly reassigned and must be left alone.
        def get_all_side_effect(doctype, filters=None, fields=None, pluck=None, **kwargs):
            if doctype == "URY KOT":
                return ["KOT-FULL", "KOT-MIXED"]
            if doctype == "URY KOT Items":
                parent = filters.get("parent")
                if parent == "KOT-FULL":
                    return [
                        SimpleNamespace(reservation_line_key="ITEM-ROW-A"),
                    ]
                if parent == "KOT-MIXED":
                    return [
                        SimpleNamespace(reservation_line_key="ITEM-ROW-A"),
                        SimpleNamespace(reservation_line_key="ITEM-ROW-B"),
                    ]
            return []

        mock_get_all.side_effect = get_all_side_effect

        split_bill(
            "POS-INV-SRC",
            json.dumps([{"name": "ITEM-ROW-A", "qty": 2}]),
        )

        mock_db_set_value.assert_any_call(
            "URY KOT", "KOT-FULL", "invoice", "POS-INV-NEW", update_modified=False
        )
        mixed_reassigned = any(
            call.args[:3] == ("URY KOT", "KOT-MIXED", "invoice")
            for call in mock_db_set_value.call_args_list
        )
        self.assertFalse(mixed_reassigned, "a KOT with staying items must not be reassigned wholesale")

    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_all")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.db.set_value")
    @patch("ury.ury.doctype.ury_order.ury_order.reconcile_order_reservations")
    @patch("ury.ury.doctype.ury_order.ury_order._enforce_order_access")
    @patch("ury.ury.doctype.ury_order.ury_order.getBranch")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.new_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.get_doc")
    @patch("ury.ury.doctype.ury_order.ury_order.frappe.has_permission")
    def test_split_bill_fulfilment_lookup_no_cross_contamination(
        self,
        mock_has_permission,
        mock_get_doc,
        mock_new_doc,
        mock_get_branch,
        mock_enforce_access,
        mock_reconcile,
        mock_db_set_value,
        mock_get_all,
    ):
        """G-14 regression (T9): once split_bill() has re-keyed reservations
        and reassigned the *fully-moved* KOT's invoice link, simulate both
        resulting invoices reaching consolidated-submit and confirm each
        fulfilment lookup -- modelled the same way
        ury_fulfilment_posting_service._kot_order_ref()/_reservation_rows()
        actually resolve it (order_ref = KOT.invoice, filtered by
        top_level_item) -- finds exactly its own item's reservation, with no
        cross-contamination and no orphan.

        This only covers the case the current fix actually handles: a KOT
        entirely on one side of the split. The genuinely unfixed case (a
        single KOT mixing moved and staying items) has no correct single
        `URY KOT.invoice` value under the current one-link-per-document
        schema and is covered separately by
        test_split_bill_reassigns_kot_only_when_fully_moved, which asserts
        it is deliberately left alone rather than guessed at.
        """
        from ury.ury.api.ury_fulfilment_posting_service import _kot_order_ref

        source = self._build_source()
        mock_get_doc.return_value = source
        mock_has_permission.return_value = True
        mock_get_branch.return_value = "Test Branch"

        new_invoice = _FakeInvoice(name=None, invoice_printed=0, invoice_created=0)
        mock_new_doc.return_value = new_invoice

        # KOT-A is entirely item A (fully moved to the new invoice).
        # KOT-B is entirely item B (stays on the source invoice).
        kot_invoice = {"KOT-A": "POS-INV-SRC", "KOT-B": "POS-INV-SRC"}

        def get_all_side_effect(doctype, filters=None, fields=None, pluck=None, **kwargs):
            if doctype == "URY KOT":
                return ["KOT-A", "KOT-B"]
            if doctype == "URY KOT Items":
                parent = filters.get("parent")
                if parent == "KOT-A":
                    return [SimpleNamespace(reservation_line_key="ITEM-ROW-A")]
                if parent == "KOT-B":
                    return [SimpleNamespace(reservation_line_key="ITEM-ROW-B")]
            return []

        mock_get_all.side_effect = get_all_side_effect

        def db_set_value_side_effect(doctype, name, field, value=None, update_modified=None):
            if doctype == "URY KOT" and field == "invoice":
                kot_invoice[name] = value

        mock_db_set_value.side_effect = db_set_value_side_effect

        split_bill(
            "POS-INV-SRC",
            json.dumps([{"name": "ITEM-ROW-A", "qty": 2}]),
        )

        # KOT-A followed item A to the new invoice; KOT-B was untouched.
        self.assertEqual(kot_invoice["KOT-A"], "POS-INV-NEW")
        self.assertEqual(kot_invoice["KOT-B"], "POS-INV-SRC")

        # Build the reservation "table" a real Reserved reservation lookup
        # would see, from exactly what reconcile_order_reservations() was
        # actually asked to accept on each side of the split.
        source_call, new_call = mock_reconcile.call_args_list
        reservations = {}
        for call, item_code in ((source_call, "ITEM-B"), (new_call, "ITEM-A")):
            order_ref = call.kwargs["order_ref"]
            for accepted in call.kwargs["accepted_items"]:
                reservations.setdefault((order_ref, accepted["item_code"]), 0)
                reservations[(order_ref, accepted["item_code"])] += accepted["qty"]

        def reservation_for_kot(kot_name, item_code):
            order_ref = _kot_order_ref_fake(kot_invoice, kot_name)
            return reservations.get((order_ref, item_code))

        # A stand-in for the real _kot_order_ref(), which does
        # frappe.db.get_value("URY KOT", kot, "invoice") -- here read from
        # our simulated table instead of a real DB row.
        def _kot_order_ref_fake(table, kot):
            return table.get(kot) or kot

        # KOT-A (moved) must resolve its item A reservation under the NEW
        # invoice's order_ref, and must find nothing under the source's.
        self.assertEqual(reservation_for_kot("KOT-A", "ITEM-A"), 2)
        self.assertIsNone(reservations.get(("POS-INV-SRC", "ITEM-A")))

        # KOT-B (stayed) must resolve its item B reservation under the
        # SOURCE invoice's order_ref, and must find nothing under the new
        # invoice's.
        self.assertEqual(reservation_for_kot("KOT-B", "ITEM-B"), 1)
        self.assertIsNone(reservations.get(("POS-INV-NEW", "ITEM-B")))

        # No orphan/duplicate coverage: exactly two (order_ref, item) cells
        # are populated, one per moved/staying item, each with its own qty.
        self.assertEqual(
            reservations,
            {("POS-INV-SRC", "ITEM-B"): 1, ("POS-INV-NEW", "ITEM-A"): 2},
        )

        # Sanity: the real _kot_order_ref() has the exact same
        # invoice-or-kot-name fallback our fake models (confirms the fake
        # above isn't testing a strawman).
        with patch(
            "ury.ury.api.ury_fulfilment_posting_service.frappe.db.get_value",
            side_effect=lambda doctype, name, field: kot_invoice.get(name),
        ):
            self.assertEqual(_kot_order_ref("KOT-A"), "POS-INV-NEW")
            self.assertEqual(_kot_order_ref("KOT-B"), "POS-INV-SRC")


class _FakeInvoiceItem:
    """Minimal stand-in for a saved `POS Invoice Item` child row: attribute
    access for standard fields plus `.get()` for custom ones, matching what
    `_previous_line_snapshot()` uses."""

    def __init__(self, name, item_code, item_name, qty, reservation_line_key, comment=None):
        self.name = name
        self.item_code = item_code
        self.item_name = item_name
        self.qty = qty
        self.reservation_line_key = reservation_line_key
        self.comment = comment

    def get(self, fieldname, default=None):
        return getattr(self, fieldname, default)


class TestSyncOrderLineIdentity(unittest.TestCase):
    """B02b: `sync_order()` must diff previous-vs-current order lines on a
    STABLE line identity, not on the invoice child row's `name`.

    The shipped bug: `past_item` keyed each previous line as
    `item.get("reservation_line_key") or item.name`. `reservation_line_key`
    was never persisted (no `POS Invoice Item-reservation_line_key` custom
    field existed) and the `/pos` React client never sent one, so EVERY
    previous line was keyed by its child-row autoname while EVERY current
    line was keyed by context/occurrence. The two sides could therefore
    never match, and any edit to an existing line -- including a plain
    1 -> 2 quantity bump -- diffed as "remove the whole old line + add a
    brand-new one", which cancelled the original KOT and re-fired a full
    KOT for the new quantity instead of raising a clean +1 delta.

    These tests exercise the real diff primitive
    (`ury_order_reservation_service._line_quantities`, which is also what
    `ury_kot_generate._line_keyed_items` mirrors), so they assert the
    behaviour the KOT and reservation layers actually consume.
    """

    def _diff(self, previous_items, current_items):
        """Return (added, removed, changed) line keys for a previous/current pair.

        Mirrors what the reservation and KOT delta layers compute.
        """
        from ury.ury.api.ury_order_reservation_service import _line_quantities

        previous = _line_quantities(previous_items)
        current = _line_quantities(current_items)

        added = {k: v["qty"] for k, v in current.items() if k not in previous}
        removed = {k: v["qty"] for k, v in previous.items() if k not in current}
        changed = {
            k: current[k]["qty"] - previous[k]["qty"]
            for k in current
            if k in previous and current[k]["qty"] != previous[k]["qty"]
        }
        return added, removed, changed

    def _sync(self, invoice_items, client_items):
        """Run only sync_order's line-identity stage over a saved invoice's
        rows and the client's payload, returning (past_item, items)."""
        past_item = _previous_line_snapshot(invoice_items)
        items = _normalize_current_line_keys(client_items)
        past_item, items = _align_line_keys(past_item, items)
        return past_item, items

    def _kot_lines(self, previous, current):
        """Return (new, cancelled) item_code -> qty, as kot_execute derives them.

        Same comparison as kot_execute: a line whose qty rose, or whose key is
        new, is new; a line whose qty fell, or whose key is gone, is cancelled.
        """
        from frappe.utils import flt
        from ury.ury.api.ury_kot_generate import _line_keyed_items

        previous_lines = _line_keyed_items(previous)
        current_lines = _line_keyed_items(current)
        new, cancelled = {}, {}
        for key, cur in current_lines.items():
            prev_qty = flt(previous_lines[key]["qty"]) if key in previous_lines else 0
            delta = flt(cur["qty"]) - prev_qty
            if delta > 0:
                new[cur["item_code"]] = new.get(cur["item_code"], 0) + delta
            elif delta < 0:
                cancelled[cur["item_code"]] = cancelled.get(cur["item_code"], 0) - delta
        for key, prev in previous_lines.items():
            if key not in current_lines:
                cancelled[prev["item_code"]] = cancelled.get(prev["item_code"], 0) + flt(prev["qty"])
        return new, cancelled

    # --- snapshot / normalization units -------------------------------

    def test_previous_snapshot_never_falls_back_to_the_child_row_name(self):
        """The regression guard for the actual bug: a row with no persisted
        key must yield None, NOT its autoname."""
        rows = [_FakeInvoiceItem("ITEM-ROW-9", "Biryani", "Biryani", 2, None)]
        snapshot = _previous_line_snapshot(rows)
        self.assertIsNone(snapshot[0]["reservation_line_key"])

    def test_previous_snapshot_uses_the_persisted_key_when_present(self):
        rows = [_FakeInvoiceItem("ITEM-ROW-9", "Biryani", "Biryani", 2, "Biryani-default-no-addons")]
        snapshot = _previous_line_snapshot(rows)
        self.assertEqual(snapshot[0]["reservation_line_key"], "Biryani-default-no-addons")

    def test_current_items_accept_the_cart_uniqueid_as_a_line_key(self):
        items = _normalize_current_line_keys(
            [{"item": "Biryani", "qty": 1, "uniqueId": "Biryani-default-no-addons"}]
        )
        self.assertEqual(items[0]["reservation_line_key"], "Biryani-default-no-addons")

    def test_current_items_never_adopt_an_echoed_row_name_as_identity(self):
        """`name` is in LINE_REF_FIELDS for saved-doc use; a client payload
        echoing a row name must not turn it into a line identity."""
        items = _normalize_current_line_keys([{"item": "Biryani", "qty": 1, "name": "ITEM-ROW-9"}])
        self.assertIsNone(items[0].get("reservation_line_key"))

    # --- the four diff scenarios --------------------------------------

    def test_quantity_bump_on_an_existing_line_is_a_delta_not_remove_plus_add(self):
        previous, current = self._sync(
            [_FakeInvoiceItem("ITEM-ROW-1", "Biryani", "Biryani", 1, "Biryani-default-no-addons")],
            [{"item": "Biryani", "item_name": "Biryani", "qty": 2, "reservation_line_key": "Biryani-default-no-addons"}],
        )
        added, removed, changed = self._diff(previous, current)

        self.assertEqual(added, {})
        self.assertEqual(removed, {})
        self.assertEqual(list(changed.values()), [1])

    def test_a_fresh_item_shows_up_as_an_addition_only(self):
        previous, current = self._sync(
            [_FakeInvoiceItem("ITEM-ROW-1", "Biryani", "Biryani", 1, "Biryani-default-no-addons")],
            [
                {"item": "Biryani", "qty": 1, "reservation_line_key": "Biryani-default-no-addons"},
                {"item": "Naan", "qty": 3, "reservation_line_key": "Naan-default-no-addons"},
            ],
        )
        added, removed, changed = self._diff(previous, current)

        self.assertEqual(list(added.values()), [3])
        self.assertEqual(removed, {})
        self.assertEqual(changed, {})

    def test_a_dropped_item_shows_up_as_a_removal_only(self):
        previous, current = self._sync(
            [
                _FakeInvoiceItem("ITEM-ROW-1", "Biryani", "Biryani", 1, "Biryani-default-no-addons"),
                _FakeInvoiceItem("ITEM-ROW-2", "Naan", "Naan", 3, "Naan-default-no-addons"),
            ],
            [{"item": "Biryani", "qty": 1, "reservation_line_key": "Biryani-default-no-addons"}],
        )
        added, removed, changed = self._diff(previous, current)

        self.assertEqual(added, {})
        self.assertEqual(list(removed.values()), [3])
        self.assertEqual(changed, {})

    def test_two_lines_of_the_same_item_with_different_comments_stay_distinct(self):
        """The correctness class the reservation-side fix was built for:
        bumping ONE of two same-item lines must not disturb the other, and
        must not collapse the two into a single aggregated line."""
        previous, current = self._sync(
            [
                _FakeInvoiceItem("ITEM-ROW-1", "Biryani", "Biryani", 1, "LINE-A", comment="less spicy"),
                _FakeInvoiceItem("ITEM-ROW-2", "Biryani", "Biryani", 1, "LINE-B", comment="extra spicy"),
            ],
            [
                {"item": "Biryani", "qty": 2, "comment": "less spicy", "reservation_line_key": "LINE-A"},
                {"item": "Biryani", "qty": 1, "comment": "extra spicy", "reservation_line_key": "LINE-B"},
            ],
        )
        added, removed, changed = self._diff(previous, current)

        self.assertEqual(added, {})
        self.assertEqual(removed, {})
        self.assertEqual(changed, {"ref:Biryani:LINE-A": 1})

    def test_removing_one_of_two_same_item_lines_leaves_the_other_untouched(self):
        previous, current = self._sync(
            [
                _FakeInvoiceItem("ITEM-ROW-1", "Biryani", "Biryani", 1, "LINE-A", comment="less spicy"),
                _FakeInvoiceItem("ITEM-ROW-2", "Biryani", "Biryani", 1, "LINE-B", comment="extra spicy"),
            ],
            [{"item": "Biryani", "qty": 1, "comment": "less spicy", "reservation_line_key": "LINE-A"}],
        )
        added, removed, changed = self._diff(previous, current)

        self.assertEqual(added, {})
        self.assertEqual(removed, {"ref:Biryani:LINE-B": 1})
        self.assertEqual(changed, {})

    # --- legacy bridge -------------------------------------------------

    def test_legacy_unkeyed_previous_line_adopts_the_clients_key(self):
        """An order saved BEFORE keys were persisted must not diff as
        remove+add on its first edit."""
        previous, current = self._sync(
            [_FakeInvoiceItem("ITEM-ROW-1", "Biryani", "Biryani", 1, None)],
            [{"item": "Biryani", "qty": 2, "reservation_line_key": "Biryani-default-no-addons"}],
        )
        self.assertEqual(previous[0]["reservation_line_key"], "Biryani-default-no-addons")

        added, removed, changed = self._diff(previous, current)
        self.assertEqual(added, {})
        self.assertEqual(removed, {})
        self.assertEqual(list(changed.values()), [1])

    def test_legacy_same_item_lines_adopt_their_keys_by_comment(self):
        """Two unkeyed previous lines of one item_code whose comments match
        client lines one-to-one adopt those lines' keys."""
        previous, _ = self._sync(
            [
                _FakeInvoiceItem("ITEM-ROW-1", "Biryani", "Biryani", 1, None, comment="less spicy"),
                _FakeInvoiceItem("ITEM-ROW-2", "Biryani", "Biryani", 1, None, comment="extra spicy"),
            ],
            [
                {"item": "Biryani", "qty": 1, "comment": "less spicy", "reservation_line_key": "LINE-A"},
                {"item": "Biryani", "qty": 1, "comment": "extra spicy", "reservation_line_key": "LINE-B"},
            ],
        )
        self.assertEqual([p["reservation_line_key"] for p in previous], ["LINE-A", "LINE-B"])

    def test_legacy_same_item_lines_adopt_nothing_when_comments_differ(self):
        """Two unkeyed previous lines of one item_code with comments that match
        no client line cannot be attributed, so neither may adopt a key --
        guessing would silently fuse two distinct kitchen lines."""
        previous, _ = self._sync(
            [
                _FakeInvoiceItem("ITEM-ROW-1", "Biryani", "Biryani", 1, None, comment="less spicy"),
                _FakeInvoiceItem("ITEM-ROW-2", "Biryani", "Biryani", 1, None, comment="extra spicy"),
            ],
            [
                {"item": "Biryani", "qty": 1, "comment": "no salt", "reservation_line_key": "LINE-A"},
                {"item": "Biryani", "qty": 1, "comment": "no onion", "reservation_line_key": "LINE-B"},
            ],
        )
        self.assertEqual([p["reservation_line_key"] for p in previous], [None, None])

    # --- client key formats and comment-based alignment ----------------

    def test_serve_saved_keys_are_kept_when_client_sends_pos_keys(self):
        """Serve saves "ITEM|||15||0"; POS Orders > Edit sends "ITEM-default-no-addons".
        Unchanged lines must not be repeated on the KOT."""
        previous, current = self._sync(
            [
                _FakeInvoiceItem("ITEM-ROW-1", "LATTE", "LATTE", 1, "LATTE|||15||0"),
                _FakeInvoiceItem("ITEM-ROW-2", "CAPP", "CAPP", 1, "CAPP|||15||0"),
            ],
            [
                {"item": "LATTE", "qty": 1, "reservation_line_key": "LATTE-default-no-addons"},
                {"item": "CAPP", "qty": 1, "reservation_line_key": "CAPP-default-no-addons"},
                {"item": "TEA", "qty": 1, "reservation_line_key": "TEA-default-no-addons"},
            ],
        )
        self.assertEqual(current[0]["reservation_line_key"], "LATTE|||15||0")
        self.assertEqual(self._kot_lines(previous, current), ({"TEA": 1}, {}))

    def test_quantity_increase_with_pos_key_is_a_kot_delta(self):
        previous, current = self._sync(
            [_FakeInvoiceItem("ITEM-ROW-1", "TOAST", "TOAST", 1, "TOAST|||15||0")],
            [{"item": "TOAST", "qty": 2, "reservation_line_key": "TOAST-default-no-addons"}],
        )
        self.assertEqual(self._kot_lines(previous, current), ({"TOAST": 1}, {}))

    def test_quantity_decrease_with_pos_key_is_a_cancel_delta(self):
        previous, current = self._sync(
            [_FakeInvoiceItem("ITEM-ROW-1", "TOAST", "TOAST", 3, "TOAST|||15||0")],
            [{"item": "TOAST", "qty": 1, "reservation_line_key": "TOAST-default-no-addons"}],
        )
        self.assertEqual(self._kot_lines(previous, current), ({}, {"TOAST": 2}))

    def test_pos_saved_keys_with_keyless_client_rows_are_not_repeated(self):
        previous, current = self._sync(
            [
                _FakeInvoiceItem("ITEM-ROW-1", "LATTE", "LATTE", 1, "LATTE-default-no-addons"),
                _FakeInvoiceItem("ITEM-ROW-2", "CAPP", "CAPP", 1, "CAPP-default-no-addons"),
            ],
            [
                {"item": "LATTE", "qty": 1},
                {"item": "CAPP", "qty": 1},
                {"item": "TEA", "qty": 1},
            ],
        )
        self.assertEqual(self._kot_lines(previous, current), ({"TEA": 1}, {}))

    def test_keyless_client_rows_keep_comment_matched_lines(self):
        previous, current = self._sync(
            [
                _FakeInvoiceItem("ITEM-ROW-1", "LATTE", "LATTE", 1, None, comment="hot"),
                _FakeInvoiceItem("ITEM-ROW-2", "CAPP", "CAPP", 1, None),
            ],
            [
                {"item": "LATTE", "qty": 1, "comment": "hot"},
                {"item": "CAPP", "qty": 1},
                {"item": "TEA", "qty": 1},
            ],
        )
        self.assertEqual(self._kot_lines(previous, current), ({"TEA": 1}, {}))

    def test_desk_form_rows_with_only_a_name_are_not_repeated(self):
        """Desk rows carry a `name` but no key; a name is never a line identity."""
        previous, current = self._sync(
            [
                _FakeInvoiceItem("ITEM-ROW-1", "LATTE", "LATTE", 1, None),
                _FakeInvoiceItem("ITEM-ROW-2", "CAPP", "CAPP", 1, None),
            ],
            [
                {"item": "LATTE", "qty": 1, "name": "r1"},
                {"item": "CAPP", "qty": 1, "name": "r2"},
                {"item": "TEA", "qty": 1, "name": "r3"},
            ],
        )
        self.assertEqual(self._kot_lines(previous, current), ({"TEA": 1}, {}))

    def test_client_sending_only_one_of_two_lines_cancels_only_the_other(self):
        previous, current = self._sync(
            [
                _FakeInvoiceItem("ITEM-ROW-1", "LATTE", "LATTE", 1, "LATTE|||15||0"),
                _FakeInvoiceItem("ITEM-ROW-2", "CAPP", "CAPP", 1, "CAPP|||15||0"),
            ],
            [{"item": "LATTE", "qty": 1, "reservation_line_key": "LATTE-default-no-addons"}],
        )
        self.assertEqual(self._kot_lines(previous, current), ({}, {"CAPP": 1}))

    def test_same_item_lines_match_by_comment_regardless_of_client_order(self):
        previous, current = self._sync(
            [
                _FakeInvoiceItem("ITEM-ROW-1", "LATTE", "LATTE", 1, "A", comment="hot"),
                _FakeInvoiceItem("ITEM-ROW-2", "LATTE", "LATTE", 1, "B", comment="iced"),
            ],
            [
                {"item": "LATTE", "qty": 1, "comment": "iced", "reservation_line_key": "X"},
                {"item": "LATTE", "qty": 2, "comment": "hot", "reservation_line_key": "Y"},
            ],
        )
        self.assertEqual(current[0]["reservation_line_key"], "B")
        self.assertEqual(current[1]["reservation_line_key"], "A")
        self.assertEqual(self._kot_lines(previous, current), ({"LATTE": 1}, {}))

    def test_changed_instruction_on_a_same_item_line_is_cancel_plus_new(self):
        previous, current = self._sync(
            [_FakeInvoiceItem("ITEM-ROW-1", "LATTE", "LATTE", 1, "A", comment="hot")],
            [{"item": "LATTE", "qty": 1, "comment": "iced", "reservation_line_key": "B"}],
        )
        self.assertEqual(self._kot_lines(previous, current), ({"LATTE": 1}, {"LATTE": 1}))

    def test_same_key_with_changed_comment_keeps_todays_behaviour(self):
        previous, current = self._sync(
            [_FakeInvoiceItem("ITEM-ROW-1", "LATTE", "LATTE", 1, "A", comment="hot")],
            [{"item": "LATTE", "qty": 1, "comment": "iced", "reservation_line_key": "A"}],
        )
        self.assertEqual(self._kot_lines(previous, current), ({}, {}))

    def test_added_second_line_of_the_same_item_is_a_new_line(self):
        previous, current = self._sync(
            [_FakeInvoiceItem("ITEM-ROW-1", "LATTE", "LATTE", 1, "LATTE|||15||0")],
            [
                {"item": "LATTE", "qty": 1, "reservation_line_key": "LATTE|||15||0"},
                {"item": "LATTE", "qty": 1, "reservation_line_key": "LATTE-default-no-addons"},
            ],
        )
        self.assertEqual(self._kot_lines(previous, current), ({"LATTE": 1}, {}))

    def test_keyless_client_row_without_comment_keeps_the_saved_line_key(self):
        previous, current = self._sync(
            [_FakeInvoiceItem("ITEM-ROW-1", "LATTE", "LATTE", 1, "A", comment="hot")],
            [{"item": "LATTE", "qty": 1}],
        )
        self.assertEqual(current[0]["reservation_line_key"], "A")
        self.assertEqual(self._kot_lines(previous, current), ({}, {}))

    def test_legacy_backfill_never_steals_a_key_already_held_by_another_line(self):
        previous, _ = self._sync(
            [
                _FakeInvoiceItem("ITEM-ROW-1", "Biryani", "Biryani", 1, "LINE-A"),
                _FakeInvoiceItem("ITEM-ROW-2", "Biryani", "Biryani", 1, None),
            ],
            [{"item": "Biryani", "qty": 1, "reservation_line_key": "LINE-A"}],
        )
        self.assertEqual([p["reservation_line_key"] for p in previous], ["LINE-A", None])
