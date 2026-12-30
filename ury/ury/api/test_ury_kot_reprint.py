from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api import ury_kot_reprint as reprint
from ury.ury.api.ury_kot_reprint import (
    NO_PRINTERS_MESSAGE,
    PRINT_FAILED_MESSAGE,
    _settled_invoice,
    reprint_kot,
)
from ury.ury.api.ury_kot_routing import ROUTING_NOT_CONFIGURED, RoutingError

MODULE = "ury.ury.api.ury_kot_reprint"


def _invoice(
    waiter="captain_a@example.com",
    branch="Test Branch",
    pos_profile="Test POS Profile",
):
    inv = MagicMock()
    inv.name = "POS-INV-1"
    inv.waiter = waiter
    inv.branch = branch
    inv.pos_profile = pos_profile
    inv.get = lambda key, default=None: getattr(inv, key, default)
    return inv


def _item(item_code, qty=1):
    return frappe._dict(item_code=item_code, qty=qty)


def _own_counter(case):
    """The bill is on a counter the user sees."""
    patcher = patch("ury.ury.api.ury_kot_reprint.check_counter_access")
    patcher.start()
    case.addCleanup(patcher.stop)


class _Doc(SimpleNamespace):
    """Stand-in for a POS Invoice: attribute access plus Document.get()."""

    def get(self, key, default=None):
        return getattr(self, key, default)


def _routing_invoice(items, restaurant_table="T1"):
    return _Doc(
        name="POS-INV-1",
        pos_profile="Test POS Profile",
        branch="Test Branch",
        company="Test Company",
        restaurant_table=restaurant_table,
        order_type="Dine In" if restaurant_table else "Take Away",
        custom_ury_order_number="42",
        items=items,
    )


def _row(parent, printer, fmt="KOT Reprint Format", block_takeaway=0):
    return frappe._dict(
        parent=parent,
        printer=printer,
        custom_kot_reprint_format=fmt,
        custom_block_takeaway_kot=block_takeaway,
    )


class TestReprintKOTAuthorization(FrappeTestCase):
    """reprint_kot() checks invoice read permission, the active branch and
    Captain ownership/elevated access before any printing."""

    def setUp(self):
        _own_counter(self)

    @patch(f"{MODULE}.frappe.get_doc")
    @patch(f"{MODULE}.frappe.has_permission")
    def test_denied_without_read_permission(self, mock_has_permission, mock_get_doc):
        mock_get_doc.return_value = _invoice()
        mock_has_permission.return_value = False

        with self.assertRaises(frappe.PermissionError) as context:
            reprint_kot("POS-INV-1")
        self.assertIn("Not permitted to view this order", str(context.exception))

    @patch(f"{MODULE}.getBranch")
    @patch(f"{MODULE}.frappe.get_doc")
    @patch(f"{MODULE}.frappe.has_permission")
    def test_denied_outside_active_branch(self, mock_has_permission, mock_get_doc, mock_get_branch):
        mock_get_doc.return_value = _invoice(branch="Other Branch")
        mock_has_permission.return_value = True
        mock_get_branch.return_value = "Test Branch"

        with self.assertRaises(frappe.PermissionError) as context:
            reprint_kot("POS-INV-1")
        self.assertIn("outside your active branch", str(context.exception))

    @patch(f"{MODULE}.frappe.get_roles")
    @patch(f"{MODULE}.frappe.session")
    @patch(f"{MODULE}.getBranch")
    @patch(f"{MODULE}._order_ownership_flags")
    @patch(f"{MODULE}.frappe.get_doc")
    @patch(f"{MODULE}.frappe.has_permission")
    def test_denied_for_another_captains_order_without_elevated_access(
        self,
        mock_has_permission,
        mock_get_doc,
        mock_ownership_flags,
        mock_get_branch,
        mock_session,
        mock_get_roles,
    ):
        mock_get_doc.return_value = _invoice(waiter="captain_b@example.com")
        mock_has_permission.return_value = True
        mock_get_branch.return_value = "Test Branch"
        mock_session.user = "captain_a@example.com"
        mock_get_roles.return_value = ["URY Captain"]
        mock_ownership_flags.return_value = {
            "is_mine": False,
            "has_elevated_access": False,
            "is_billing_user": False,
            "can_view": True,
            "can_modify": True,
        }

        with self.assertRaises(frappe.PermissionError) as context:
            reprint_kot("POS-INV-1")
        self.assertIn("another Captain's order", str(context.exception))

    def _allowed_with(self, flags, roles=("URY Cashier",), user="cashier@example.com", enabled=True):
        with patch(f"{MODULE}.is_kot_reprint_enabled", return_value=enabled), patch(
            f"{MODULE}.frappe.get_doc", return_value=_invoice(waiter="captain_b@example.com")
        ), patch(
            f"{MODULE}.frappe.has_permission", return_value=True
        ), patch(f"{MODULE}.getBranch", return_value="Test Branch"), patch(
            f"{MODULE}._order_ownership_flags",
            return_value={"is_mine": False, "has_elevated_access": False, "is_billing_user": False, **flags},
        ), patch(f"{MODULE}.frappe.get_roles", return_value=list(roles)), patch(
            f"{MODULE}.frappe.session", SimpleNamespace(user=user)
        ), patch(f"{MODULE}._reprint", return_value="Success"):
            return reprint_kot("POS-INV-1")

    def test_billing_user_can_reprint_another_captains_order(self):
        self.assertEqual(self._allowed_with({"is_billing_user": True}), "Success")

    def test_transfer_role_can_reprint_another_captains_order(self):
        self.assertEqual(self._allowed_with({"has_elevated_access": True}, roles=("URY Manager",)), "Success")

    def test_system_manager_can_reprint(self):
        self.assertEqual(self._allowed_with({}, roles=("System Manager",), user="admin@example.com"), "Success")

    def test_disabled_switch_blocks_reprint_even_with_printers(self):
        with self.assertRaises(frappe.ValidationError) as context:
            self._allowed_with({"is_mine": True}, enabled=False)
        self.assertIn("KOT Reprint is disabled", str(context.exception))

    def test_is_kot_reprint_enabled_reads_the_profile_switch(self):
        with patch(f"{MODULE}.frappe.db.get_value", return_value=1) as get_value:
            self.assertTrue(reprint.is_kot_reprint_enabled("Test POS Profile"))
        get_value.assert_called_once_with("POS Profile", "Test POS Profile", "custom_enable_kot_reprint")
        with patch(f"{MODULE}.frappe.db.get_value", return_value=0):
            self.assertFalse(reprint.is_kot_reprint_enabled("Test POS Profile"))
        self.assertFalse(reprint.is_kot_reprint_enabled(None))

    @patch(f"{MODULE}.is_kot_reprint_enabled", return_value=True)
    @patch(f"{MODULE}._reprint")
    @patch(f"{MODULE}.getBranch")
    @patch(f"{MODULE}._order_ownership_flags")
    @patch(f"{MODULE}.frappe.get_doc")
    @patch(f"{MODULE}.frappe.has_permission")
    def test_allowed_for_owning_captain(
        self,
        mock_has_permission,
        mock_get_doc,
        mock_ownership_flags,
        mock_get_branch,
        mock_reprint,
        _enabled,
    ):
        invoice = _invoice(waiter="captain_a@example.com")
        mock_get_doc.return_value = invoice
        mock_has_permission.return_value = True
        mock_get_branch.return_value = "Test Branch"
        mock_ownership_flags.return_value = {
            "is_mine": True,
            "has_elevated_access": False,
            "is_billing_user": False,
            "can_view": True,
            "can_modify": True,
        }
        mock_reprint.return_value = "Success"

        self.assertEqual(reprint_kot("POS-INV-1"), "Success")
        mock_reprint.assert_called_once_with(invoice)

    @patch(f"{MODULE}.is_kot_reprint_enabled", return_value=True)
    @patch(f"{MODULE}._reprint")
    @patch(f"{MODULE}.getBranch")
    @patch(f"{MODULE}._order_ownership_flags")
    @patch(f"{MODULE}.frappe.get_doc")
    @patch(f"{MODULE}.frappe.has_permission")
    def test_unexpected_error_is_reported_generically(
        self, mock_has_permission, mock_get_doc, mock_ownership_flags, mock_get_branch, mock_reprint, _enabled
    ):
        mock_get_doc.return_value = _invoice()
        mock_has_permission.return_value = True
        mock_get_branch.return_value = "Test Branch"
        mock_ownership_flags.return_value = {"is_mine": True, "has_elevated_access": False}
        mock_reprint.side_effect = KeyError("boom")

        with patch(f"{MODULE}.frappe.log_error"):
            with self.assertRaises(frappe.ValidationError) as context:
                reprint_kot("POS-INV-1")
        self.assertIn("unexpected error", str(context.exception))


@patch(f"{MODULE}._profile_branch", return_value="Test Branch")
class TestReprintRouting(FrappeTestCase):
    """_reprint() splits items per production unit and sends the full order to
    Room (dine-in) or POS Profile (takeaway) rows. Only opted-in rows print."""

    def setUp(self):
        _own_counter(self)

    def _run(self, invoice, units, rows_by_parenttype, takeaway=False, print_result=True, room="Room A"):
        """units: item_code -> [production units]; rows_by_parenttype: parenttype -> {parent: [rows]}."""
        calls = []

        def fake_print(printer, invoice_number, print_format, doc=None, production_unit=None):
            calls.append(
                frappe._dict(
                    printer=printer,
                    print_format=print_format,
                    production_unit=production_unit,
                    item_codes=[i.item_code for i in doc.items],
                    doc=doc,
                )
            )
            return print_result

        def fake_rows(parenttype, parents):
            available = rows_by_parenttype.get(parenttype, {})
            return {p: available[p] for p in parents if p in available}

        with patch(f"{MODULE}._is_takeaway", return_value=takeaway), patch(
            f"{MODULE}._resolve_units", side_effect=lambda code, branch, company=None: units.get(code, [])
        ), patch(f"{MODULE}._reprint_rows", side_effect=fake_rows), patch(
            f"{MODULE}.frappe.db.get_value", return_value=room
        ), patch(f"{MODULE}.print_kot", side_effect=fake_print), patch(f"{MODULE}.frappe.log_error"):
            result = reprint._reprint(invoice)
        return result, calls

    def test_split_by_production_unit_and_full_ticket_to_room(self, _branch):
        invoice = _routing_invoice([_item("BURGER"), _item("COLA"), _item("SALAD")])
        result, calls = self._run(
            invoice,
            units={"BURGER": ["Grill"], "COLA": ["Bar"], "SALAD": []},
            rows_by_parenttype={
                "URY Production Unit": {
                    "Grill": [_row("Grill", "Grill Printer", "Grill Format")],
                    "Bar": [_row("Bar", "Bar Printer")],
                },
                "URY Room": {"Room A": [_row("Room A", "Room Printer")]},
            },
        )

        self.assertEqual(result, "Success")
        by_printer = {c.printer: c for c in calls}
        self.assertEqual(set(by_printer), {"Grill Printer", "Bar Printer", "Room Printer"})
        self.assertEqual(by_printer["Grill Printer"].item_codes, ["BURGER"])
        self.assertEqual(by_printer["Grill Printer"].print_format, "Grill Format")
        self.assertEqual(by_printer["Grill Printer"].production_unit, "Grill")
        self.assertEqual(by_printer["Grill Printer"].doc.custom_production_unit, "Grill")
        self.assertEqual(by_printer["Grill Printer"].doc.order_no, "42")
        self.assertEqual(by_printer["Bar Printer"].item_codes, ["COLA"])
        self.assertEqual(by_printer["Room Printer"].item_codes, ["BURGER", "COLA", "SALAD"])
        self.assertIsNone(by_printer["Room Printer"].production_unit)
        # The source invoice is not mutated by the per-unit copies.
        self.assertEqual(len(invoice.items), 3)

    def test_unit_without_opted_in_rows_is_skipped(self, _branch):
        invoice = _routing_invoice([_item("BURGER"), _item("COLA")])
        result, calls = self._run(
            invoice,
            units={"BURGER": ["Grill"], "COLA": ["Bar"]},
            rows_by_parenttype={"URY Production Unit": {"Grill": [_row("Grill", "Grill Printer")]}},
        )
        self.assertEqual(result, "Success")
        self.assertEqual([c.printer for c in calls], ["Grill Printer"])

    def test_zero_and_negative_qty_items_are_excluded(self, _branch):
        invoice = _routing_invoice([_item("BURGER", 2), _item("COLA", 0), _item("FRIES", -1)])
        _result, calls = self._run(
            invoice,
            units={"BURGER": ["Grill"], "COLA": ["Grill"], "FRIES": ["Grill"]},
            rows_by_parenttype={
                "URY Production Unit": {"Grill": [_row("Grill", "Grill Printer")]},
                "URY Room": {"Room A": [_row("Room A", "Room Printer")]},
            },
        )
        for call in calls:
            self.assertEqual(call.item_codes, ["BURGER"])

    def test_takeaway_uses_pos_profile_rows_not_room_rows(self, _branch):
        invoice = _routing_invoice([_item("BURGER")], restaurant_table=None)
        result, calls = self._run(
            invoice,
            units={"BURGER": []},
            rows_by_parenttype={
                "URY Room": {"Room A": [_row("Room A", "Room Printer")]},
                "POS Profile": {"Test POS Profile": [_row("Test POS Profile", "Counter Printer")]},
            },
            takeaway=True,
        )
        self.assertEqual(result, "Success")
        self.assertEqual([c.printer for c in calls], ["Counter Printer"])

    def test_block_takeaway_skips_unit_row_for_takeaway_only(self, _branch):
        rows = {
            "URY Production Unit": {
                "Grill": [
                    _row("Grill", "Blocked Printer", block_takeaway=1),
                    _row("Grill", "Open Printer"),
                ]
            }
        }
        invoice = _routing_invoice([_item("BURGER")])

        _result, takeaway_calls = self._run(invoice, {"BURGER": ["Grill"]}, rows, takeaway=True)
        self.assertEqual([c.printer for c in takeaway_calls], ["Open Printer"])

        _result, dine_in_calls = self._run(invoice, {"BURGER": ["Grill"]}, rows, takeaway=False)
        self.assertEqual([c.printer for c in dine_in_calls], ["Blocked Printer", "Open Printer"])

    def test_no_opted_in_rows_returns_not_configured(self, _branch):
        invoice = _routing_invoice([_item("BURGER")])
        result, calls = self._run(invoice, units={"BURGER": ["Grill"]}, rows_by_parenttype={})
        self.assertEqual(result, NO_PRINTERS_MESSAGE)
        self.assertEqual(calls, [])

    def test_all_prints_failing_is_not_reported_as_success(self, _branch):
        invoice = _routing_invoice([_item("BURGER")])
        result, calls = self._run(
            invoice,
            units={"BURGER": ["Grill"]},
            rows_by_parenttype={"URY Production Unit": {"Grill": [_row("Grill", "Grill Printer")]}},
            print_result=False,
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual(result, PRINT_FAILED_MESSAGE)


class TestReprintHelpers(FrappeTestCase):
    def setUp(self):
        _own_counter(self)

    @patch(f"{MODULE}.resolve_production_units")
    def test_unroutable_item_is_left_out_of_unit_tickets(self, mock_units):
        mock_units.side_effect = RoutingError(ROUTING_NOT_CONFIGURED)
        self.assertEqual(reprint._resolve_units("MYSTERY", "Test Branch"), [])

    @patch(f"{MODULE}.resolve_production_units", return_value=["Grill"])
    def test_resolve_units_uses_live_kot_resolver(self, mock_units):
        self.assertEqual(reprint._resolve_units("BURGER", "Test Branch", "Test Company"), ["Grill"])
        mock_units.assert_called_once_with(item_code="BURGER", branch="Test Branch", company="Test Company")

    def test_is_takeaway(self):
        self.assertTrue(reprint._is_takeaway(frappe._dict(restaurant_table=None)))
        with patch(f"{MODULE}.frappe.db.get_value", return_value=1):
            self.assertTrue(reprint._is_takeaway(frappe._dict(restaurant_table="TA-1")))
        with patch(f"{MODULE}.frappe.db.get_value", return_value=0):
            self.assertFalse(reprint._is_takeaway(frappe._dict(restaurant_table="T1")))

    def _print(self, result=None, side_effect=None, printer="Grill Printer"):
        printer_doc = MagicMock()
        printer_doc.print_doc.return_value = result
        if side_effect:
            printer_doc.print_doc.side_effect = side_effect
        doc = frappe._dict(restaurant_table="T1", order_type="Dine In", pos_profile="Test POS Profile")
        with patch(f"{MODULE}.frappe.get_doc", return_value=printer_doc), patch(f"{MODULE}.frappe.log_error"):
            ok = reprint.print_kot(printer, "POS-INV-1", "KOT Reprint Format", doc, "Grill")
        return ok, printer_doc

    def test_print_kot_submits_kot_reprint_job_with_metadata(self):
        ok, printer_doc = self._print(result={"status": "Success"})
        self.assertTrue(ok)
        kwargs = printer_doc.print_doc.call_args.kwargs
        self.assertEqual(kwargs["job_type"], "KOT_REPRINT")
        self.assertEqual(kwargs["doctype"], "POS Invoice")
        self.assertEqual(kwargs["name"], "POS-INV-1")
        self.assertEqual(kwargs["print_format"], "KOT Reprint Format")
        meta = kwargs["extra_metadata"]
        self.assertEqual(meta["invoice"], "POS-INV-1")
        self.assertEqual(meta["production"], "Grill")
        self.assertEqual(meta["restaurant_table"], "T1")
        self.assertEqual(meta["pos_profile"], "Test POS Profile")
        self.assertTrue(meta["job_owner"])

    def test_print_kot_failure_result_is_not_counted(self):
        ok, _doc = self._print(result={"status": "Failure", "message": "offline"})
        self.assertFalse(ok)

    def test_print_kot_exception_is_not_counted(self):
        ok, _doc = self._print(side_effect=Exception("cups down"))
        self.assertFalse(ok)

    def test_print_kot_without_printer_does_nothing(self):
        ok, printer_doc = self._print(printer=None)
        self.assertFalse(ok)
        printer_doc.print_doc.assert_not_called()


class TestReprintReadsASettledBill(FrappeTestCase):
    """A reprint waits for an unfinished change to the bill."""

    def test_locks_the_bill_before_reading_it(self):
        with patch(f"{MODULE}.frappe.get_doc", return_value=_Doc(docstatus=0)) as get_doc:
            _settled_invoice("POS-INV-1")
        get_doc.assert_called_once_with("POS Invoice", "POS-INV-1", for_update=True)

    def test_refuses_a_bill_cancelled_meanwhile(self):
        with patch(f"{MODULE}.frappe.get_doc", return_value=_Doc(docstatus=2)):
            with self.assertRaises(frappe.ValidationError):
                _settled_invoice("POS-INV-1")


class TestReprintOfAnotherCountersBill(FrappeTestCase):
    def test_refused_before_anything_is_printed(self):
        invoice = frappe._dict(branch="Test Branch", pos_profile="Counter 1")
        refused = frappe.PermissionError("This order belongs to another counter.")
        with (
            patch(f"{MODULE}.frappe.get_doc", return_value=invoice),
            patch(f"{MODULE}.frappe.has_permission", return_value=True),
            patch(f"{MODULE}.getBranch", return_value="Test Branch"),
            patch(f"{MODULE}.check_counter_access", side_effect=refused),
            patch(f"{MODULE}._reprint") as reprint,
        ):
            with self.assertRaisesRegex(frappe.PermissionError, "another counter"):
                reprint_kot("INV-001")
        reprint.assert_not_called()
