# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# See license.txt
#
# Phase 3.8: customer-safe ordering API tests. These are unit tests against
# mocked frappe calls (matching the existing test_ury_order.py / test_api.py
# convention) rather than full integration tests against a live site —
# integration coverage (scan table -> order -> KOT -> order again -> same
# invoice updated -> incremental KOT) should be run against a provisioned
# bench as part of this track's acceptance criteria.

import base64
import hmac
import hashlib
import unittest
from contextlib import ExitStack
from unittest.mock import patch, MagicMock

import frappe

from ury.ury.api.ury_stock_policy import StockPolicy
from ury.ury.api.self_ordering import (
    _guest_quantity,
    _linked_item_options,
    get_customer_availability,
    _verify_qr_token,
    _sign,
    add_customer_items,
    assign_device_table,
    get_customer_order,
    request_bill,
    create_payment_request,
    get_payment_status,
    share_payment_link,
    register_communication_provider,
)


MOD = "ury.ury.api.self_ordering"


class TestQRTokenRoundtrip(unittest.TestCase):
    @patch(f"{MOD}.frappe.db.get_value")
    @patch(f"{MOD}.frappe.db.exists")
    @patch(f"{MOD}.frappe.get_doc")
    @patch(f"{MOD}._get_profile_secret")
    def test_verify_qr_token_valid_table_token(self, mock_secret, mock_get_doc, mock_exists, mock_get_value):
        secret = "test-secret"
        mock_secret.return_value = secret
        mock_exists.return_value = True

        profile_doc = MagicMock()
        profile_doc.enabled = 1
        profile_doc.enable_qr_table_ordering = 1
        profile_doc.branch = "Branch A"
        mock_get_doc.return_value = profile_doc
        # U11 fix: _verify_qr_token() now independently re-checks the
        # table's own branch against the profile's branch (defense-in-depth
        # matching the device-table-assignment path) -- same branch here,
        # so the token is valid.
        mock_get_value.return_value = "Branch A"

        payload = "Profile A|Table 7"
        signature = _sign(payload, secret)
        raw = f"{payload}|{signature}"
        token = base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")

        profile, table, source = _verify_qr_token(token)
        self.assertEqual(profile, profile_doc)
        self.assertEqual(table, "Table 7")
        self.assertEqual(source, "QR Table")
        mock_get_value.assert_called_once_with("URY Table", "Table 7", "branch")

    @patch(f"{MOD}.frappe.db.get_value")
    @patch(f"{MOD}.frappe.db.exists")
    @patch(f"{MOD}.frappe.get_doc")
    @patch(f"{MOD}._get_profile_secret")
    def test_verify_qr_token_cross_branch_table_rejected(self, mock_secret, mock_get_doc, mock_exists, mock_get_value):
        """A correctly-signed token whose table belongs to a DIFFERENT
        branch than the profile's own branch must still be rejected -- this
        is the exact live-verified U11 bypass (a leaked/forged token for
        the wrong branch's table)."""
        secret = "test-secret"
        mock_secret.return_value = secret
        mock_exists.return_value = True

        profile_doc = MagicMock()
        profile_doc.enabled = 1
        profile_doc.enable_qr_table_ordering = 1
        profile_doc.branch = "Branch A"
        mock_get_doc.return_value = profile_doc
        mock_get_value.return_value = "Branch B"  # table belongs to a different branch

        payload = "Profile A|Table 7"
        signature = _sign(payload, secret)
        raw = f"{payload}|{signature}"
        token = base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")

        with self.assertRaises(frappe.ValidationError):
            _verify_qr_token(token)

    @patch(f"{MOD}._get_profile_secret")
    def test_verify_qr_token_bad_signature_rejected(self, mock_secret):
        mock_secret.return_value = "test-secret"
        payload = "Profile A|Table 7"
        raw = f"{payload}|deadbeef"
        token = base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")

        with self.assertRaises(frappe.PermissionError):
            _verify_qr_token(token)

    def test_verify_qr_token_malformed_rejected(self):
        with self.assertRaises(frappe.PermissionError):
            _verify_qr_token("not-a-valid-token")


class TestAddCustomerItemsAppendOnly(unittest.TestCase):
    """The core Phase 3 safety guarantee: add_customer_items() only ever
    appends new rows and re-derives price server-side — it must never trust
    a client-supplied rate/tax/cost-center, and must never replace existing
    invoice.items wholesale."""

    def setUp(self):
        # T3: reconcile_order_reservations() is now gated behind
        # get_branch_stock_policy(...).reservation_control_enabled. These
        # pre-existing tests all assert reservation-control-ON behavior, so
        # default the policy to enabled here; specific OFF/no-row tests
        # patch this again locally.
        patcher = patch(f"{MOD}.get_branch_stock_policy", return_value=StockPolicy(True, False, False))
        patcher.start()
        self.addCleanup(patcher.stop)
        # Reservation control off branches run the sellable check instead;
        # default it to sellable so the OFF tests below only exercise their own path.
        patcher = patch(
            f"{MOD}.get_item_availability",
            return_value={"sellable": True, "available_qty": 4, "reason_code": "AVAILABLE"},
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def _session_doc(self, table="Table 7", invoice=None, source="QR Table"):
        session = MagicMock()
        session.table = table
        session.invoice = invoice
        session.source = source
        session.device = None
        session.name = "SESSION-1"
        session.ordering_profile = "Profile A"
        return session

    @patch(f"{MOD}.kot_execute")
    @patch(f"{MOD}.price_items_for_invoice")
    @patch(f"{MOD}._resolve_or_create_pos_invoice")
    @patch(f"{MOD}.resolve_restaurant_menu")
    @patch(f"{MOD}.frappe.get_doc")
    @patch(f"{MOD}._resolve_session")
    @patch(f"{MOD}.frappe.db.exists")
    @patch(f"{MOD}.frappe.db.set_value")
    @patch(f"{MOD}.frappe.db.get_value")
    @patch(f"{MOD}.frappe.set_user")
    @patch(f"{MOD}.reconcile_order_reservations")
    def test_add_customer_items_appends_without_clearing_existing(
        self, mock_reconcile, mock_set_user, mock_db_get_value, mock_db_set_value, mock_db_exists, mock_resolve_session, mock_get_doc,
        mock_resolve_menu, mock_resolve_invoice, mock_price_items, mock_kot,
    ):
        mock_db_exists.return_value = True  # Administrator already mapped to the branch
        session = self._session_doc(invoice="POS-INV-100")
        mock_resolve_session.return_value = session

        profile = MagicMock()
        profile.enabled = 1
        profile.allow_add_to_running_table = 1
        profile.branch = "Branch A"
        profile.pos_profile = "POS Profile A"
        profile.default_customer = "Walk-in Customer"

        pos_profile_doc = MagicMock()
        pos_profile_doc.payments = [MagicMock(mode_of_payment="Cash")]

        def get_doc_side_effect(doctype, name=None):
            if doctype == "URY Self Ordering Profile":
                return profile
            if doctype == "POS Profile":
                return pos_profile_doc
            return MagicMock()

        mock_get_doc.side_effect = get_doc_side_effect

        mock_resolve_menu.return_value = {"items": [{"item": "Biryani"}, {"item": "Sandwich"}]}

        existing_row = MagicMock(item_code="Biryani", item_name="Biryani", qty=2)
        invoice = MagicMock()
        invoice.customer = "Walk-in Customer"
        invoice.items = [existing_row]
        invoice.invoice_created = 1
        invoice.invoice_printed = 0
        invoice.restaurant_table = "Table 7"
        invoice.branch = "Branch A"
        invoice.selling_price_list = "Standard Selling"
        invoice.grand_total = 300
        invoice.name = "POS-INV-100"

        # Real Frappe Document.append() mutates the child table list —
        # mirror that here so the post-append aggregation this test exists
        # to verify (current_items_for_kot) actually sees the new row,
        # instead of silently no-op'ing the way a bare MagicMock().append
        # would.
        def append_side_effect(fieldname, row_dict):
            if fieldname == "items":
                invoice.items.append(MagicMock(item_code=row_dict["item_code"], item_name=row_dict["item_name"], qty=row_dict["qty"]))
        invoice.append.side_effect = append_side_effect

        mock_resolve_invoice.return_value = (invoice, "POS-INV-100")

        priced_sandwich = {"item_code": "Sandwich", "item_name": "Sandwich", "qty": 1, "comment": "",
                            "rate": 120, "price_list_rate": 120, "base_price_list_rate": 120, "cost_center": "CC"}
        mock_price_items.return_value = [priced_sandwich]

        mock_db_get_value.return_value = "Menu A"

        result = add_customer_items("session-token", [{"item": "Sandwich", "qty": 1}])

        # Existing rows were never cleared/replaced.
        self.assertIn(existing_row, invoice.items)
        # New row appended, not merged/overwritten.
        invoice.append.assert_any_call("items", priced_sandwich)
        # Server re-derives price via price_items_for_invoice — client qty/item
        # only, no client-supplied rate ever reaches invoice construction.
        mock_price_items.assert_called_once()
        called_items = mock_price_items.call_args[0][0]
        self.assertEqual(called_items, [{"item": "Sandwich", "item_name": "Sandwich", "qty": 1.0, "comment": ""}])
        # KOT still invoked (existing kitchen pipeline untouched) — and
        # crucially, current_items passed to it is the FULL aggregated
        # per-item state (old Biryani row + new Sandwich row), not just the
        # newly-added items. kot_execute's own diff (compare_two_array)
        # treats anything present in previous_items but absent from
        # current_items as removed/cancelled — passing only the new items
        # would make it think the pre-existing Biryani was cancelled.
        mock_kot.assert_called_once()
        kot_args = mock_kot.call_args[0]
        current_items_arg = kot_args[3]
        current_by_item = {row["item_code"]: row["qty"] for row in current_items_arg}
        self.assertEqual(current_by_item, {"Biryani": 2, "Sandwich": 1})
        invoice.save.assert_called_once_with(ignore_permissions=True)

    @patch(f"{MOD}.kot_execute")
    @patch(f"{MOD}.price_items_for_invoice")
    @patch(f"{MOD}._resolve_or_create_pos_invoice")
    @patch(f"{MOD}.resolve_restaurant_menu")
    @patch(f"{MOD}.frappe.get_doc")
    @patch(f"{MOD}._resolve_session")
    @patch(f"{MOD}.frappe.db.exists")
    @patch(f"{MOD}.frappe.db.set_value")
    @patch(f"{MOD}.frappe.db.get_value")
    @patch(f"{MOD}.frappe.set_user")
    @patch(f"{MOD}.get_branch_stock_policy")
    @patch(f"{MOD}.reconcile_order_reservations")
    def test_add_customer_items_skips_reconciliation_when_reservation_control_disabled(
        self, mock_reconcile, mock_get_branch_stock_policy, mock_set_user, mock_db_get_value, mock_db_set_value,
        mock_db_exists, mock_resolve_session, mock_get_doc, mock_resolve_menu, mock_resolve_invoice,
        mock_price_items, mock_kot,
    ):
        """T3: Tier 1 (or any branch with reservation_control_enabled=False)
        must skip reconcile_order_reservations() entirely from the
        self-ordering call site too -- no reservation row, no side effects."""
        mock_get_branch_stock_policy.return_value = StockPolicy(False, False, False)
        mock_db_exists.return_value = True
        session = self._session_doc(invoice="POS-INV-100")
        mock_resolve_session.return_value = session

        profile = MagicMock()
        profile.enabled = 1
        profile.allow_add_to_running_table = 1
        profile.branch = "Branch A"
        profile.pos_profile = "POS Profile A"
        profile.default_customer = "Walk-in Customer"

        pos_profile_doc = MagicMock()
        pos_profile_doc.payments = [MagicMock(mode_of_payment="Cash")]

        def get_doc_side_effect(doctype, name=None):
            if doctype == "URY Self Ordering Profile":
                return profile
            if doctype == "POS Profile":
                return pos_profile_doc
            return MagicMock()

        mock_get_doc.side_effect = get_doc_side_effect
        mock_resolve_menu.return_value = {"items": [{"item": "Biryani"}, {"item": "Sandwich"}]}

        existing_row = MagicMock(item_code="Biryani", item_name="Biryani", qty=2)
        invoice = MagicMock()
        invoice.customer = "Walk-in Customer"
        invoice.items = [existing_row]
        invoice.invoice_created = 1
        invoice.invoice_printed = 0
        invoice.restaurant_table = "Table 7"
        invoice.branch = "Branch A"
        invoice.selling_price_list = "Standard Selling"
        invoice.grand_total = 300
        invoice.name = "POS-INV-100"

        def append_side_effect(fieldname, row_dict):
            if fieldname == "items":
                invoice.items.append(MagicMock(item_code=row_dict["item_code"], item_name=row_dict["item_name"], qty=row_dict["qty"]))
        invoice.append.side_effect = append_side_effect

        mock_resolve_invoice.return_value = (invoice, "POS-INV-100")

        priced_sandwich = {"item_code": "Sandwich", "item_name": "Sandwich", "qty": 1, "comment": "",
                            "rate": 120, "price_list_rate": 120, "base_price_list_rate": 120, "cost_center": "CC"}
        mock_price_items.return_value = [priced_sandwich]

        mock_db_get_value.return_value = "Menu A"

        add_customer_items("session-token", [{"item": "Sandwich", "qty": 1}])

        mock_reconcile.assert_not_called()
        invoice.save.assert_called_once_with(ignore_permissions=True)

    @patch(f"{MOD}.kot_execute")
    @patch(f"{MOD}.price_items_for_invoice")
    @patch(f"{MOD}._resolve_or_create_pos_invoice")
    @patch(f"{MOD}.resolve_restaurant_menu")
    @patch(f"{MOD}.frappe.get_doc")
    @patch(f"{MOD}._resolve_session")
    @patch(f"{MOD}.frappe.db.exists")
    @patch(f"{MOD}.frappe.db.set_value")
    @patch(f"{MOD}.frappe.db.get_value")
    @patch(f"{MOD}.frappe.set_user")
    @patch(f"{MOD}.get_branch_stock_policy")
    @patch(f"{MOD}.reconcile_order_reservations")
    def test_add_customer_items_skips_reconciliation_for_branch_with_no_policy_row(
        self, mock_reconcile, mock_get_branch_stock_policy, mock_set_user, mock_db_get_value, mock_db_set_value,
        mock_db_exists, mock_resolve_session, mock_get_doc, mock_resolve_menu, mock_resolve_invoice,
        mock_price_items, mock_kot,
    ):
        """A branch with no `URY Branch Stock Policy` row resolves to
        POLICY_ALL_OFF (T1 fail-closed default) -- must behave identically
        to the explicit-OFF case above."""
        mock_get_branch_stock_policy.return_value = StockPolicy(False, False, False)
        mock_db_exists.return_value = True
        session = self._session_doc(invoice="POS-INV-100")
        mock_resolve_session.return_value = session

        profile = MagicMock()
        profile.enabled = 1
        profile.allow_add_to_running_table = 1
        profile.branch = "Untouched Branch"
        profile.pos_profile = "POS Profile A"
        profile.default_customer = "Walk-in Customer"

        pos_profile_doc = MagicMock()
        pos_profile_doc.payments = [MagicMock(mode_of_payment="Cash")]

        def get_doc_side_effect(doctype, name=None):
            if doctype == "URY Self Ordering Profile":
                return profile
            if doctype == "POS Profile":
                return pos_profile_doc
            return MagicMock()

        mock_get_doc.side_effect = get_doc_side_effect
        mock_resolve_menu.return_value = {"items": [{"item": "Biryani"}, {"item": "Sandwich"}]}

        existing_row = MagicMock(item_code="Biryani", item_name="Biryani", qty=2)
        invoice = MagicMock()
        invoice.customer = "Walk-in Customer"
        invoice.items = [existing_row]
        invoice.invoice_created = 1
        invoice.invoice_printed = 0
        invoice.restaurant_table = "Table 7"
        invoice.branch = "Untouched Branch"
        invoice.selling_price_list = "Standard Selling"
        invoice.grand_total = 300
        invoice.name = "POS-INV-100"

        def append_side_effect(fieldname, row_dict):
            if fieldname == "items":
                invoice.items.append(MagicMock(item_code=row_dict["item_code"], item_name=row_dict["item_name"], qty=row_dict["qty"]))
        invoice.append.side_effect = append_side_effect

        mock_resolve_invoice.return_value = (invoice, "POS-INV-100")

        priced_sandwich = {"item_code": "Sandwich", "item_name": "Sandwich", "qty": 1, "comment": "",
                            "rate": 120, "price_list_rate": 120, "base_price_list_rate": 120, "cost_center": "CC"}
        mock_price_items.return_value = [priced_sandwich]

        mock_db_get_value.return_value = "Menu A"

        add_customer_items("session-token", [{"item": "Sandwich", "qty": 1}])

        mock_reconcile.assert_not_called()
        invoice.save.assert_called_once_with(ignore_permissions=True)

    @patch(f"{MOD}.kot_execute")
    @patch(f"{MOD}.price_items_for_invoice")
    @patch(f"{MOD}._resolve_or_create_pos_invoice")
    @patch(f"{MOD}.resolve_restaurant_menu")
    @patch(f"{MOD}.frappe.get_doc")
    @patch(f"{MOD}._resolve_session")
    @patch(f"{MOD}.frappe.db.exists")
    @patch(f"{MOD}.frappe.db.set_value")
    @patch(f"{MOD}.frappe.db.get_value")
    @patch(f"{MOD}.frappe.set_user")
    @patch(f"{MOD}.reconcile_order_reservations")
    def test_add_customer_items_sets_restaurant_table_on_new_invoice(
        self, mock_reconcile, mock_set_user, mock_db_get_value, mock_db_set_value, mock_db_exists, mock_resolve_session, mock_get_doc,
        mock_resolve_menu, mock_resolve_invoice, mock_price_items, mock_kot,
    ):
        """_resolve_or_create_pos_invoice() never sets restaurant_table on a
        brand-new invoice (that's the caller's job, same as sync_order()
        does it). Without add_customer_items() also doing it, a SECOND call
        for the same table can't find the first call's invoice by name --
        confirmed live: two invoices got created for one table/session
        instead of the running order being updated once."""
        mock_db_exists.return_value = True
        session = self._session_doc(table="Table 9", invoice=None)
        mock_resolve_session.return_value = session

        profile = MagicMock()
        profile.enabled = 1
        profile.allow_add_to_running_table = 1
        profile.branch = "Branch A"
        profile.pos_profile = "POS Profile A"
        profile.default_customer = "Walk-in Customer"

        pos_profile_doc = MagicMock()
        pos_profile_doc.payments = [MagicMock(mode_of_payment="Cash")]

        def get_doc_side_effect(doctype, name=None):
            if doctype == "URY Self Ordering Profile":
                return profile
            if doctype == "POS Profile":
                return pos_profile_doc
            return MagicMock()

        mock_get_doc.side_effect = get_doc_side_effect
        mock_resolve_menu.return_value = {"items": [{"item": "Biryani"}]}
        mock_get_all_patch = patch(f"{MOD}.frappe.get_all", return_value=[])
        mock_get_all_patch.start()
        self.addCleanup(mock_get_all_patch.stop)

        # Brand-new invoice: restaurant_table starts unset, exactly as
        # _resolve_or_create_pos_invoice() actually leaves it.
        new_invoice = MagicMock()
        new_invoice.customer = None
        new_invoice.items = []
        new_invoice.invoice_created = 0
        new_invoice.invoice_printed = 0
        new_invoice.restaurant_table = None
        new_invoice.branch = "Branch A"
        new_invoice.selling_price_list = "Standard Selling"
        new_invoice.grand_total = 100
        new_invoice.name = "POS-INV-NEW"
        mock_resolve_invoice.return_value = (new_invoice, None)
        mock_price_items.return_value = [{"item_code": "Biryani", "item_name": "Biryani", "qty": 1,
                                           "comment": "", "rate": 100, "price_list_rate": 100,
                                           "base_price_list_rate": 100, "cost_center": "CC"}]

        add_customer_items("session-token", [{"item": "Biryani", "qty": 1}])

        self.assertEqual(new_invoice.restaurant_table, "Table 9")

    @patch(f"{MOD}.kot_execute")
    @patch(f"{MOD}.price_items_for_invoice")
    @patch(f"{MOD}._resolve_or_create_pos_invoice")
    @patch(f"{MOD}.resolve_restaurant_menu")
    @patch(f"{MOD}.frappe.get_doc")
    @patch(f"{MOD}._resolve_session")
    @patch(f"{MOD}.frappe.db.exists")
    @patch(f"{MOD}.frappe.db.set_value")
    @patch(f"{MOD}.frappe.db.get_value")
    @patch(f"{MOD}.frappe.set_user")
    @patch(f"{MOD}.reconcile_order_reservations")
    def test_add_customer_items_aggregates_past_item_for_repeated_item_code(
        self, mock_reconcile, mock_set_user, mock_db_get_value, mock_db_set_value, mock_db_exists, mock_resolve_session, mock_get_doc,
        mock_resolve_menu, mock_resolve_invoice, mock_price_items, mock_kot,
    ):
        """Live-testing finding: add_customer_items() always appends a NEW
        row rather than merging into an existing same-item_code row, so an
        invoice routinely ends up with MULTIPLE separate rows for the same
        item_code after a few rounds. past_item (previous_items for
        kot_execute) must aggregate those by item_code, the same way
        current_items_for_kot already does -- otherwise kot_execute's
        compare_two_array(), which assumes one row per item_code on each
        side, generates a bogus cancellation KOT for an item nobody
        cancelled. Confirmed live: ordering a second, different item on an
        invoice that already had two separate Biryani rows produced a
        spurious "Partially cancelled" KOT referencing Biryani."""
        mock_db_exists.return_value = True
        session = self._session_doc(invoice="POS-INV-100")
        mock_resolve_session.return_value = session

        profile = MagicMock()
        profile.enabled = 1
        profile.allow_add_to_running_table = 1
        profile.branch = "Branch A"
        profile.pos_profile = "POS Profile A"
        profile.default_customer = "Walk-in Customer"

        pos_profile_doc = MagicMock()
        pos_profile_doc.payments = [MagicMock(mode_of_payment="Cash")]

        def get_doc_side_effect(doctype, name=None, **kwargs):
            if doctype == "URY Self Ordering Profile":
                return profile
            if doctype == "POS Profile":
                return pos_profile_doc
            return MagicMock()

        mock_get_doc.side_effect = get_doc_side_effect
        mock_resolve_menu.return_value = {"items": [{"item": "Biryani"}, {"item": "Sandwich"}]}

        # Two SEPARATE Biryani rows already on the invoice (from two earlier
        # add_customer_items() calls) -- this is the realistic pre-existing
        # state that exposed the bug.
        existing_row_1 = MagicMock(item_code="Biryani", item_name="Biryani", qty=1)
        existing_row_2 = MagicMock(item_code="Biryani", item_name="Biryani", qty=1)
        invoice = MagicMock()
        invoice.customer = "Walk-in Customer"
        invoice.items = [existing_row_1, existing_row_2]
        invoice.invoice_created = 1
        invoice.invoice_printed = 0
        invoice.restaurant_table = "Table 7"
        invoice.branch = "Branch A"
        invoice.selling_price_list = "Standard Selling"
        invoice.grand_total = 300
        invoice.name = "POS-INV-100"

        def append_side_effect(fieldname, row_dict):
            if fieldname == "items":
                invoice.items.append(MagicMock(item_code=row_dict["item_code"], item_name=row_dict["item_name"], qty=row_dict["qty"]))
        invoice.append.side_effect = append_side_effect

        mock_resolve_invoice.return_value = (invoice, "POS-INV-100")

        priced_sandwich = {"item_code": "Sandwich", "item_name": "Sandwich", "qty": 1, "comment": "",
                            "rate": 120, "price_list_rate": 120, "base_price_list_rate": 120, "cost_center": "CC"}
        mock_price_items.return_value = [priced_sandwich]
        mock_db_get_value.return_value = "Menu A"

        add_customer_items("session-token", [{"item": "Sandwich", "qty": 1}])

        kot_args = mock_kot.call_args[0]
        current_items_arg = kot_args[3]
        previous_items_arg = kot_args[4]

        # Both current and previous must show ONE aggregated Biryani entry
        # (qty=2), not two separate qty=1 entries -- symmetry is the fix.
        current_by_item = {row["item_code"]: row["qty"] for row in current_items_arg}
        previous_by_item = {row["item_code"]: row["qty"] for row in previous_items_arg}
        self.assertEqual(current_by_item, {"Biryani": 2, "Sandwich": 1})
        self.assertEqual(previous_by_item, {"Biryani": 2})
        # Exactly one entry per item_code on each side -- not two Biryani rows.
        self.assertEqual(len(previous_items_arg), 1)

    @patch(f"{MOD}.kot_execute")
    @patch(f"{MOD}.price_items_for_invoice")
    @patch(f"{MOD}._resolve_or_create_pos_invoice")
    @patch(f"{MOD}.resolve_restaurant_menu")
    @patch(f"{MOD}.frappe.get_doc")
    @patch(f"{MOD}._resolve_session")
    @patch(f"{MOD}.frappe.db.exists")
    @patch(f"{MOD}.frappe.db.set_value")
    @patch(f"{MOD}.frappe.db.get_value")
    @patch(f"{MOD}.frappe.set_user")
    @patch(f"{MOD}.reconcile_order_reservations")
    def test_add_customer_items_kot_failure_raises_instead_of_swallowing(
        self, mock_reconcile, mock_set_user, mock_db_get_value, mock_db_set_value, mock_db_exists, mock_resolve_session, mock_get_doc,
        mock_resolve_menu, mock_resolve_invoice, mock_price_items, mock_kot,
    ):
        """Same class of bug as sa-post-373-review-fixes Blocker 2 in
        sync_order(): add_customer_items() saved the invoice, then called
        kot_execute() inside a bare try/except that only logged the
        exception via frappe.log_error() and returned normally. That let a
        QR self-order be fully accepted (invoice saved, customer sees a
        confirmation) while the kitchen silently never received one or more
        items. kot_execute() failures must now propagate out of
        add_customer_items() instead of being swallowed."""
        mock_db_exists.return_value = True
        session = self._session_doc(invoice="POS-INV-100")
        mock_resolve_session.return_value = session

        profile = MagicMock()
        profile.enabled = 1
        profile.allow_add_to_running_table = 1
        profile.branch = "Branch A"
        profile.pos_profile = "POS Profile A"
        profile.default_customer = "Walk-in Customer"

        pos_profile_doc = MagicMock()
        pos_profile_doc.payments = [MagicMock(mode_of_payment="Cash")]

        def get_doc_side_effect(doctype, name=None, **kwargs):
            if doctype == "URY Self Ordering Profile":
                return profile
            if doctype == "POS Profile":
                return pos_profile_doc
            return MagicMock()

        mock_get_doc.side_effect = get_doc_side_effect
        mock_resolve_menu.return_value = {"items": [{"item": "Sandwich"}]}

        existing_row = MagicMock(item_code="Biryani", item_name="Biryani", qty=2)
        invoice = MagicMock()
        invoice.customer = "Walk-in Customer"
        invoice.items = [existing_row]
        invoice.invoice_created = 1
        invoice.invoice_printed = 0
        invoice.restaurant_table = "Table 7"
        invoice.branch = "Branch A"
        invoice.selling_price_list = "Standard Selling"
        invoice.grand_total = 300
        invoice.name = "POS-INV-100"

        def append_side_effect(fieldname, row_dict):
            if fieldname == "items":
                invoice.items.append(MagicMock(item_code=row_dict["item_code"], item_name=row_dict["item_name"], qty=row_dict["qty"]))
        invoice.append.side_effect = append_side_effect

        mock_resolve_invoice.return_value = (invoice, "POS-INV-100")

        priced_sandwich = {"item_code": "Sandwich", "item_name": "Sandwich", "qty": 1, "comment": "",
                            "rate": 120, "price_list_rate": 120, "base_price_list_rate": 120, "cost_center": "CC"}
        mock_price_items.return_value = [priced_sandwich]
        mock_db_get_value.return_value = "Menu A"

        # kot_execute() blows up -- e.g. KOT routing/printer failure.
        mock_kot.side_effect = Exception("kitchen printer offline")

        with patch(f"{MOD}.frappe.log_error") as mock_log_error:
            with self.assertRaises(frappe.ValidationError):
                add_customer_items("session-token", [{"item": "Sandwich", "qty": 1}])

        # Still logged for diagnostics -- re-raising must not drop the log.
        mock_log_error.assert_called_once()
        # The invoice was saved before the KOT call -- the fix relies on the
        # exception propagating out of the whitelisted endpoint so Frappe
        # rolls back the whole request, not on add_customer_items() itself
        # undoing the save.
        invoice.save.assert_called_once_with(ignore_permissions=True)

    @patch(f"{MOD}.kot_execute")
    @patch(f"{MOD}.price_items_for_invoice")
    @patch(f"{MOD}._resolve_or_create_pos_invoice")
    @patch(f"{MOD}.resolve_restaurant_menu")
    @patch(f"{MOD}.frappe.get_doc")
    @patch(f"{MOD}._resolve_session")
    @patch(f"{MOD}.frappe.db.exists")
    @patch(f"{MOD}.frappe.db.set_value")
    @patch(f"{MOD}.frappe.db.get_value")
    @patch(f"{MOD}.frappe.set_user")
    @patch(f"{MOD}.reconcile_order_reservations")
    def test_add_customer_items_calls_reservation_gate_for_available_item(
        self, mock_reconcile, mock_set_user, mock_db_get_value, mock_db_set_value, mock_db_exists, mock_resolve_session, mock_get_doc,
        mock_resolve_menu, mock_resolve_invoice, mock_price_items, mock_kot,
    ):
        """The critical gap this covers: add_customer_items() must route
        through the SAME reconcile_order_reservations() gate sync_order()
        uses (ury_order.py ~L1644), so a self-order can never silently
        bypass the PLAN_EXHAUSTED / FG_OUT_OF_STOCK / NOT_PRODUCED /
        DEPARTMENT_DISABLED availability checks main POS/Captain POS now
        enforce. When the item is available (no rejection raised), the add
        proceeds unchanged: invoice is saved and KOT is generated."""
        mock_db_exists.return_value = True
        session = self._session_doc(invoice="POS-INV-100")
        mock_resolve_session.return_value = session

        profile = MagicMock()
        profile.enabled = 1
        profile.allow_add_to_running_table = 1
        profile.branch = "Branch A"
        profile.pos_profile = "POS Profile A"
        profile.default_customer = "Walk-in Customer"

        pos_profile_doc = MagicMock()
        pos_profile_doc.payments = [MagicMock(mode_of_payment="Cash")]

        def get_doc_side_effect(doctype, name=None):
            if doctype == "URY Self Ordering Profile":
                return profile
            if doctype == "POS Profile":
                return pos_profile_doc
            return MagicMock()

        mock_get_doc.side_effect = get_doc_side_effect
        mock_resolve_menu.return_value = {"items": [{"item": "Biryani"}]}

        invoice = MagicMock()
        invoice.customer = "Walk-in Customer"
        invoice.items = []
        invoice.invoice_created = 1
        invoice.invoice_printed = 0
        invoice.restaurant_table = "Table 7"
        invoice.branch = "Branch A"
        invoice.company = "Test Company"
        invoice.selling_price_list = "Standard Selling"
        invoice.grand_total = 100
        invoice.name = "POS-INV-100"
        invoice.append.side_effect = lambda fieldname, row_dict: invoice.items.append(
            MagicMock(item_code=row_dict.get("item_code"), item_name=row_dict.get("item_name"), qty=row_dict.get("qty"))
        ) if fieldname == "items" else None
        mock_resolve_invoice.return_value = (invoice, "POS-INV-100")

        priced_biryani = {"item_code": "Biryani", "item_name": "Biryani", "qty": 1, "comment": "",
                           "rate": 100, "price_list_rate": 100, "base_price_list_rate": 100, "cost_center": "CC"}
        mock_price_items.return_value = [priced_biryani]
        mock_db_get_value.return_value = "Menu A"
        mock_reconcile.return_value = None  # available -- no rejection

        add_customer_items("session-token", [{"item": "Biryani", "qty": 1}])

        # The gate was invoked before the invoice was mutated/saved, with
        # the same shapes sync_order() passes: accepted_items in
        # {"item": ..., "qty": ...} form, previous_items in
        # {"item_code": ..., "qty": ...} form.
        mock_reconcile.assert_called_once()
        _, kwargs = mock_reconcile.call_args
        self.assertEqual(kwargs["order_ref"], "POS-INV-100")
        self.assertEqual(kwargs["accepted_items"], [{"item": "Biryani", "item_name": "Biryani", "qty": 1.0, "comment": ""}])
        self.assertEqual(kwargs["previous_items"], [])
        self.assertEqual(kwargs["branch"], "Branch A")
        self.assertEqual(kwargs["company"], "Test Company")

        invoice.save.assert_called_once_with(ignore_permissions=True)
        mock_kot.assert_called_once()

    @patch(f"{MOD}.kot_execute")
    @patch(f"{MOD}.price_items_for_invoice")
    @patch(f"{MOD}._resolve_or_create_pos_invoice")
    @patch(f"{MOD}.resolve_restaurant_menu")
    @patch(f"{MOD}.frappe.get_doc")
    @patch(f"{MOD}._resolve_session")
    @patch(f"{MOD}.frappe.db.exists")
    @patch(f"{MOD}.frappe.db.set_value")
    @patch(f"{MOD}.frappe.db.get_value")
    @patch(f"{MOD}.frappe.set_user")
    @patch(f"{MOD}.reconcile_order_reservations")
    def test_add_customer_items_rejects_unavailable_item_before_save_and_kot(
        self, mock_reconcile, mock_set_user, mock_db_get_value, mock_db_set_value, mock_db_exists, mock_resolve_session, mock_get_doc,
        mock_resolve_menu, mock_resolve_invoice, mock_price_items, mock_kot,
    ):
        """An item that is on the menu (menu resolution doesn't know about
        production/stock state) but unavailable per the reservation gate
        (PLAN_EXHAUSTED/FG_OUT_OF_STOCK/etc.) must be rejected with a clean
        customer-facing ValidationError, and the invoice must never be
        saved nor a KOT generated -- mirroring the pre-flight-before-any-
        mutation guarantee reconcile_order_reservations() already provides
        for sync_order()."""
        mock_db_exists.return_value = True
        session = self._session_doc(invoice="POS-INV-100")
        mock_resolve_session.return_value = session

        profile = MagicMock()
        profile.enabled = 1
        profile.allow_add_to_running_table = 1
        profile.branch = "Branch A"
        profile.pos_profile = "POS Profile A"
        profile.default_customer = "Walk-in Customer"

        pos_profile_doc = MagicMock()
        pos_profile_doc.payments = [MagicMock(mode_of_payment="Cash")]

        def get_doc_side_effect(doctype, name=None):
            if doctype == "URY Self Ordering Profile":
                return profile
            if doctype == "POS Profile":
                return pos_profile_doc
            return MagicMock()

        mock_get_doc.side_effect = get_doc_side_effect
        mock_resolve_menu.return_value = {"items": [{"item": "Biryani"}]}

        invoice = MagicMock()
        invoice.customer = "Walk-in Customer"
        invoice.items = []
        invoice.invoice_created = 1
        invoice.invoice_printed = 0
        invoice.restaurant_table = "Table 7"
        invoice.branch = "Branch A"
        invoice.company = "Test Company"
        invoice.selling_price_list = "Standard Selling"
        invoice.grand_total = 100
        invoice.name = "POS-INV-100"
        mock_resolve_invoice.return_value = (invoice, "POS-INV-100")
        mock_db_get_value.return_value = "Menu A"

        mock_reconcile.side_effect = frappe.ValidationError(
            "Biryani is not available for order (reason: PLAN_EXHAUSTED). Please refresh the menu."
        )

        with self.assertRaises(frappe.ValidationError):
            add_customer_items("session-token", [{"item": "Biryani", "qty": 1}])

        mock_reconcile.assert_called_once()
        price_items_for_invoice_called = mock_price_items.called
        self.assertFalse(price_items_for_invoice_called, "price_items_for_invoice() must not run once the gate rejects the line")
        invoice.save.assert_not_called()
        mock_kot.assert_not_called()

    @patch(f"{MOD}._resolve_session")
    def test_add_customer_items_rejects_item_not_on_menu(self, mock_resolve_session):
        session = self._session_doc(invoice="POS-INV-100")
        mock_resolve_session.return_value = session

        with patch(f"{MOD}.frappe.get_doc") as mock_get_doc, \
             patch(f"{MOD}.resolve_restaurant_menu") as mock_resolve_menu, \
             patch(f"{MOD}.frappe.set_user"):
            profile = MagicMock()
            profile.enabled = 1
            profile.allow_add_to_running_table = 1
            profile.branch = "Branch A"
            mock_get_doc.return_value = profile
            mock_resolve_menu.return_value = {"items": [{"item": "Biryani"}]}

            with self.assertRaises(frappe.ValidationError):
                add_customer_items("session-token", [{"item": "Not On Menu", "qty": 1}])

    @patch(f"{MOD}._resolve_session")
    def test_add_customer_items_rejects_when_running_table_addition_disabled(self, mock_resolve_session):
        session = self._session_doc(invoice="POS-INV-100")
        mock_resolve_session.return_value = session

        with patch(f"{MOD}.frappe.get_doc") as mock_get_doc:
            profile = MagicMock()
            profile.enabled = 1
            profile.allow_add_to_running_table = 0
            mock_get_doc.return_value = profile

            with self.assertRaises(frappe.ValidationError):
                add_customer_items("session-token", [{"item": "Biryani", "qty": 1}])

    @patch(f"{MOD}.frappe.get_all")
    @patch(f"{MOD}.frappe.set_user")
    @patch(f"{MOD}._resolve_session")
    def test_add_customer_items_rejects_joining_pre_existing_table_order(
        self, mock_resolve_session, mock_set_user, mock_get_all,
    ):
        """session.invoice is None on a session's first call even when the
        table already has an open invoice from staff or another session —
        allow_add_to_running_table=False must still block that join, not
        just block a session's own later calls."""
        session = self._session_doc(invoice=None)
        mock_resolve_session.return_value = session

        with patch(f"{MOD}.frappe.get_doc") as mock_get_doc:
            profile = MagicMock()
            profile.enabled = 1
            profile.allow_add_to_running_table = 0
            mock_get_doc.return_value = profile

            mock_get_all.return_value = [MagicMock(name="POS-INV-EXISTING")]

            with self.assertRaises(frappe.ValidationError):
                add_customer_items("session-token", [{"item": "Biryani", "qty": 1}])

            mock_get_all.assert_called_once()
            called_kwargs = mock_get_all.call_args.kwargs
            self.assertEqual(called_kwargs["or_filters"]["restaurant_table"], "Table 7")

    @patch(f"{MOD}.frappe.get_all")
    @patch(f"{MOD}._resolve_session")
    def test_add_customer_items_first_call_proceeds_when_table_free(
        self, mock_resolve_session, mock_get_all,
    ):
        """Same disabled-flag config, but no pre-existing invoice on the
        table — the new guard must not block a session's own first order."""
        session = self._session_doc(invoice=None)
        mock_resolve_session.return_value = session
        mock_get_all.return_value = []

        with patch(f"{MOD}.frappe.get_doc") as mock_get_doc, \
             patch(f"{MOD}.resolve_restaurant_menu") as mock_resolve_menu, \
             patch(f"{MOD}.frappe.set_user"):
            profile = MagicMock()
            profile.enabled = 1
            profile.allow_add_to_running_table = 0
            profile.branch = "Branch A"
            mock_get_doc.return_value = profile
            mock_resolve_menu.return_value = {"items": [{"item": "Biryani"}]}

            # No exception from the pre-existing-order guard itself; it will
            # fail further down on unmocked invoice-resolution internals,
            # which is fine — this test only asserts the guard we're fixing
            # doesn't false-positive on a session's own legitimate first order.
            with self.assertRaises(Exception) as ctx:
                add_customer_items("session-token", [{"item": "Biryani", "qty": 1}])
            self.assertNotIn("already has an order in progress", str(ctx.exception))


class TestRequestBill(unittest.TestCase):
    @patch(f"{MOD}.now_datetime")
    @patch(f"{MOD}.frappe.get_doc")
    @patch(f"{MOD}.frappe.db.exists")
    @patch(f"{MOD}._resolve_session")
    @patch(f"{MOD}.frappe.set_user")
    def test_request_bill_creates_service_request(self, mock_set_user, mock_resolve_session, mock_exists, mock_get_doc, mock_now):
        session = MagicMock()
        session.table = "Table 7"
        session.invoice = "POS-INV-100"
        session.name = "SESSION-1"
        session.ordering_profile = "Profile A"
        mock_resolve_session.return_value = session

        profile = MagicMock()
        profile.enable_request_bill = 1

        req = MagicMock()
        req.name = "SR-001"

        def get_doc_side_effect(arg, name=None):
            if isinstance(arg, dict):
                return req
            return profile

        mock_get_doc.side_effect = get_doc_side_effect
        mock_exists.return_value = False

        result = request_bill("session-token")

        req.insert.assert_called_once_with(ignore_permissions=True)
        self.assertEqual(result["status"], "Requested")

    @patch(f"{MOD}.frappe.db.exists")
    @patch(f"{MOD}.frappe.get_doc")
    @patch(f"{MOD}._resolve_session")
    @patch(f"{MOD}.frappe.set_user")
    def test_request_bill_idempotent_when_already_open(self, mock_set_user, mock_resolve_session, mock_get_doc, mock_exists):
        session = MagicMock()
        session.table = "Table 7"
        session.invoice = "POS-INV-100"
        session.name = "SESSION-1"
        session.ordering_profile = "Profile A"
        mock_resolve_session.return_value = session

        profile = MagicMock()
        profile.enable_request_bill = 1
        mock_get_doc.return_value = profile
        mock_exists.return_value = "SR-EXISTING"

        result = request_bill("session-token")
        self.assertEqual(result["status"], "Already Requested")
        self.assertEqual(result["request"], "SR-EXISTING")


class TestCreatePaymentRequest(unittest.TestCase):
    @patch("erpnext.accounts.doctype.payment_request.payment_request.make_payment_request")
    @patch(f"{MOD}.frappe.get_doc")
    @patch(f"{MOD}._resolve_session")
    @patch(f"{MOD}.frappe.set_user")
    def test_create_payment_request_never_trusts_client_amount(
        self, mock_set_user, mock_resolve_session, mock_get_doc, mock_make_pr,
    ):
        """The whitelisted signature is create_payment_request(session) --
        there is no amount/currency parameter at all, so a client literally
        cannot influence what gets charged; make_payment_request() derives
        the amount server-side from the POS Invoice itself."""
        session = MagicMock()
        session.invoice = "POS-INV-100"
        session.ordering_profile = "Profile A"
        mock_resolve_session.return_value = session

        profile = MagicMock()
        profile.enable_customer_payment = 1
        profile.enable_payment_link = 0

        invoice = MagicMock()
        invoice.docstatus = 0
        invoice.name = "POS-INV-100"

        def get_doc_side_effect(doctype, name=None):
            if doctype == "URY Self Ordering Profile":
                return profile
            if doctype == "POS Invoice":
                return invoice
            return MagicMock()

        mock_get_doc.side_effect = get_doc_side_effect

        pr = MagicMock()
        pr.name = "PR-001"
        pr.grand_total = 1293.72
        pr.currency = "INR"
        pr.status = "Draft"
        pr.get_payment_url.return_value = "https://pay.example/PR-001"
        mock_make_pr.return_value = pr

        result = create_payment_request("session-token")

        # dt/dn/amount all come from the session-resolved invoice, not from
        # any client-supplied argument (there isn't one to trust).
        mock_make_pr.assert_called_once_with(
            dt="POS Invoice", dn="POS-INV-100", submit_doc=1, mute_email=1,
            order_type="Shopping Cart", return_doc=1,
        )
        self.assertEqual(result["payment_request"], "PR-001")
        self.assertEqual(result["amount"], 1293.72)
        self.assertEqual(result["payment_url"], "https://pay.example/PR-001")

    @patch(f"{MOD}.frappe.get_doc")
    @patch(f"{MOD}._resolve_session")
    def test_create_payment_request_rejects_when_payment_disabled(self, mock_resolve_session, mock_get_doc):
        session = MagicMock()
        session.invoice = "POS-INV-100"
        mock_resolve_session.return_value = session

        profile = MagicMock()
        profile.enable_customer_payment = 0
        profile.enable_payment_link = 0
        mock_get_doc.return_value = profile

        with self.assertRaises(frappe.ValidationError):
            create_payment_request("session-token")

    @patch("erpnext.accounts.doctype.payment_request.payment_request.make_payment_request")
    @patch(f"{MOD}.frappe.get_doc")
    @patch(f"{MOD}._resolve_session")
    @patch(f"{MOD}.frappe.set_user")
    def test_create_payment_request_rejects_already_settled_invoice(
        self, mock_set_user, mock_resolve_session, mock_get_doc, mock_make_pr,
    ):
        session = MagicMock()
        session.invoice = "POS-INV-100"
        mock_resolve_session.return_value = session

        profile = MagicMock()
        profile.enable_customer_payment = 1
        profile.enable_payment_link = 0

        invoice = MagicMock()
        invoice.docstatus = 1  # already submitted/settled

        def get_doc_side_effect(doctype, name=None):
            if doctype == "URY Self Ordering Profile":
                return profile
            return invoice

        mock_get_doc.side_effect = get_doc_side_effect

        with self.assertRaises(frappe.ValidationError):
            create_payment_request("session-token")
        mock_make_pr.assert_not_called()

    @patch("erpnext.accounts.doctype.payment_request.payment_request.make_payment_request")
    @patch(f"{MOD}.frappe.log_error")
    @patch(f"{MOD}.frappe.get_doc")
    @patch(f"{MOD}._resolve_session")
    @patch(f"{MOD}.frappe.set_user")
    def test_create_payment_request_survives_missing_gateway(
        self, mock_set_user, mock_resolve_session, mock_get_doc, mock_log_error, mock_make_pr,
    ):
        """No Payment Gateway Account configured -> get_payment_url() raises.
        The Payment Request itself must still be returned (real, valid, just
        without a link) rather than the whole call failing."""
        session = MagicMock()
        session.invoice = "POS-INV-100"
        mock_resolve_session.return_value = session

        profile = MagicMock()
        profile.enable_customer_payment = 1
        profile.enable_payment_link = 0

        invoice = MagicMock()
        invoice.docstatus = 0
        invoice.name = "POS-INV-100"

        def get_doc_side_effect(doctype, name=None, **kwargs):
            # frappe.log_error()'s own internal frappe.get_doc(doctype="Error
            # Log", ...) call also passes through this same mocked
            # frappe.get_doc (it's patched at the module level) since the
            # missing-gateway path exercises that call — absorb its extra
            # kwargs (error=..., etc.) rather than modeling Error Log too.
            if doctype == "URY Self Ordering Profile":
                return profile
            if doctype == "Error Log":
                return MagicMock()
            return invoice

        mock_get_doc.side_effect = get_doc_side_effect

        pr = MagicMock()
        pr.name = "PR-002"
        pr.grand_total = 500
        pr.currency = "INR"
        pr.status = "Draft"
        pr.get_payment_url.side_effect = Exception("No payment gateway account configured")
        mock_make_pr.return_value = pr

        result = create_payment_request("session-token")
        self.assertEqual(result["payment_request"], "PR-002")
        self.assertIsNone(result["payment_url"])

    @patch("erpnext.accounts.doctype.payment_request.payment_request.make_payment_request")
    @patch(f"{MOD}.frappe.clear_messages")
    @patch(f"{MOD}.frappe.log_error")
    @patch(f"{MOD}.frappe.get_doc")
    @patch(f"{MOD}._resolve_session")
    @patch(f"{MOD}.frappe.set_user")
    def test_create_payment_request_reports_unconfigured_gateway_clearly(
        self, mock_set_user, mock_resolve_session, mock_get_doc, mock_log_error, mock_clear_messages, mock_make_pr,
    ):
        """Live-testing finding (two parts): for dt="POS Invoice", ERPNext's
        get_amount() only recognizes payments rows with type="Phone"
        matching a configured gateway account -- with none configured (true
        on a fresh bench with no real Payment Gateway Account set up),
        make_payment_request() itself throws "Payment Entry is already
        created", which reads as if the order were already paid. This must
        surface as a clear "not configured yet" exception message (part 1
        -- already covered before this fix). But live browser testing found
        a SECOND leak: ERPNext's own frappe.throw() inside make_payment_request
        queues that raw message via msgprint into frappe.local.message_log
        BEFORE we ever catch the exception -- so even though the exception
        object we raise is clean, the queued message survives and would
        still reach the client's _server_messages array alongside it. Part
        2: frappe.clear_messages() must be called to drop that queued
        message before re-throwing."""
        session = MagicMock()
        session.invoice = "POS-INV-100"
        mock_resolve_session.return_value = session

        profile = MagicMock()
        profile.enable_customer_payment = 1
        profile.enable_payment_link = 0

        invoice = MagicMock()
        invoice.docstatus = 0
        invoice.name = "POS-INV-100"

        def get_doc_side_effect(doctype, name=None, **kwargs):
            if doctype == "URY Self Ordering Profile":
                return profile
            return invoice

        mock_get_doc.side_effect = get_doc_side_effect
        mock_make_pr.side_effect = frappe.ValidationError("Payment Entry is already created")

        with self.assertRaises(frappe.ValidationError) as ctx:
            create_payment_request("session-token")
        self.assertIn("isn't set up", str(ctx.exception))
        self.assertNotIn("already created", str(ctx.exception))
        mock_clear_messages.assert_called_once()


class TestReuseOpenPaymentRequest(unittest.TestCase):
    """A second "Pay Online" on an unchanged bill must not create another request."""

    def pay_online(self, open_request, bill_amount=500, payments_recorded=(), default_gateway="Gateway A"):
        """Return the name of the request the guest gets."""
        session = MagicMock(invoice="POS-INV-100", ordering_profile="Profile A")
        docs = {
            "URY Self Ordering Profile": MagicMock(enable_customer_payment=1),
            "POS Invoice": MagicMock(docstatus=0),
            "Payment Request": MagicMock(),
        }
        docs["POS Invoice"].name = "POS-INV-100"
        docs["Payment Request"].name = "PR-OPEN"
        new_request = MagicMock()
        new_request.name = "PR-NEW"
        payment_request = "erpnext.accounts.doctype.payment_request.payment_request"

        with (
            patch(f"{MOD}._resolve_session", return_value=session),
            patch(f"{MOD}.frappe.set_user"),
            patch(f"{MOD}.frappe.get_doc", side_effect=lambda doctype, name=None: docs[doctype]),
            patch(f"{MOD}.frappe.db.get_value", return_value=open_request),
            patch(f"{payment_request}.get_amount", return_value=bill_amount),
            patch(f"{payment_request}.get_gateway_details", return_value=frappe._dict(name=default_gateway)),
            patch(f"{payment_request}.get_irequest_status", return_value=list(payments_recorded)),
            patch(f"{payment_request}.make_payment_request", return_value=new_request),
        ):
            return create_payment_request("session-token")["payment_request"]

    def open_request(self, channel="Email"):
        return frappe._dict(
            name="PR-OPEN",
            grand_total=500,
            payment_gateway_account="Gateway A",
            payment_account="Bank - U",
            payment_channel=channel,
        )

    def test_same_amount_reuses_the_open_request(self):
        self.assertEqual(self.pay_online(self.open_request()), "PR-OPEN")

    def test_new_request_when_none_is_open(self):
        self.assertEqual(self.pay_online(None), "PR-NEW")

    def test_new_request_when_the_bill_changed(self):
        self.assertEqual(self.pay_online(self.open_request(), bill_amount=700), "PR-NEW")

    def test_new_request_when_the_default_gateway_changed(self):
        self.assertEqual(self.pay_online(self.open_request(), default_gateway="Gateway B"), "PR-NEW")

    def test_phone_gateway_still_sends_a_new_prompt(self):
        self.assertEqual(self.pay_online(self.open_request(channel="Phone")), "PR-NEW")

    def test_recorded_payment_is_left_to_erpnext_to_refuse(self):
        self.assertEqual(self.pay_online(self.open_request(), payments_recorded=[{"name": "IR-1"}]), "PR-NEW")


class TestSharePaymentLink(unittest.TestCase):
    def tearDown(self):
        # Restore the default provider so other tests aren't affected by a
        # provider left registered by this test class.
        from ury.ury.api import self_ordering
        self_ordering._communication_provider = self_ordering._default_communication_provider

    @patch(f"{MOD}.frappe.get_doc")
    @patch(f"{MOD}.frappe.db.get_value")
    @patch(f"{MOD}._resolve_session")
    @patch(f"{MOD}.frappe.set_user")
    def test_share_payment_link_calls_registered_provider(
        self, mock_set_user, mock_resolve_session, mock_db_get_value, mock_get_doc,
    ):
        session = MagicMock()
        session.invoice = "POS-INV-100"
        session.ordering_profile = "Profile A"
        mock_resolve_session.return_value = session

        profile = MagicMock()
        profile.enable_payment_link = 1

        pr_doc = MagicMock()
        pr_doc.get_payment_url.return_value = "https://pay.example/PR-001"

        def get_doc_side_effect(doctype, name=None):
            if doctype == "URY Self Ordering Profile":
                return profile
            if doctype == "Payment Request":
                return pr_doc
            return MagicMock()

        mock_get_doc.side_effect = get_doc_side_effect
        # frappe.db.get_value(..., as_dict=True) returns a dot-accessible
        # frappe._dict in production (production code reads pr.name,
        # pr.grand_total) -- a plain dict would silently not exercise that.
        mock_db_get_value.return_value = frappe._dict({"name": "PR-001", "grand_total": 1293.72})

        sent = {}

        def fake_provider(recipient, message):
            sent["recipient"] = recipient
            sent["message"] = message

        register_communication_provider(fake_provider)

        result = share_payment_link("session-token", "+919876543210")

        self.assertEqual(result["status"], "Sent")
        self.assertEqual(sent["recipient"], "+919876543210")
        self.assertIn("1293.72", sent["message"])
        self.assertIn("https://pay.example/PR-001", sent["message"])

    @patch(f"{MOD}.frappe.get_doc")
    @patch(f"{MOD}._resolve_session")
    def test_share_payment_link_rejects_empty_recipient(self, mock_resolve_session, mock_get_doc):
        session = MagicMock()
        mock_resolve_session.return_value = session
        profile = MagicMock()
        profile.enable_payment_link = 1
        mock_get_doc.return_value = profile

        with self.assertRaises(frappe.ValidationError):
            share_payment_link("session-token", "")


class TestAssignDeviceTable(unittest.TestCase):
    """assign_device_table(): staff-PIN-authorized table binding for a
    shared/portable tablet (table_mode="Selectable"). Reuses _resolve_device
    and _open_session rather than reimplementing device/session handling."""

    def _profile(self, name="Profile A", branch="Branch A"):
        profile = MagicMock()
        profile.name = name
        profile.branch = branch
        profile.enable_product_detail_page = 1
        profile.show_item_images = 1
        profile.show_item_descriptions = 1
        profile.enable_item_notes = 1
        profile.enable_request_bill = 1
        profile.enable_customer_payment = 0
        profile.enable_payment_link = 0
        profile.enable_pay_at_counter = 1
        profile.allow_add_to_running_table = 1
        return profile

    @patch(f"{MOD}._open_session")
    @patch(f"{MOD}.frappe.db.exists")
    @patch(f"{MOD}.frappe.db.get_value")
    @patch(f"{MOD}._resolve_device")
    def test_assign_device_table_valid_pin_opens_session(
        self, mock_resolve_device, mock_db_get_value, mock_db_exists, mock_open_session,
    ):
        profile = self._profile()
        mock_resolve_device.return_value = (profile, None, "Kiosk", "DEVICE-1", "Tablet")

        def get_value_side_effect(doctype, name=None, fieldname=None):
            if doctype == "URY Ordering Device":
                return "Selectable"
            if doctype == "URY Self Ordering Profile":
                return "1234"
            if doctype == "URY Table":
                return "Branch A"
            return None

        mock_db_get_value.side_effect = get_value_side_effect
        mock_db_exists.return_value = True
        mock_open_session.return_value = ("raw-session-token", MagicMock())

        result = assign_device_table("DEVICE-1", "cred", "1234", "Table 7")

        self.assertEqual(result["session"], "raw-session-token")
        self.assertEqual(result["table"], "Table 7")
        mock_open_session.assert_called_once_with(profile, "Kiosk", "Table 7", "DEVICE-1")

    @patch(f"{MOD}.frappe.db.get_value")
    @patch(f"{MOD}._resolve_device")
    def test_assign_device_table_wrong_pin_rejected(self, mock_resolve_device, mock_db_get_value):
        profile = self._profile()
        mock_resolve_device.return_value = (profile, None, "Kiosk", "DEVICE-1", "Tablet")

        def get_value_side_effect(doctype, name=None, fieldname=None):
            if doctype == "URY Ordering Device":
                return "Selectable"
            if doctype == "URY Self Ordering Profile":
                return "1234"
            return None

        mock_db_get_value.side_effect = get_value_side_effect

        with self.assertRaises(frappe.PermissionError):
            assign_device_table("DEVICE-1", "cred", "0000", "Table 7")

    @patch(f"{MOD}.frappe.db.get_value")
    @patch(f"{MOD}._resolve_device")
    def test_assign_device_table_rejects_non_selectable_device(self, mock_resolve_device, mock_db_get_value):
        profile = self._profile()
        # A Fixed device already has its own table from _resolve_device --
        # assign_device_table must still reject it, since it has no reason
        # to be re-assigned via staff PIN.
        mock_resolve_device.return_value = (profile, "Table 3", "Table Tablet", "DEVICE-1", "Tablet")
        mock_db_get_value.return_value = "Fixed"

        with self.assertRaises(frappe.ValidationError):
            assign_device_table("DEVICE-1", "cred", "1234", "Table 7")

    @patch(f"{MOD}.frappe.db.exists")
    @patch(f"{MOD}.frappe.db.get_value")
    @patch(f"{MOD}._resolve_device")
    def test_assign_device_table_rejects_unknown_table(
        self, mock_resolve_device, mock_db_get_value, mock_db_exists,
    ):
        profile = self._profile()
        mock_resolve_device.return_value = (profile, None, "Kiosk", "DEVICE-1", "Tablet")

        def get_value_side_effect(doctype, name=None, fieldname=None):
            if doctype == "URY Ordering Device":
                return "Selectable"
            if doctype == "URY Self Ordering Profile":
                return "1234"
            return None

        mock_db_get_value.side_effect = get_value_side_effect
        mock_db_exists.return_value = False

        with self.assertRaises(frappe.ValidationError):
            assign_device_table("DEVICE-1", "cred", "1234", "Unknown Table")


class TestQRPickup(unittest.TestCase):
    """QR Pickup mode: no table, but the rest of the ordering flow
    (add_customer_items, get_customer_order) must work exactly as it does
    for a table session, and the response must carry a pickup reference."""

    def setUp(self):
        # T3: see TestAddCustomerItemsAppendOnly.setUp -- same default.
        patcher = patch(f"{MOD}.get_branch_stock_policy", return_value=StockPolicy(True, False, False))
        patcher.start()
        self.addCleanup(patcher.stop)

    @patch(f"{MOD}.frappe.db.exists")
    @patch(f"{MOD}.frappe.get_doc")
    @patch(f"{MOD}._get_profile_secret")
    def test_verify_qr_token_pickup_resolves_no_table(self, mock_secret, mock_get_doc, mock_exists):
        secret = "test-secret"
        mock_secret.return_value = secret
        mock_exists.return_value = True

        profile_doc = MagicMock()
        profile_doc.enabled = 1
        profile_doc.enable_qr_pickup_ordering = 1
        mock_get_doc.return_value = profile_doc

        payload = "Profile A|PICKUP"
        signature = _sign(payload, secret)
        raw = f"{payload}|{signature}"
        token = base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")

        profile, table, source = _verify_qr_token(token)
        self.assertEqual(profile, profile_doc)
        self.assertIsNone(table)
        self.assertEqual(source, "QR Pickup")

    @patch(f"{MOD}.kot_execute")
    @patch(f"{MOD}.price_items_for_invoice")
    @patch(f"{MOD}._resolve_or_create_pos_invoice")
    @patch(f"{MOD}.resolve_restaurant_menu")
    @patch(f"{MOD}.frappe.get_doc")
    @patch(f"{MOD}._resolve_session")
    @patch(f"{MOD}.frappe.db.exists")
    @patch(f"{MOD}.frappe.db.set_value")
    @patch(f"{MOD}.frappe.db.get_value")
    @patch(f"{MOD}.frappe.set_user")
    @patch(f"{MOD}.reconcile_order_reservations")
    def test_add_customer_items_works_without_table_for_pickup(
        self, mock_reconcile, mock_set_user, mock_db_get_value, mock_db_set_value, mock_db_exists, mock_resolve_session, mock_get_doc,
        mock_resolve_menu, mock_resolve_invoice, mock_price_items, mock_kot,
    ):
        mock_db_exists.return_value = True

        session = MagicMock()
        session.table = None
        session.invoice = None
        session.source = "QR Pickup"
        session.device = None
        session.name = "SESSION-PICKUP"
        session.ordering_profile = "Profile A"
        mock_resolve_session.return_value = session

        profile = MagicMock()
        profile.enabled = 1
        profile.allow_add_to_running_table = 1
        profile.branch = "Branch A"
        profile.pos_profile = "POS Profile A"
        profile.default_customer = "Walk-in Customer"

        pos_profile_doc = MagicMock()
        pos_profile_doc.payments = [MagicMock(mode_of_payment="Cash")]

        def get_doc_side_effect(doctype, name=None):
            if doctype == "URY Self Ordering Profile":
                return profile
            if doctype == "POS Profile":
                return pos_profile_doc
            return MagicMock()

        mock_get_doc.side_effect = get_doc_side_effect
        mock_resolve_menu.return_value = {"items": [{"item": "Biryani"}]}

        invoice = MagicMock()
        invoice.customer = None
        invoice.items = []
        invoice.invoice_created = 0
        invoice.invoice_printed = 0
        invoice.restaurant_table = None
        invoice.branch = "Branch A"
        invoice.order_type = None
        invoice.selling_price_list = "Standard Selling"
        invoice.grand_total = 100
        invoice.name = "POS-INV-PICKUP"
        mock_resolve_invoice.return_value = (invoice, None)
        mock_price_items.return_value = [{"item_code": "Biryani", "item_name": "Biryani", "qty": 1,
                                           "comment": "", "rate": 100, "price_list_rate": 100,
                                           "base_price_list_rate": 100, "cost_center": "CC"}]

        result = add_customer_items("session-token", [{"item": "Biryani", "qty": 1}])

        # No table, but order_type is still explicitly set (the non-table
        # branch of _resolve_or_create_pos_invoice leaves it untouched).
        self.assertEqual(invoice.order_type, "Take Away")
        self.assertIsNone(invoice.restaurant_table)
        # Invoice name doubles as the pickup reference the customer sees.
        self.assertEqual(result["pickup_code"], "POS-INV-PICKUP")

    @patch(f"{MOD}._resolve_session")
    def test_get_customer_order_pickup_code_present_before_order(self, mock_resolve_session):
        session = MagicMock()
        session.invoice = None
        mock_resolve_session.return_value = session

        result = get_customer_order("session-token")
        self.assertIsNone(result["pickup_code"])


class TestLinkedItemOptions(unittest.TestCase):
    def test_only_options_on_the_menu_are_offered(self):
        item = frappe.get_all("Item", pluck="name", limit=3)
        for code in item[1:]:
            frappe.get_doc({
                "doctype": "Item Add On", "parenttype": "Item", "parent": item[0],
                "parentfield": "custom_pos_add_on_items", "item": code,
            }).db_insert()
        self.addCleanup(frappe.db.rollback)

        options = _linked_item_options("Item Add On", item[0], None, {item[0], item[1]})

        self.assertEqual([option["item_code"] for option in options], [item[1]])


class TestAddCustomerItemsAvailabilityGate(unittest.TestCase):
    """Reservation control off: add_customer_items() runs the same sellable
    check the guest app runs before sending. Reservation control on: the
    reservation gate decides and the sellable check is not called."""

    def _add(self, sellable, reservation_control_enabled, save_error=None, kot_error=None):
        session = MagicMock(
            table="Table 7", invoice="POS-INV-100", source="QR Table", device=None,
            name="SESSION-1", ordering_profile="Profile A",
        )
        profile = MagicMock(
            enabled=1, allow_add_to_running_table=1, branch="Branch A",
            pos_profile="POS Profile A", default_customer="Walk-in Customer",
        )
        pos_profile_doc = MagicMock(payments=[MagicMock(mode_of_payment="Cash")])
        docs = {"URY Self Ordering Profile": profile, "POS Profile": pos_profile_doc}
        invoice = MagicMock(
            customer="Walk-in Customer", items=[], invoice_created=1, invoice_printed=0,
            restaurant_table="Table 7", branch="Branch A", selling_price_list="Standard Selling",
            grand_total=120, name="POS-INV-100", company="Default Company",
        )
        mocks = {
            "_resolve_session": MagicMock(return_value=session),
            "frappe.get_doc": MagicMock(side_effect=lambda doctype, name=None: docs.get(doctype, MagicMock())),
            "frappe.db.exists": MagicMock(return_value=True),
            "frappe.db.get_value": MagicMock(
                side_effect=lambda doctype, *args, **kwargs: "Branch Company" if doctype == "Branch" else "Menu A"
            ),
            "frappe.db.set_value": MagicMock(),
            "frappe.set_user": MagicMock(),
            "resolve_restaurant_menu": MagicMock(return_value={
                "name": "Menu A", "items": [{"item": "Sandwich", "item_name": "Club Sandwich"}],
            }),
            "_resolve_or_create_pos_invoice": MagicMock(return_value=(invoice, None)),
            "price_items_for_invoice": MagicMock(return_value=[
                {"item_code": "Sandwich", "item_name": "Club Sandwich", "qty": 1, "comment": "", "rate": 120},
            ]),
            "get_branch_stock_policy": MagicMock(return_value=StockPolicy(reservation_control_enabled, False, False)),
            "reconcile_order_reservations": MagicMock(),
            "get_item_availability": MagicMock(return_value={
                "sellable": sellable, "available_qty": 0,
                "reason_code": "AVAILABLE" if sellable else "FG_OUT_OF_STOCK",
            }),
            "kot_execute": MagicMock(side_effect=kot_error),
            "publish_table_occupancy_update": MagicMock(),
            "frappe.log_error": MagicMock(),
        }
        invoice.save.side_effect = save_error
        with ExitStack() as stack:
            for name, mock in mocks.items():
                stack.enter_context(patch(f"{MOD}.{name}", new=mock))
            try:
                add_customer_items("session-token", [{"item": "Sandwich", "qty": 1}])
            except frappe.ValidationError as exc:
                return mocks, exc
        return mocks, None

    def test_reservation_off_refuses_a_not_sellable_item_and_saves_nothing(self):
        mocks, error = self._add(sellable=False, reservation_control_enabled=False)

        self.assertIsNotNone(error)
        self.assertIn("Club Sandwich is not available right now", str(error))
        invoice = mocks["_resolve_or_create_pos_invoice"].return_value[0]
        invoice.save.assert_not_called()
        mocks["price_items_for_invoice"].assert_not_called()
        mocks["kot_execute"].assert_not_called()

    def test_reservation_off_accepts_a_sellable_item(self):
        mocks, error = self._add(sellable=True, reservation_control_enabled=False)

        self.assertIsNone(error)
        mocks["get_item_availability"].assert_called_once_with("Sandwich", "Branch A", "Branch Company")
        mocks["reconcile_order_reservations"].assert_not_called()
        mocks["_resolve_or_create_pos_invoice"].return_value[0].save.assert_called_once_with(ignore_permissions=True)

    def test_guest_sees_a_save_error_once(self):
        def refuse(**kwargs):
            frappe.throw("Table is closed")

        frappe.clear_messages()
        self._add(sellable=True, reservation_control_enabled=False, save_error=refuse)

        messages = [m["message"] for m in frappe.get_message_log()]
        self.assertEqual(messages, ["Error while placing order: Table is closed"])

    def test_guest_does_not_see_why_the_kitchen_ticket_failed(self):
        mocks, error = self._add(sellable=True, reservation_control_enabled=False, kot_error=KeyError("secret"))

        self.assertIn("could not be sent to the kitchen", str(error))
        self.assertNotIn("secret", str(error))
        self.assertIn("secret", mocks["frappe.log_error"].call_args.args[0])

    def test_reservation_on_leaves_the_decision_to_the_reservation_gate(self):
        mocks, error = self._add(sellable=False, reservation_control_enabled=True)

        self.assertIsNone(error)
        mocks["get_item_availability"].assert_not_called()
        mocks["reconcile_order_reservations"].assert_called_once()
        self.assertEqual(mocks["reconcile_order_reservations"].call_args.kwargs["company"], "Branch Company")


class TestGetCustomerAvailability(unittest.TestCase):
    """A guest may check stock only through their session, only for menu items."""

    def setUp(self):
        row = frappe.db.get_value("URY Menu Item", {"parenttype": "URY Menu"}, ["parent", "item"], as_dict=True)
        self.item = row.item
        branch = frappe.db.get_value("URY Menu", row.parent, "branch")
        self.profile = frappe._dict(branch=branch, company=frappe.db.get_value("Branch", branch, "company"))

    def check(self, item_code):
        availability = {"sellable": True, "available_qty": 4, "reason_code": "AVAILABLE", "warehouse": "Stores"}
        get_value = frappe.db.get_value

        def fake_get_value(doctype, *args, **kwargs):
            if doctype == "URY Self Ordering Profile":
                return self.profile.branch
            return get_value(doctype, *args, **kwargs)

        with patch(f"{MOD}._resolve_session") as resolve, patch(
            f"{MOD}.get_item_availability", return_value=availability
        ) as stock, patch(f"{MOD}.frappe.db.get_value", side_effect=fake_get_value):
            result = get_customer_availability("token", item_code)
        resolve.assert_called_once_with("token", touch=False)
        stock.assert_called_once_with(item_code, self.profile.branch, self.profile.company)
        return result

    def test_returns_only_what_the_menu_needs(self):
        self.assertEqual(self.check(self.item), {"sellable": True, "available_qty": 4, "reason_code": "AVAILABLE"})

    def test_refuses_an_item_that_is_not_on_a_menu(self):
        with self.assertRaises(frappe.DoesNotExistError):
            self.check("NOT-ON-ANY-MENU")

    def test_disabled_item_is_not_sellable_without_a_stock_check(self):
        frappe.db.set_value("Item", self.item, "disabled", 1)
        self.addCleanup(frappe.db.rollback)
        get_value = frappe.db.get_value

        def fake_get_value(doctype, *args, **kwargs):
            if doctype == "URY Self Ordering Profile":
                return self.profile.branch
            return get_value(doctype, *args, **kwargs)

        with patch(f"{MOD}._resolve_session"), patch(
            f"{MOD}.get_item_availability"
        ) as stock, patch(f"{MOD}.frappe.db.get_value", side_effect=fake_get_value):
            result = get_customer_availability("token", self.item)

        stock.assert_not_called()
        self.assertEqual(result, {"sellable": False, "available_qty": 0, "reason_code": "FG_OUT_OF_STOCK"})


class TestGetPaymentStatus(unittest.TestCase):
    @patch(f"{MOD}.frappe.db.get_value")
    @patch(f"{MOD}._resolve_session")
    @patch(f"{MOD}.frappe.set_user")
    def test_get_payment_status_no_invoice(self, mock_set_user, mock_resolve_session, mock_db_get_value):
        session = MagicMock()
        session.invoice = None
        mock_resolve_session.return_value = session

        result = get_payment_status("session-token")
        self.assertIsNone(result["status"])
        mock_db_get_value.assert_not_called()


class TestGuestQuantity(unittest.TestCase):
    def test_whole_numbers_are_accepted(self):
        for value in (1, 2, 3.0, "4"):
            self.assertEqual(_guest_quantity(value, "Sandwich"), float(value))

    def test_other_values_are_refused(self):
        for value in (0, -1, 0.001, 0.5, 2.5, "nan", "inf", "-inf", "two", None):
            with self.subTest(value=value), self.assertRaises(frappe.ValidationError):
                _guest_quantity(value, "Sandwich")
