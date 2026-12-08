import unittest
from unittest.mock import patch, MagicMock

import frappe

from ury.ury.api.minimal.business_setup import (
    _ensure_mode_of_payment,
    _get_default_payment_account,
    _get_mode_of_payment_type,
    _get_or_create_production_department,
    _prepare_and_insert_item,
    _run_configure_data,
    submit_configure_data,
)

MODULE = "ury.ury.api.minimal.business_setup"


class TestSubmitConfigureDataGuard(unittest.TestCase):
    """Guard added to submit_configure_data(): reject Guest callers, and
    reject any call once URY setup (Step 1 and Step 2) is already complete.

    System Settings.setup_complete alone is not the guard, because Step 1
    sets it before Step 2 (this endpoint) runs.

    These are mock-based unit tests -- consistent with the existing
    convention in ury/ury_pos/test_api.py (see TestMergeBillsSEC07) -- so
    they don't require a live Frappe site/bench to reason about, though
    they run under `bench run-tests` like the rest of this codebase's
    test suite.
    """

    @patch("ury.ury.api.minimal.business_setup.is_ury_setup_complete")
    def test_guest_user_is_rejected(self, mock_setup_complete):
        # Guest guard must fire before the setup-complete check even runs.
        with patch("ury.ury.api.minimal.business_setup.frappe.session", frappe._dict({"user": "Guest"})):
            with self.assertRaises(frappe.exceptions.ValidationError) as ctx:
                submit_configure_data(data="{}")

        self.assertIn("Not permitted", str(ctx.exception))
        mock_setup_complete.assert_not_called()

    @patch("ury.ury.api.minimal.business_setup.is_ury_setup_complete")
    def test_setup_already_completed_is_rejected(self, mock_setup_complete):
        mock_setup_complete.return_value = True

        with patch("ury.ury.api.minimal.business_setup.frappe.session", frappe._dict({"user": "test@example.com"})):
            with self.assertRaises(frappe.exceptions.ValidationError) as ctx:
                submit_configure_data(data="{}")

        self.assertIn("Setup already completed", str(ctx.exception))
        mock_setup_complete.assert_called_once_with()

    @patch("ury.ury.api.minimal.business_setup.frappe.db.get_single_value")
    @patch("ury.ury.api.minimal.business_setup.is_ury_setup_complete")
    def test_step1_setup_complete_flag_does_not_block_step2(
        self, mock_setup_complete, mock_get_single_value
    ):
        # Regression: after Step 1, System Settings.setup_complete is 1 but
        # no Branch exists yet. Step 2 must still be allowed to run.
        mock_get_single_value.return_value = 1
        mock_setup_complete.return_value = False

        with patch("ury.ury.api.minimal.business_setup.frappe.session", frappe._dict({"user": "test@example.com"})):
            with patch(
                "ury.ury.api.minimal.business_setup._run_configure_data"
            ) as mock_run:
                mock_run.return_value = {"status": "success", "results": {}}
                result = submit_configure_data(data="{}")

        mock_run.assert_called_once()
        self.assertEqual(result, {"status": "success", "results": {}})

    @patch("ury.ury.api.minimal.business_setup.is_ury_setup_complete")
    def test_setup_not_completed_and_authenticated_user_passes_guard(
        self, mock_setup_complete
    ):
        # Setup not complete and a real user must clear the guard and reach
        # _run_configure_data (mocked here so this stays a guard-only test).
        mock_setup_complete.return_value = False

        with patch("ury.ury.api.minimal.business_setup.frappe.session", frappe._dict({"user": "test@example.com"})):
            with patch(
                "ury.ury.api.minimal.business_setup._run_configure_data"
            ) as mock_run:
                mock_run.return_value = {"status": "success", "results": {}}
                result = submit_configure_data(data="{}")

        mock_run.assert_called_once()
        self.assertEqual(result, {"status": "success", "results": {}})


class TestSubmitConfigureDataRollback(unittest.TestCase):
    """Transaction safety: submit_configure_data() wraps the whole configure
    flow (via the private _run_configure_data helper) in try/except and
    calls frappe.db.rollback() on any failure, matching the convention in
    ury/ury_pos/api.py (see TestMergeBillsSEC07.test_merge_bills_different_branches
    in ury/ury_pos/test_api.py).

    We assert on frappe.db.rollback() being invoked rather than checking
    real DocType rows for Branch/Room/Table, because this worktree has no
    runnable Frappe site/bench available (no `bench start`/site config in
    this checkout) to actually insert and roll back real documents against
    a live database. The mock-based assertion still exercises the exact
    guard added in business_setup.py: the except block around
    _run_configure_data() unconditionally calls frappe.db.rollback() before
    re-raising, for both frappe.PermissionError and any other Exception.
    """

    @patch("ury.ury.api.minimal.business_setup.is_ury_setup_complete", return_value=False)
    @patch("ury.ury.api.minimal.business_setup.frappe.db.rollback")
    @patch("ury.ury.api.minimal.business_setup._run_configure_data")
    def test_generic_failure_partway_through_triggers_rollback(
        self, mock_run, mock_rollback, _mock_setup_complete
    ):
        mock_run.side_effect = Exception("boom while creating URY Table")

        with patch("ury.ury.api.minimal.business_setup.frappe.session", frappe._dict({"user": "test@example.com"})):
            with patch(
                "ury.ury.api.minimal.business_setup.frappe.log_error"
            ) as mock_log_error:
                with self.assertRaises(Exception) as ctx:
                    submit_configure_data(data="{}")

        self.assertIn("boom while creating URY Table", str(ctx.exception))
        mock_rollback.assert_called_once()
        mock_log_error.assert_called_once()

    @patch("ury.ury.api.minimal.business_setup.is_ury_setup_complete", return_value=False)
    @patch("ury.ury.api.minimal.business_setup.frappe.db.rollback")
    @patch("ury.ury.api.minimal.business_setup._run_configure_data")
    def test_permission_error_partway_through_triggers_rollback_and_reraises(
        self, mock_run, mock_rollback, _mock_setup_complete
    ):
        mock_run.side_effect = frappe.PermissionError("no permission for Branch")

        with patch("ury.ury.api.minimal.business_setup.frappe.session", frappe._dict({"user": "test@example.com"})):
            with self.assertRaises(frappe.PermissionError):
                submit_configure_data(data="{}")

        mock_rollback.assert_called_once()

    @patch("ury.ury.api.minimal.business_setup.is_ury_setup_complete", return_value=False)
    @patch("ury.ury.api.minimal.business_setup.frappe.db.rollback")
    @patch("ury.ury.api.minimal.business_setup._run_configure_data")
    def test_success_path_never_rolls_back(
        self, mock_run, mock_rollback, _mock_setup_complete
    ):
        mock_run.return_value = {"status": "success", "results": {"branch": "Main"}}

        with patch("ury.ury.api.minimal.business_setup.frappe.session", frappe._dict({"user": "test@example.com"})):
            result = submit_configure_data(data="{}")

        self.assertEqual(result, {"status": "success", "results": {"branch": "Main"}})
        mock_rollback.assert_not_called()


class TestPrepareAndInsertItem(unittest.TestCase):
    @patch("ury.ury.api.minimal.business_setup.frappe.get_doc")
    @patch("ury.ury.api.minimal.business_setup.frappe.db.has_column", return_value=True)
    @patch("ury.ury.api.minimal.business_setup.frappe.get_meta")
    def test_hsn_code_is_set_when_field_exists(self, mock_get_meta, mock_has_column, mock_get_doc):
        mock_meta = MagicMock()
        mock_meta.has_field.return_value = True
        mock_get_meta.return_value = mock_meta

        mock_doc = MagicMock()
        mock_get_doc.return_value = mock_doc

        item_data = {"doctype": "Item", "item_code": "Dish 1"}
        _prepare_and_insert_item(item_data)

        self.assertEqual(item_data.get("gst_hsn_code"), "999512")
        mock_doc.insert.assert_called_once_with(ignore_permissions=True)


class TestGetOrCreateProductionDepartment(unittest.TestCase):
    """Mock-based tests for the department lookup used by the onboarding production unit."""

    @patch(f"{MODULE}.frappe.get_doc")
    @patch(f"{MODULE}.frappe.db.get_value", return_value="Existing Kitchen")
    def test_existing_branch_department_is_reused(self, mock_get_value, mock_get_doc):
        result = _get_or_create_production_department("Branch A", "Company A", "Finished Goods - CA")

        self.assertEqual(result, "Existing Kitchen")
        filters = mock_get_value.call_args.args[1]
        self.assertEqual(filters, {"branch": "Branch A", "company": "Company A", "enabled": 1})
        mock_get_doc.assert_not_called()

    @patch(f"{MODULE}.frappe.get_doc")
    @patch(f"{MODULE}.frappe.db.exists", return_value=False)
    @patch(f"{MODULE}.frappe.db.get_value")
    def test_department_created_with_mandatory_fields(self, mock_get_value, _mock_exists, mock_get_doc):
        # branch lookup: none; Company.cost_center: "Main - CA"
        mock_get_value.side_effect = [None, "Main - CA"]
        mock_get_doc.return_value.insert.return_value.name = "Kitchen - Branch A"

        result = _get_or_create_production_department("Branch A", "Company A", "Finished Goods - CA")

        self.assertEqual(result, "Kitchen - Branch A")
        payload = mock_get_doc.call_args.args[0]
        self.assertEqual(payload["doctype"], "URY Production Department")
        self.assertEqual(payload["department_name"], "Kitchen - Branch A")
        self.assertEqual(payload["company"], "Company A")
        self.assertEqual(payload["branch"], "Branch A")
        self.assertEqual(payload["department_warehouse"], "Finished Goods - CA")
        self.assertEqual(payload["cost_center"], "Main - CA")

    @patch(f"{MODULE}.frappe.get_doc")
    @patch(f"{MODULE}.frappe.db.exists", return_value=False)
    @patch(f"{MODULE}.frappe.db.get_value", return_value=None)
    def test_missing_cost_center_raises(self, _mock_get_value, _mock_exists, mock_get_doc):
        with self.assertRaises(frappe.ValidationError):
            _get_or_create_production_department("Branch A", "Company A", "Finished Goods - CA")
        mock_get_doc.assert_not_called()


class TestRunConfigureDataProductionUnit(unittest.TestCase):
    """Integration: _run_configure_data creates the production unit with a department.

    Writes are rolled back in tearDown; frappe.db.commit is patched out.
    """

    BRANCH = "ZZ Onboarding PU Branch"

    def setUp(self):
        frappe.set_user("Administrator")
        self.company = frappe.defaults.get_user_default("Company") or frappe.db.get_value("Company", {}, "name")
        if not self.company:
            self.skipTest("No Company on site")
        for doctype, name in (
            ("URY Production Unit", f"Kitchen - {self.BRANCH}"),
            ("URY Production Department", f"Kitchen - {self.BRANCH}"),
        ):
            if frappe.db.exists(doctype, name):
                self.skipTest(f"{doctype} {name} already exists on site")

    def tearDown(self):
        frappe.db.rollback()

    def _run(self):
        results = {}
        with patch.object(frappe.db, "commit"), patch.object(frappe, "publish_realtime"), patch.object(
            frappe.db, "set_single_value"
        ):
            response = _run_configure_data({"branch": {"branchName": self.BRANCH}}, results, "Administrator")
        return response["results"]

    def test_production_unit_created_with_department(self):
        results = self._run()

        self.assertNotIn("production_unit_error", results, results.get("production_unit_error"))
        unit_name = f"Kitchen - {self.BRANCH}"
        self.assertEqual(results.get("production_unit"), unit_name)

        department = frappe.db.get_value("URY Production Unit", unit_name, "department")
        self.assertTrue(department)
        dept = frappe.db.get_value(
            "URY Production Department", department, ["branch", "company", "cost_center"], as_dict=True
        )
        self.assertEqual(dept.branch, self.BRANCH)
        self.assertEqual(dept.company, self.company)
        self.assertTrue(dept.cost_center)

    def test_production_unit_failure_reported_separately(self):
        with patch(f"{MODULE}._get_or_create_production_department", side_effect=Exception("dept boom")):
            results = self._run()

        self.assertEqual(results.get("production_unit_error"), "dept boom")
        self.assertNotIn("production_unit", results)
        self.assertNotEqual(results.get("pos_profile_error"), "dept boom")


class TestModeOfPaymentDefaults(unittest.TestCase):
    """Unit tests for the Mode of Payment type and default account resolution."""

    def test_mode_type_is_cash_only_for_cash(self):
        self.assertEqual(_get_mode_of_payment_type("Cash"), "Cash")
        self.assertEqual(_get_mode_of_payment_type(" cash "), "Cash")
        self.assertEqual(_get_mode_of_payment_type("UPI"), "Bank")
        self.assertEqual(_get_mode_of_payment_type("Card"), "Bank")

    @patch(f"{MODULE}.frappe.db.get_value")
    def test_bank_mode_prefers_default_bank_account(self, mock_get_value):
        mock_get_value.return_value = frappe._dict(
            default_cash_account="Cash - CA", default_bank_account="Bank - CA"
        )
        self.assertEqual(_get_default_payment_account("Company A", "Bank"), "Bank - CA")
        self.assertEqual(_get_default_payment_account("Company A", "Cash"), "Cash - CA")

    @patch(f"{MODULE}.frappe.db.get_value")
    def test_bank_mode_falls_back_to_cash_account(self, mock_get_value):
        mock_get_value.return_value = frappe._dict(default_cash_account="Cash - CA", default_bank_account=None)
        self.assertEqual(_get_default_payment_account("Company A", "Bank"), "Cash - CA")

    @patch(f"{MODULE}.frappe.db.get_value")
    def test_falls_back_to_first_ledger_of_matching_type(self, mock_get_value):
        # Company defaults empty; no Bank ledger; first Cash ledger found.
        mock_get_value.side_effect = [frappe._dict(), None, "Petty Cash - CA"]
        self.assertEqual(_get_default_payment_account("Company A", "Bank"), "Petty Cash - CA")
        bank_filters = mock_get_value.call_args_list[1].args[1]
        self.assertEqual(bank_filters["account_type"], "Bank")
        self.assertEqual(bank_filters["is_group"], 0)


class TestEnsureModeOfPayment(unittest.TestCase):
    """Integration: _ensure_mode_of_payment against the site. Rolled back in tearDown."""

    MODE = "ZZ Onboarding Test Wallet"

    def setUp(self):
        frappe.set_user("Administrator")
        self.company = frappe.defaults.get_user_default("Company") or frappe.db.get_value("Company", {}, "name")
        if not self.company:
            self.skipTest("No Company on site")
        if frappe.db.exists("Mode of Payment", self.MODE):
            self.skipTest(f"Mode of Payment {self.MODE} already exists on site")
        self.expected_account = _get_default_payment_account(self.company, "Bank")
        if not self.expected_account:
            self.skipTest("Company has no Cash or Bank ledger")

    def tearDown(self):
        frappe.db.rollback()

    def _company_accounts(self, mode):
        return frappe.get_all(
            "Mode of Payment Account",
            filters={"parent": mode, "parenttype": "Mode of Payment", "company": self.company},
            pluck="default_account",
        )

    def test_new_mode_created_as_bank_with_company_account(self):
        name = _ensure_mode_of_payment(self.MODE, self.company)

        self.assertEqual(name, self.MODE)
        self.assertEqual(frappe.db.get_value("Mode of Payment", self.MODE, "type"), "Bank")
        self.assertEqual(self._company_accounts(self.MODE), [self.expected_account])

    def test_existing_mode_without_account_gets_one_and_keeps_type(self):
        frappe.get_doc({"doctype": "Mode of Payment", "mode_of_payment": self.MODE, "type": "General"}).insert(
            ignore_permissions=True
        )

        _ensure_mode_of_payment(self.MODE, self.company)
        _ensure_mode_of_payment(self.MODE, self.company)

        self.assertEqual(frappe.db.get_value("Mode of Payment", self.MODE, "type"), "General")
        self.assertEqual(len(self._company_accounts(self.MODE)), 1)


class TestRunConfigureDataPaymentMethods(unittest.TestCase):
    """Integration: onboarding with Cash plus UPI creates the POS Profile.

    Regression for "Please set default Cash or Bank account in Mode of Payments UPI".
    Writes are rolled back in tearDown; frappe.db.commit is patched out.
    """

    BRANCH = "ZZ Onboarding Payment Branch"

    def setUp(self):
        frappe.set_user("Administrator")
        self.company = frappe.defaults.get_user_default("Company") or frappe.db.get_value("Company", {}, "name")
        if not self.company:
            self.skipTest("No Company on site")
        if frappe.db.exists("POS Profile", self.BRANCH):
            self.skipTest(f"POS Profile {self.BRANCH} already exists on site")

    def tearDown(self):
        frappe.db.rollback()

    def test_cash_and_upi_create_pos_profile(self):
        data = {
            "branch": {"branchName": self.BRANCH},
            "paymentMethods": [{"id": "pm-1", "name": "Cash"}, {"id": "pm-2", "name": "UPI"}],
        }
        results = {}
        with patch.object(frappe.db, "commit"), patch.object(frappe, "publish_realtime"), patch.object(
            frappe.db, "set_single_value"
        ):
            response = _run_configure_data(data, results, "Administrator")
        results = response["results"]

        self.assertNotIn("pos_profile_error", results, results.get("pos_profile_error"))
        self.assertEqual(results.get("pos_profile"), self.BRANCH)
        self.assertEqual(results.get("payment_methods"), ["Cash", "UPI"])

        for mode in ("Cash", "UPI"):
            self.assertTrue(
                frappe.db.get_value(
                    "Mode of Payment Account",
                    {"parent": mode, "parenttype": "Mode of Payment", "company": self.company},
                    "default_account",
                ),
                f"{mode} has no account for {self.company}",
            )

        payments = frappe.get_all(
            "POS Payment Method",
            filters={"parent": self.BRANCH, "parenttype": "POS Profile"},
            fields=["mode_of_payment", "default"],
            order_by="idx asc",
        )
        self.assertEqual([(p.mode_of_payment, p.default) for p in payments], [("Cash", 1), ("UPI", 0)])


if __name__ == "__main__":
    unittest.main()


PAYLOAD = {
    "branch": {"branchName": "WP5 Branch", "invoicePrefix": "WP5-", "aggregatorPrefix": "WP5A-", "taxId": "TAX123"},
    "rooms": [{"name": "WP5 Room", "type": "AC"}],
    "tables": [{"name": "WP5 T1", "room": "WP5 Room", "seats": 4, "shape": "Round"}],
    "menuItems": [{"name": "WP5 Item", "course": "Main Course", "price": 10}],
    "taxConfig": {"taxPercentage": 5, "taxType": "Exclusive"},
    "paymentMethods": [{"name": "Cash"}],
    "users": [],
}


class TestRunConfigureDataBranchMock(unittest.TestCase):
    """Mock-based checks of _run_configure_data at the frappe boundary."""

    def _run(self, company_tax_id=None):
        from ury.ury.api.minimal import business_setup as bs

        docs = []
        set_values = []

        def get_doc(arg, *a, **kw):
            if isinstance(arg, dict):
                docs.append(arg)
                d = MagicMock()
                d.name = arg.get("name") or arg.get("branch") or arg.get("title") or "x"
                return d
            return MagicMock()

        def exists(doctype, *a, **kw):
            return doctype in ("Company", "UOM", "Warehouse", "Item Group")

        def get_value(doctype, filters=None, fieldname=None, *a, **kw):
            if doctype == "Company" and fieldname == "tax_id":
                return company_tax_id
            if doctype == "Company" and fieldname == "abbr":
                return "TC"
            return None

        with patch.object(bs, "frappe") as mf, patch.object(bs, "create_setup_user"):
            mf.get_doc.side_effect = get_doc
            mf.db.exists.side_effect = exists
            mf.db.get_value.side_effect = get_value
            mf.db.set_value.side_effect = lambda *a, **kw: set_values.append(a)
            mf.defaults.get_user_default.return_value = "Test Co"
            mf.get_all.return_value = []
            mf.session.user = "tester@example.com"
            bs._run_configure_data(PAYLOAD, {}, "tester@example.com")
        return docs, set_values

    def test_branch_gets_company_and_prefixes(self):
        docs, _ = self._run()
        branch = next(d for d in docs if d["doctype"] == "Branch")
        self.assertEqual(branch["company"], "Test Co")
        self.assertEqual(branch["custom_invoice_series_prefix"], "WP5-")
        self.assertEqual(branch["custom_aggregator_series_prefix"], "WP5A-")
        self.assertNotIn("tax_id", branch)

    def test_no_ury_restaurant_built(self):
        docs, set_values = self._run()
        self.assertFalse([d for d in docs if d["doctype"] == "URY Restaurant"])
        self.assertFalse([a for a in set_values if a[0] == "URY Restaurant"])

    def test_table_and_pos_profile_have_no_restaurant(self):
        docs, _ = self._run()
        table = next(d for d in docs if d["doctype"] == "URY Table")
        self.assertNotIn("restaurant", table)
        self.assertEqual(table["branch"], "WP5 Branch")
        for d in docs:
            if d["doctype"] == "POS Profile":
                self.assertNotIn("restaurant", d)

    def test_branch_defaults_written_via_set_value(self):
        _, set_values = self._run()
        branch_sets = {a[2]: a[3] for a in set_values if a[0] == "Branch"}
        self.assertEqual(branch_sets.get("custom_default_room"), "WP5 Room")
        self.assertEqual(branch_sets.get("custom_active_menu"), "Default Menu")

    def test_company_tax_id_set_only_when_empty(self):
        _, set_values = self._run(company_tax_id=None)
        self.assertTrue([a for a in set_values if a[:3] == ("Company", "Test Co", "tax_id")])
        _, set_values = self._run(company_tax_id="EXISTING")
        self.assertFalse([a for a in set_values if a[:3] == ("Company", "Test Co", "tax_id")])


class TestGetBranchesMock(unittest.TestCase):
    def _call(self, company):
        from ury.ury.api.minimal import business_setup as bs

        rows = [frappe._dict(name="B1", branch="B1", company="C1",
                             custom_invoice_series_prefix="I-", custom_aggregator_series_prefix="A-")]
        with patch.object(bs, "frappe") as mf:
            mf.session.user = "u@example.com"
            mf.get_all.return_value = rows
            mf.db.get_value.return_value = "TAX"
            mf.defaults.get_user_default.return_value = "C1"
            res = bs.get_branches(company)
            return res, mf.get_all.call_args

    def test_company_filter_uses_branch_company(self):
        res, call = self._call("C1")
        self.assertEqual(call.kwargs["filters"], {"company": "C1"})
        self.assertEqual(res[0], {"id": "B1", "name": "B1", "tax_id": "TAX", "company": "C1",
                                  "invoice_series_prefix": "I-", "aggregator_series_prefix": "A-"})

    def test_no_company_no_filter(self):
        _, call = self._call(None)
        self.assertEqual(call.kwargs["filters"], {})


def _branch_schema_ready():
    try:
        return frappe.get_meta("Branch").has_field("custom_active_menu")
    except Exception:
        return False


@unittest.skipUnless(_branch_schema_ready(), "Branch restaurant-setting fields not migrated on this site")
class TestRunConfigureDataIntegration(unittest.TestCase):
    def test_real_run(self):
        from ury.ury.api.minimal.business_setup import _run_configure_data

        suffix = frappe.generate_hash(length=6)
        # Same resolution as _run_configure_data (user default, else first Company).
        company = frappe.defaults.get_user_default("Company") or frappe.db.get_value("Company", {}, "name")
        branch = f"WP5 Branch {suffix}"
        payload = {
            "branch": {"branchName": branch, "invoicePrefix": f"W{suffix[:3]}-", "aggregatorPrefix": f"A{suffix[:3]}-"},
            "rooms": [{"name": f"WP5 Room {suffix}", "type": "AC"}],
            "tables": [{"name": f"WP5 T {suffix}", "room": f"WP5 Room {suffix}", "seats": 2}],
            "menuItems": [{"name": f"WP5 Item {suffix}", "course": "Main Course", "price": 5}],
            "taxConfig": {"taxPercentage": 5, "taxType": "Exclusive"},
            "paymentMethods": [{"name": "Cash"}],
            "users": [],
        }
        before = frappe.db.count("URY Restaurant")
        results = {}
        # _run_configure_data commits at the end; keep everything inside the
        # test transaction so the runner's rollback removes it.
        with patch.object(frappe.db, "commit"):
            _run_configure_data(payload, results, frappe.session.user)
        self.assertEqual(results.get("pos_profile"), branch)
        self.assertNotIn("pos_profile_error", results, results.get("pos_profile_error"))
        self.assertNotIn("production_unit_error", results, results.get("production_unit_error"))
        self.assertEqual(results.get("production_unit"), f"Kitchen - {branch}")
        b = frappe.get_doc("Branch", branch)
        self.assertEqual(b.company, company)
        self.assertEqual(b.custom_default_room, f"WP5 Room {suffix}")
        self.assertTrue(b.custom_active_menu)
        self.assertEqual(frappe.db.count("URY Restaurant"), before)
        self.assertFalse(frappe.db.get_value("URY Table", f"WP5 T {suffix}", "restaurant"))
        self.assertTrue(frappe.db.get_value("POS Profile", branch, "taxes_and_charges"))
