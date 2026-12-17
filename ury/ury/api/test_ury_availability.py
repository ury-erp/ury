"""Tests for ury_availability.get_item_availability.

Static-review note: none of these tests have been executed against a live
bench/site/DB in this environment -- there is only a detached checkout of
the app source, no bench/Docker available. They are written and hand-traced
against `ury_availability.py`'s logic, following the same mocking pattern as
`test_ury_reservation_service.py`: each test patches this module's own
composed dependencies (`_resolve_production_config`, `_resolve_plan_remaining`,
`compile_bom_vector`, `project_fg_allocatable`, `project_component_allocatable`,
`get_allocatable_qty`) directly by name, rather than reaching through them to
mock `frappe.db` -- those lower modules (`ury_bom_compiler`,
`ury_inventory_projection`, `ury_reservation_service`) are already covered by
their own accepted test suites (V3-41/V3-42/V3-43); this suite is only
responsible for `ury_availability`'s own branch/reason-code selection logic
and its branch-isolation guarantee.
"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api.ury_availability import _resolve_plan_remaining, get_item_availability

MODULE = "ury.ury.api.ury_availability"


def _config(**overrides):
    base = {
        "production_policy": "PRE_PRODUCED",
        "department": "Kitchen",
        "production_unit": "Central Kitchen",
        "warehouse": "Kitchen Warehouse - URY",
        "production_unit_disabled": 0,
        "department_disabled": 0,
        # These three mirror the doctype's real defaults (B-1/B-2 fix):
        # controlled_by_sales_plan defaults to 1 (mandatory plan gating,
        # fail-closed), allow_over_plan_sale defaults to 0, and
        # availability_mode defaults to "Plan Available" (no override).
        # Using the real defaults here -- instead of omitting the keys and
        # relying on the production code's `.get(..., default)` fallback --
        # is what B-5 requires: a test suite that would have caught the B-1
        # polarity bug instead of silently masking it.
        "controlled_by_sales_plan": 1,
        "allow_over_plan_sale": 0,
        "availability_mode": "Plan Available",
        # MADE_TO_ORDER reads its recipe from the configuration's BOM (Plan v3).
        "bom": "BOM-TEST-001",
    }
    base.update(overrides)
    return base


class TestGetItemAvailabilityPreProduced(FrappeTestCase):

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._resolve_production_config")
    def test_available_happy_path(self, mock_config, mock_fg, mock_plan):
        mock_config.return_value = _config()
        mock_fg.return_value = {
            "allocatable_qty": 20,
            "bin_actual_qty": 60,
            "bin_projected_qty": 20,
        }
        mock_plan.return_value = {"plan_qty": 80, "plan_remaining": 40}

        result = get_item_availability("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "AVAILABLE")
        self.assertTrue(result["sellable"])
        self.assertEqual(result["available_qty"], 20)  # min(plan_remaining=40, fg=20)
        self.assertEqual(result["fg_available"], 20)
        self.assertEqual(result["plan_qty"], 80)
        self.assertEqual(result["plan_remaining"], 40)
        self.assertEqual(result["production_policy"], "PRE_PRODUCED")
        self.assertIsNone(result["blocking_component"])

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._resolve_production_config")
    def test_not_produced(self, mock_config, mock_fg, mock_plan):
        mock_config.return_value = _config()
        mock_fg.return_value = {
            "allocatable_qty": 0,
            "bin_actual_qty": 0,
            "bin_projected_qty": 0,
        }
        mock_plan.return_value = {"plan_qty": 80, "plan_remaining": 80}

        result = get_item_availability("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "NOT_PRODUCED")
        self.assertFalse(result["sellable"])
        self.assertEqual(result["available_qty"], 0)

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._resolve_production_config")
    def test_plan_exhausted(self, mock_config, mock_fg, mock_plan):
        mock_config.return_value = _config()
        # Produced stock remains (bin_actual_qty > 0, fg_available > 0) but the
        # approved plan entitlement is fully consumed.
        mock_fg.return_value = {
            "allocatable_qty": 15,
            "bin_actual_qty": 60,
            "bin_projected_qty": 15,
        }
        mock_plan.return_value = {"plan_qty": 80, "plan_remaining": 0}

        result = get_item_availability("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "PLAN_EXHAUSTED")
        self.assertFalse(result["sellable"])
        self.assertEqual(result["available_qty"], 0)

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._resolve_production_config")
    def test_fg_out_of_stock(self, mock_config, mock_fg, mock_plan):
        mock_config.return_value = _config()
        # Was produced at some point (bin_actual_qty > 0) but currently zero
        # allocatable, while plan entitlement remains open.
        mock_fg.return_value = {
            "allocatable_qty": 0,
            "bin_actual_qty": 60,
            "bin_projected_qty": 0,
        }
        mock_plan.return_value = {"plan_qty": 80, "plan_remaining": 20}

        result = get_item_availability("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "FG_OUT_OF_STOCK")
        self.assertFalse(result["sellable"])
        self.assertEqual(result["available_qty"], 0)

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._resolve_production_config")
    def test_no_active_plan(self, mock_config, mock_fg, mock_plan):
        mock_config.return_value = _config()
        mock_fg.return_value = {
            "allocatable_qty": 20,
            "bin_actual_qty": 60,
            "bin_projected_qty": 20,
        }
        mock_plan.return_value = None

        result = get_item_availability("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "NO_ACTIVE_PLAN")
        self.assertFalse(result["sellable"])


class TestGetItemAvailabilityMadeToOrder(FrappeTestCase):

    @patch(f"{MODULE}.compile_bom_vector")
    @patch(f"{MODULE}._resolve_production_config")
    def test_missing_bom(self, mock_config, mock_compile):
        import frappe

        mock_config.return_value = _config(production_policy="MADE_TO_ORDER")
        mock_compile.side_effect = frappe.ValidationError("no active BOM")

        result = get_item_availability("ITEM-BURGER", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "MISSING_BOM")
        self.assertFalse(result["sellable"])
        self.assertEqual(result["available_qty"], 0)

    @patch(f"{MODULE}.compile_bom_vector")
    @patch(f"{MODULE}._resolve_production_config")
    def test_config_without_bom_is_missing_bom(self, mock_config, mock_compile):
        mock_config.return_value = _config(production_policy="MADE_TO_ORDER", bom=None)

        result = get_item_availability("ITEM-BURGER", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "MISSING_BOM")
        self.assertFalse(result["sellable"])
        mock_compile.assert_not_called()

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_component_allocatable")
    @patch(f"{MODULE}.compile_bom_vector")
    @patch(f"{MODULE}._resolve_production_config")
    def test_recipe_is_read_from_configured_bom(self, mock_config, mock_compile, mock_alloc, mock_plan):
        mock_config.return_value = _config(production_policy="MADE_TO_ORDER", bom="BOM-CONFIGURED")
        mock_compile.return_value = {"components": []}
        mock_alloc.return_value = {}
        mock_plan.return_value = None

        get_item_availability("ITEM-BURGER", "Branch A", "Company A")

        mock_compile.assert_called_once_with("ITEM-BURGER", 1, "Company A", bom="BOM-CONFIGURED")

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_component_allocatable")
    @patch(f"{MODULE}.compile_bom_vector")
    @patch(f"{MODULE}._resolve_production_config")
    def test_blocking_component(self, mock_config, mock_compile, mock_alloc, mock_plan):
        mock_config.return_value = _config(production_policy="MADE_TO_ORDER")
        mock_compile.return_value = {
            "item_code": "ITEM-BURGER",
            "components": [
                {"component_item": "BUN", "qty": 1, "qty_per_unit": 1, "stock_uom": "Nos"},
                {"component_item": "PATTY", "qty": 1, "qty_per_unit": 1, "stock_uom": "Nos"},
            ],
        }
        # BUN has plenty of stock; PATTY (a shared component) is the binding
        # constraint at zero allocatable.
        mock_alloc.return_value = {
            "BUN": {"allocatable_qty": 50},
            "PATTY": {"allocatable_qty": 0},
        }
        mock_plan.return_value = {"plan_qty": 30, "plan_remaining": 30}

        result = get_item_availability("ITEM-BURGER", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "BLOCKING_COMPONENT")
        self.assertFalse(result["sellable"])
        self.assertEqual(result["available_qty"], 0)
        self.assertEqual(result["blocking_component"], "PATTY")
        self.assertEqual(result["max_producible"], 0)

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_component_allocatable")
    @patch(f"{MODULE}.compile_bom_vector")
    @patch(f"{MODULE}._resolve_production_config")
    def test_mto_available_capped_by_recipe_capacity(
        self, mock_config, mock_compile, mock_alloc, mock_plan
    ):
        mock_config.return_value = _config(production_policy="MADE_TO_ORDER")
        mock_compile.return_value = {
            "item_code": "ITEM-BURGER",
            "components": [
                {"component_item": "BUN", "qty": 1, "qty_per_unit": 1, "stock_uom": "Nos"},
                {"component_item": "PATTY", "qty": 1, "qty_per_unit": 1, "stock_uom": "Nos"},
            ],
        }
        mock_alloc.return_value = {
            "BUN": {"allocatable_qty": 50},
            "PATTY": {"allocatable_qty": 10},
        }
        mock_plan.return_value = {"plan_qty": 30, "plan_remaining": 30}

        result = get_item_availability("ITEM-BURGER", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "AVAILABLE")
        self.assertTrue(result["sellable"])
        self.assertEqual(result["available_qty"], 10)  # min(plan_remaining=30, recipe_capacity=10)
        self.assertEqual(result["blocking_component"], "PATTY")


class TestGetItemAvailabilityFailClosed(FrappeTestCase):

    @patch(f"{MODULE}._resolve_production_config")
    def test_missing_department(self, mock_config):
        mock_config.return_value = _config(department=None)

        result = get_item_availability("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "MISSING_DEPARTMENT")
        self.assertFalse(result["sellable"])

    @patch(f"{MODULE}._resolve_production_config")
    def test_department_disabled(self, mock_config):
        mock_config.return_value = _config(department_disabled=1)

        result = get_item_availability("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "DEPARTMENT_DISABLED")
        self.assertFalse(result["sellable"])

    @patch(f"{MODULE}._fill_pre_produced")
    @patch(f"{MODULE}._resolve_production_config")
    def test_missing_or_disabled_production_unit_does_not_block(self, mock_config, mock_fill):
        """KOT routing uses Production Unit Item Groups, not the item
        configuration's production_unit, so a missing or disabled unit there
        must not make the item unavailable."""

        def fill(response, *args, **kwargs):
            response["reason_code"] = "AVAILABLE"
            response["sellable"] = True

        mock_fill.side_effect = fill
        for overrides in (
            {"production_unit": None},
            {"production_unit_disabled": 1},
            {"production_policy": "MADE_TO_ORDER", "production_unit": None},
        ):
            with self.subTest(**overrides):
                mock_config.return_value = _config(**overrides)
                if overrides.get("production_policy") == "MADE_TO_ORDER":
                    with patch(f"{MODULE}._fill_made_to_order", side_effect=fill):
                        result = get_item_availability("ITEM-BURGER", "Branch A", "Company A")
                else:
                    result = get_item_availability("ITEM-CAKE", "Branch A", "Company A")

                self.assertEqual(result["reason_code"], "AVAILABLE")
                self.assertTrue(result["sellable"])

    @patch(f"{MODULE}._resolve_production_config")
    def test_configuration_error_when_config_unresolvable(self, mock_config):
        mock_config.return_value = None

        result = get_item_availability("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "CONFIGURATION_ERROR")
        self.assertFalse(result["sellable"])

    def test_missing_branch_fails_closed(self):
        import frappe

        with self.assertRaises(frappe.ValidationError):
            get_item_availability("ITEM-CAKE", "", "Company A")

    def test_missing_company_fails_closed(self):
        import frappe

        with self.assertRaises(frappe.ValidationError):
            get_item_availability("ITEM-CAKE", "Branch A", "")


class TestGetItemAvailabilityBranchIsolation(FrappeTestCase):

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._resolve_production_config")
    def test_branch_scope_is_passed_through_to_every_lookup(
        self, mock_config, mock_fg, mock_plan
    ):
        """Same item_code queried for branch A and branch B must never mix data.

        `_resolve_production_config`, `project_fg_allocatable`, and
        `_resolve_plan_remaining` are the only places this module reads
        department/warehouse-scoped state; asserting each received the
        caller's own branch (and the warehouse/department config resolved
        for THAT branch, not some other branch) is the whole isolation
        guarantee -- there is no code path in `get_item_availability` that
        aggregates across branches or falls back to a different branch's
        data.
        """
        configs = {
            "Branch A": _config(warehouse="Kitchen Warehouse A - URY"),
            "Branch B": _config(warehouse="Kitchen Warehouse B - URY"),
        }
        fg_by_branch = {
            "Branch A": {"allocatable_qty": 20, "bin_actual_qty": 60, "bin_projected_qty": 20},
            "Branch B": {"allocatable_qty": 0, "bin_actual_qty": 0, "bin_projected_qty": 0},
        }
        plan_by_branch = {
            "Branch A": {"plan_qty": 80, "plan_remaining": 40},
            "Branch B": {"plan_qty": 80, "plan_remaining": 40},
        }

        mock_config.side_effect = lambda item_code, branch, company, department=None: configs[branch]
        mock_fg.side_effect = lambda item_code, warehouse, company: (
            fg_by_branch["Branch A"]
            if warehouse == "Kitchen Warehouse A - URY"
            else fg_by_branch["Branch B"]
        )
        mock_plan.side_effect = (
            lambda item_code, branch, company, department=None: plan_by_branch[branch]
        )

        result_a = get_item_availability("ITEM-CAKE", "Branch A", "Company A")
        result_b = get_item_availability("ITEM-CAKE", "Branch B", "Company A")

        self.assertEqual(result_a["reason_code"], "AVAILABLE")
        self.assertEqual(result_a["available_qty"], 20)
        self.assertEqual(result_a["warehouse"], "Kitchen Warehouse A - URY")

        # Branch B has zero FG stock -- must independently report
        # NOT_PRODUCED, not inherit branch A's AVAILABLE/20.
        self.assertEqual(result_b["reason_code"], "NOT_PRODUCED")
        self.assertEqual(result_b["available_qty"], 0)
        self.assertEqual(result_b["warehouse"], "Kitchen Warehouse B - URY")

        # Every call into the branch-scoped helpers carried that call's own
        # branch -- confirms no shared/cached state leaked branch A's
        # warehouse into branch B's lookups or vice versa.
        fg_calls = [call.args for call in mock_fg.call_args_list]
        self.assertIn(("ITEM-CAKE", "Kitchen Warehouse A - URY", "Company A"), fg_calls)
        self.assertIn(("ITEM-CAKE", "Kitchen Warehouse B - URY", "Company A"), fg_calls)


class TestGetItemAvailabilityDirectRetail(FrappeTestCase):

    @patch(f"{MODULE}.get_allocatable_qty")
    @patch(f"{MODULE}._resolve_production_config")
    def test_direct_retail_zero_stock(self, mock_config, mock_alloc):
        mock_config.return_value = _config(production_policy="DIRECT_RETAIL")
        mock_alloc.return_value = {
            "allocatable_qty": 0,
        }

        result = get_item_availability("ITEM-RETAIL", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "FG_OUT_OF_STOCK")
        self.assertFalse(result["sellable"])
        self.assertEqual(result["available_qty"], 0)
        self.assertEqual(result["production_policy"], "DIRECT_RETAIL")


class TestGetItemAvailabilityBundle(FrappeTestCase):

    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._fetch_bundle_children")
    @patch(f"{MODULE}._resolve_production_config")
    def test_bundle_available_happy_path(self, mock_config, mock_fetch_children, mock_fg):
        mock_config.return_value = _config(
            production_policy="BUNDLE",
            product_bundle="BUNDLE-001",
            warehouse=None,
        )
        mock_fetch_children.return_value = [
            {
                "child_item": "ITEM-CHILD-1",
                "qty_of": 1,
                "child_config": _config(production_policy="PRE_PRODUCED", warehouse="Kitchen Warehouse - URY"),
            },
            {
                "child_item": "ITEM-CHILD-2",
                "qty_of": 2,
                "child_config": _config(production_policy="PRE_PRODUCED", warehouse="Kitchen Warehouse - URY"),
            },
        ]
        mock_fg.side_effect = lambda item_code, warehouse, company: {
            "ITEM-CHILD-1": {"allocatable_qty": 10},
            "ITEM-CHILD-2": {"allocatable_qty": 8},
        }[item_code]

        result = get_item_availability("ITEM-BUNDLE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "AVAILABLE")
        self.assertTrue(result["sellable"])
        self.assertEqual(result["available_qty"], 4)
        self.assertIsNone(result["blocking_component"])

    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._fetch_bundle_children")
    @patch(f"{MODULE}._resolve_production_config")
    def test_bundle_blocking_component(self, mock_config, mock_fetch_children, mock_fg):
        mock_config.return_value = _config(
            production_policy="BUNDLE",
            product_bundle="BUNDLE-001",
            warehouse=None,
        )
        mock_fetch_children.return_value = [
            {
                "child_item": "ITEM-CHILD-1",
                "qty_of": 1,
                "child_config": _config(production_policy="PRE_PRODUCED", warehouse="Kitchen Warehouse - URY"),
            },
            {
                "child_item": "ITEM-CHILD-2",
                "qty_of": 2,
                "child_config": _config(production_policy="PRE_PRODUCED", warehouse="Kitchen Warehouse - URY"),
            },
        ]
        mock_fg.side_effect = lambda item_code, warehouse, company: {
            "ITEM-CHILD-1": {"allocatable_qty": 10},
            "ITEM-CHILD-2": {"allocatable_qty": 0},
        }[item_code]

        result = get_item_availability("ITEM-BUNDLE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "BLOCKING_COMPONENT")
        self.assertFalse(result["sellable"])
        self.assertEqual(result["available_qty"], 0)
        self.assertEqual(result["blocking_component"], "ITEM-CHILD-2")


class TestBundleAlwaysAvailableChildren(FrappeTestCase):
    """Each bundle child follows its own availability_mode: "Always Available"
    children place no constraint, strictly-gated children still do, and an
    "Always Available" parent never masks a short strict child."""

    def _children(self, strict_mode="Stock Available"):
        return [
            {
                "child_item": "ITEM-AA-1",
                "qty_of": 1,
                "child_config": _config(
                    production_policy="PRE_PRODUCED",
                    warehouse="Kitchen Warehouse - URY",
                    availability_mode="Always Available",
                ),
            },
            {
                "child_item": "ITEM-AA-2",
                "qty_of": 1,
                "child_config": _config(
                    production_policy="PRE_PRODUCED",
                    warehouse="Kitchen Warehouse - URY",
                    availability_mode="Always Available",
                ),
            },
            {
                "child_item": "ITEM-STRICT",
                "qty_of": 1,
                "child_config": _config(
                    production_policy="PRE_PRODUCED",
                    warehouse="Kitchen Warehouse - URY",
                    availability_mode=strict_mode,
                ),
            },
        ]

    def _bundle_config(self):
        return _config(
            production_policy="BUNDLE",
            product_bundle="BUNDLE-001",
            warehouse=None,
            availability_mode="Always Available",
        )

    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._fetch_bundle_children")
    @patch(f"{MODULE}._resolve_production_config")
    def test_strict_child_out_of_stock_blocks_always_available_bundle(
        self, mock_config, mock_fetch_children, mock_fg
    ):
        mock_config.return_value = self._bundle_config()
        mock_fetch_children.return_value = self._children()
        mock_fg.return_value = {"allocatable_qty": 0}

        result = get_item_availability("ITEM-BUNDLE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "BLOCKING_COMPONENT")
        self.assertFalse(result["sellable"])
        self.assertEqual(result["blocking_component"], "ITEM-STRICT")
        # Only the strict child's stock is consulted.
        self.assertEqual([c.args[0] for c in mock_fg.call_args_list], ["ITEM-STRICT"])

    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._fetch_bundle_children")
    @patch(f"{MODULE}._resolve_production_config")
    def test_capacity_comes_from_strict_child_only(self, mock_config, mock_fetch_children, mock_fg):
        mock_config.return_value = self._bundle_config()
        mock_fetch_children.return_value = self._children()
        mock_fg.return_value = {"allocatable_qty": 7}

        result = get_item_availability("ITEM-BUNDLE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "AVAILABLE")
        self.assertTrue(result["sellable"])
        self.assertEqual(result["available_qty"], 7)

    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._fetch_bundle_children")
    @patch(f"{MODULE}._resolve_production_config")
    def test_all_children_always_available_is_unconstrained(
        self, mock_config, mock_fetch_children, mock_fg
    ):
        mock_config.return_value = self._bundle_config()
        mock_fetch_children.return_value = self._children(strict_mode="Always Available")

        result = get_item_availability("ITEM-BUNDLE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "AVAILABLE")
        self.assertTrue(result["sellable"])
        self.assertIsNone(result["available_qty"])
        mock_fg.assert_not_called()


class TestAvailabilityProductionContextIntegration(FrappeTestCase):
    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.frappe.db.get_value", return_value="Company A")
    @patch(f"{MODULE}.frappe.get_all")
    def test_uses_canonical_production_context_resolver(self, mock_get_all, mock_get_value, mock_plan, mock_fg):
        # The resolver reads the configuration row, then the linked production
        # units and departments in one read each. D13: PRE_PRODUCED resolves
        # its warehouse from the department, not direct_retail_warehouse.
        by_doctype = {
            "URY Item Production Configuration": [
                {
                    "name": "UIPC-1",
                    "item": "ITEM-CAKE",
                    "branch": "Branch A",
                    "department": "Hot Kitchen",
                    "production_unit": "Main Kitchen",
                    "production_policy": "Make to Stock",
                    "bom": None,
                    "direct_retail_warehouse": "FG Warehouse - URY",
                    "controlled_by_sales_plan": 1,
                    "allow_over_plan_sale": 0,
                    "availability_mode": "Always",
                }
            ],
            "URY Production Unit": [{"name": "Main Kitchen", "warehouse": None, "enabled": 1}],
            "URY Production Department": [
                {"name": "Hot Kitchen", "department_warehouse": "Dept Warehouse - URY", "enabled": 1}
            ],
        }
        mock_get_all.side_effect = lambda doctype, *args, **kwargs: [dict(r) for r in by_doctype.get(doctype, [])]
        mock_plan.return_value = {"plan_qty": 10, "plan_remaining": 10}
        mock_fg.return_value = {
            "allocatable_qty": 4,
            "bin_actual_qty": 12,
            "bin_projected_qty": 4,
        }

        result = get_item_availability("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "AVAILABLE")
        self.assertEqual(result["production_policy"], "PRE_PRODUCED")
        self.assertEqual(result["department"], "Hot Kitchen")
        # D13: the Department Warehouse is the PRE_PRODUCED stock authority --
        # `ury_availability` follows the canonical resolver's output exactly,
        # never `direct_retail_warehouse` (still present on the row, unused).
        self.assertEqual(result["warehouse"], "Dept Warehouse - URY")
        self.assertEqual(result["available_qty"], 4)
        config_reads = [c for c in mock_get_all.call_args_list if c.args[0] == "URY Item Production Configuration"]
        self.assertEqual(len(config_reads), 1)
        self.assertIn(("Branch", "Branch A", "company"), [c.args for c in mock_get_value.call_args_list])


class TestControlledBySalesPlanPolarity(FrappeTestCase):
    """Regression coverage for B-1: `controlled_by_sales_plan` doctype default
    must be 1 (mandatory plan gating), and the code must keep failing closed
    for existing/default rows when no plan is active."""

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._resolve_production_config")
    def test_controlled_by_sales_plan_default_still_fails_closed_pre_produced(
        self, mock_config, mock_fg, mock_plan
    ):
        # controlled_by_sales_plan=1 is the doctype default -- this must
        # still produce NO_ACTIVE_PLAN with no active plan, not silently
        # fall through to stock-based availability (the B-1 bug).
        mock_config.return_value = _config(controlled_by_sales_plan=1)
        mock_fg.return_value = {"allocatable_qty": 20, "bin_actual_qty": 60, "bin_projected_qty": 20}
        mock_plan.return_value = None

        result = get_item_availability("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "NO_ACTIVE_PLAN")
        self.assertFalse(result["sellable"])
        self.assertEqual(result["available_qty"], 0)

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._resolve_production_config")
    def test_controlled_by_sales_plan_explicit_opt_out_skips_gate_pre_produced(
        self, mock_config, mock_fg, mock_plan
    ):
        # controlled_by_sales_plan=0 is an explicit operator opt-out -- with
        # no active plan, the item should fall through to stock-based
        # availability instead of failing closed.
        mock_config.return_value = _config(controlled_by_sales_plan=0)
        mock_fg.return_value = {"allocatable_qty": 20, "bin_actual_qty": 60, "bin_projected_qty": 20}
        mock_plan.return_value = None

        result = get_item_availability("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "AVAILABLE")
        self.assertTrue(result["sellable"])
        self.assertEqual(result["available_qty"], 20)

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_component_allocatable")
    @patch(f"{MODULE}.compile_bom_vector")
    @patch(f"{MODULE}._resolve_production_config")
    def test_controlled_by_sales_plan_default_still_fails_closed_made_to_order(
        self, mock_config, mock_compile, mock_alloc, mock_plan
    ):
        mock_config.return_value = _config(production_policy="MADE_TO_ORDER", controlled_by_sales_plan=1)
        mock_compile.return_value = {
            "item_code": "ITEM-BURGER",
            "components": [{"component_item": "BUN", "qty": 1, "qty_per_unit": 1, "stock_uom": "Nos"}],
        }
        mock_alloc.return_value = {"BUN": {"allocatable_qty": 50}}
        mock_plan.return_value = None

        result = get_item_availability("ITEM-BURGER", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "NO_ACTIVE_PLAN")
        self.assertFalse(result["sellable"])

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_component_allocatable")
    @patch(f"{MODULE}.compile_bom_vector")
    @patch(f"{MODULE}._resolve_production_config")
    def test_controlled_by_sales_plan_explicit_opt_out_skips_gate_made_to_order(
        self, mock_config, mock_compile, mock_alloc, mock_plan
    ):
        mock_config.return_value = _config(production_policy="MADE_TO_ORDER", controlled_by_sales_plan=0)
        mock_compile.return_value = {
            "item_code": "ITEM-BURGER",
            "components": [{"component_item": "BUN", "qty": 1, "qty_per_unit": 1, "stock_uom": "Nos"}],
        }
        mock_alloc.return_value = {"BUN": {"allocatable_qty": 50}}
        mock_plan.return_value = None

        result = get_item_availability("ITEM-BURGER", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "AVAILABLE")
        self.assertTrue(result["sellable"])

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._resolve_production_config")
    def test_controlled_by_sales_plan_opt_out_ignores_exhausted_plan_pre_produced(
        self, mock_config, mock_fg, mock_plan
    ):
        # Regression for the "plan exists but is exhausted" no-op bug:
        # controlled_by_sales_plan=0 must ignore the Sales Plan entirely, not
        # just when no plan row exists -- an exhausted plan (plan_remaining=0)
        # must NOT hard-block a sale that stock would otherwise allow.
        mock_config.return_value = _config(controlled_by_sales_plan=0)
        mock_fg.return_value = {"allocatable_qty": 20, "bin_actual_qty": 60, "bin_projected_qty": 20}
        mock_plan.return_value = {"plan_qty": 10, "plan_remaining": 0}

        result = get_item_availability("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "AVAILABLE")
        self.assertTrue(result["sellable"])
        self.assertEqual(result["available_qty"], 20)

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_component_allocatable")
    @patch(f"{MODULE}.compile_bom_vector")
    @patch(f"{MODULE}._resolve_production_config")
    def test_controlled_by_sales_plan_opt_out_ignores_exhausted_plan_made_to_order(
        self, mock_config, mock_compile, mock_alloc, mock_plan
    ):
        mock_config.return_value = _config(production_policy="MADE_TO_ORDER", controlled_by_sales_plan=0)
        mock_compile.return_value = {
            "item_code": "ITEM-BURGER",
            "components": [{"component_item": "BUN", "qty": 1, "qty_per_unit": 1, "stock_uom": "Nos"}],
        }
        mock_alloc.return_value = {"BUN": {"allocatable_qty": 50}}
        mock_plan.return_value = {"plan_qty": 10, "plan_remaining": 0}

        result = get_item_availability("ITEM-BURGER", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "AVAILABLE")
        self.assertTrue(result["sellable"])
        self.assertEqual(result["available_qty"], 50)


class TestAvailabilityModeOverride(FrappeTestCase):
    """Regression coverage for B-2: the 'Always Available' override must
    never force sellable over a structural/config error, but must be able to
    override a purely commercial not-sellable reason (e.g. FG_OUT_OF_STOCK)."""

    @patch(f"{MODULE}.compile_bom_vector")
    @patch(f"{MODULE}._resolve_production_config")
    def test_always_available_does_not_override_missing_bom(self, mock_config, mock_compile):
        import frappe

        mock_config.return_value = _config(
            production_policy="MADE_TO_ORDER", availability_mode="Always Available"
        )
        mock_compile.side_effect = frappe.ValidationError("no active BOM")

        result = get_item_availability("ITEM-BURGER", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "MISSING_BOM")
        self.assertFalse(result["sellable"])

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._resolve_production_config")
    def test_always_available_overrides_fg_out_of_stock(self, mock_config, mock_fg, mock_plan):
        mock_config.return_value = _config(
            controlled_by_sales_plan=0, availability_mode="Always Available"
        )
        mock_fg.return_value = {"allocatable_qty": 0, "bin_actual_qty": 60, "bin_projected_qty": 0}
        mock_plan.return_value = None

        result = get_item_availability("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "AVAILABLE")
        self.assertTrue(result["sellable"])

    @patch(f"{MODULE}._resolve_production_config")
    def test_always_available_does_not_override_department_disabled(self, mock_config):
        mock_config.return_value = _config(department_disabled=1, availability_mode="Always Available")

        result = get_item_availability("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "DEPARTMENT_DISABLED")
        self.assertFalse(result["sellable"])


class TestStockAvailableAvailabilityMode(FrappeTestCase):
    """Coverage for the "Stock Available" availability_mode: an availability
    override (not a production-policy change) that bypasses every Sales Plan
    gate -- no active plan required, exhausted plans ignored, regardless of
    `controlled_by_sales_plan` / `allow_over_plan_sale` -- while still
    failing closed on stock/capacity and never overriding structural errors.
    Unlike "Always Available", it must NOT make an out-of-stock item sellable.
    """

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._resolve_production_config")
    def test_pre_produced_stock_available_no_plan(self, mock_config, mock_fg, mock_plan):
        mock_config.return_value = _config(availability_mode="Stock Available")
        mock_fg.return_value = {"allocatable_qty": 20, "bin_actual_qty": 60, "bin_projected_qty": 20}
        mock_plan.return_value = None

        result = get_item_availability("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "AVAILABLE")
        self.assertTrue(result["sellable"])
        self.assertEqual(result["available_qty"], 20)
        self.assertEqual(result["fg_available"], 20)
        # Plan bypassed: the plan lookup is never consulted for its values
        # and the response carries no plan figures.
        self.assertIsNone(result["plan_qty"])
        self.assertIsNone(result["plan_remaining"])
        mock_plan.assert_not_called()

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._resolve_production_config")
    def test_pre_produced_stock_available_bypasses_exhausted_plan(
        self, mock_config, mock_fg, mock_plan
    ):
        # controlled_by_sales_plan=1 (the default) and allow_over_plan_sale=0
        # -- the strictest plan posture -- yet Stock Available must still sell
        # purely on stock, with the exhausted plan ignored entirely.
        mock_config.return_value = _config(availability_mode="Stock Available")
        mock_fg.return_value = {"allocatable_qty": 15, "bin_actual_qty": 60, "bin_projected_qty": 15}
        mock_plan.return_value = {"plan_qty": 80, "plan_remaining": 0}

        result = get_item_availability("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "AVAILABLE")
        self.assertTrue(result["sellable"])
        self.assertEqual(result["available_qty"], 15)
        self.assertIsNone(result["plan_qty"])
        self.assertIsNone(result["plan_remaining"])

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._resolve_production_config")
    def test_pre_produced_stock_available_zero_stock_never_produced(
        self, mock_config, mock_fg, mock_plan
    ):
        mock_config.return_value = _config(availability_mode="Stock Available")
        mock_fg.return_value = {"allocatable_qty": 0, "bin_actual_qty": 0, "bin_projected_qty": 0}
        mock_plan.return_value = {"plan_qty": 80, "plan_remaining": 80}

        result = get_item_availability("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "NOT_PRODUCED")
        self.assertFalse(result["sellable"])
        self.assertEqual(result["available_qty"], 0)

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._resolve_production_config")
    def test_pre_produced_stock_available_zero_stock_after_depletion(
        self, mock_config, mock_fg, mock_plan
    ):
        # Was produced at some point (bin_actual_qty > 0) but currently zero
        # allocatable -- Stock Available reports FG_OUT_OF_STOCK, never sells.
        mock_config.return_value = _config(availability_mode="Stock Available")
        mock_fg.return_value = {"allocatable_qty": 0, "bin_actual_qty": 60, "bin_projected_qty": 0}
        mock_plan.return_value = {"plan_qty": 80, "plan_remaining": 80}

        result = get_item_availability("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "FG_OUT_OF_STOCK")
        self.assertFalse(result["sellable"])

    @patch(f"{MODULE}.get_allocatable_qty")
    @patch(f"{MODULE}._resolve_production_config")
    def test_direct_retail_stock_available_uses_direct_retail_warehouse(
        self, mock_config, mock_alloc
    ):
        mock_config.return_value = _config(
            production_policy="DIRECT_RETAIL", availability_mode="Stock Available"
        )
        mock_alloc.return_value = {"allocatable_qty": 7}

        result = get_item_availability("ITEM-RETAIL", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "AVAILABLE")
        self.assertTrue(result["sellable"])
        self.assertEqual(result["available_qty"], 7)
        mock_alloc.assert_called_once_with("ITEM-RETAIL", "Kitchen Warehouse - URY", "Company A")

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_component_allocatable")
    @patch(f"{MODULE}.compile_bom_vector")
    @patch(f"{MODULE}._resolve_production_config")
    def test_made_to_order_stock_available_no_plan(self, mock_config, mock_compile, mock_alloc, mock_plan):
        mock_config.return_value = _config(
            production_policy="MADE_TO_ORDER", availability_mode="Stock Available"
        )
        mock_compile.return_value = {
            "item_code": "ITEM-BURGER",
            "components": [
                {"component_item": "BUN", "qty": 1, "qty_per_unit": 1, "stock_uom": "Nos"},
                {"component_item": "PATTY", "qty": 1, "qty_per_unit": 2, "stock_uom": "Nos"},
            ],
        }
        mock_alloc.return_value = {
            "BUN": {"allocatable_qty": 50},
            "PATTY": {"allocatable_qty": 20},
        }
        mock_plan.return_value = None

        result = get_item_availability("ITEM-BURGER", "Branch A", "Company A")

        # recipe_capacity = min(50/1, 20/2) = 10; no plan consulted.
        self.assertEqual(result["reason_code"], "AVAILABLE")
        self.assertTrue(result["sellable"])
        self.assertEqual(result["available_qty"], 10)
        self.assertEqual(result["max_producible"], 10)
        self.assertIsNone(result["plan_qty"])
        self.assertIsNone(result["plan_remaining"])
        mock_plan.assert_not_called()

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_component_allocatable")
    @patch(f"{MODULE}.compile_bom_vector")
    @patch(f"{MODULE}._resolve_production_config")
    def test_made_to_order_stock_available_missing_component(
        self, mock_config, mock_compile, mock_alloc, mock_plan
    ):
        mock_config.return_value = _config(
            production_policy="MADE_TO_ORDER", availability_mode="Stock Available"
        )
        mock_compile.return_value = {
            "item_code": "ITEM-BURGER",
            "components": [
                {"component_item": "BUN", "qty": 1, "qty_per_unit": 1, "stock_uom": "Nos"},
                {"component_item": "PATTY", "qty": 1, "qty_per_unit": 1, "stock_uom": "Nos"},
            ],
        }
        mock_alloc.return_value = {
            "BUN": {"allocatable_qty": 50},
            "PATTY": {"allocatable_qty": 0},
        }
        mock_plan.return_value = {"plan_qty": 30, "plan_remaining": 30}

        result = get_item_availability("ITEM-BURGER", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "BLOCKING_COMPONENT")
        self.assertFalse(result["sellable"])
        self.assertEqual(result["available_qty"], 0)
        self.assertEqual(result["blocking_component"], "PATTY")
        self.assertEqual(result["max_producible"], 0)

    @patch(f"{MODULE}.project_mto_capacity")
    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_component_allocatable")
    @patch(f"{MODULE}.compile_bom_vector")
    @patch(f"{MODULE}._resolve_production_config")
    def test_made_to_order_stock_available_projects_max_producible(
        self, mock_config, mock_compile, mock_alloc, mock_plan, mock_project
    ):
        # Phase C integration: under Stock Available the filler threads its
        # compiled vector, recipe capacity and component allocatable map into
        # the projection service and publishes the projected figure as
        # max_producible -- while available_qty stays the IMMEDIATE
        # reservable quantity and sellable stays immediate-driven.
        mock_config.return_value = _config(
            production_policy="MADE_TO_ORDER", availability_mode="Stock Available"
        )
        mock_compile.return_value = {
            "item_code": "ITEM-BURGER",
            "components": [
                {"component_item": "BUN", "qty": 1, "qty_per_unit": 1, "stock_uom": "Nos"},
                {"component_item": "RICE", "qty": 1, "qty_per_unit": 1, "stock_uom": "Nos"},
            ],
        }
        mock_alloc.return_value = {
            "BUN": {"allocatable_qty": 50},
            "RICE": {"allocatable_qty": 2},
        }
        mock_plan.return_value = None
        mock_project.return_value = {
            "immediate_capacity": 2,
            "max_producible": 10,
            "projected_shortfalls": {"RICE": 8},
            "limiting_factors": ["BUN"],
        }

        result = get_item_availability("ITEM-BURGER", "Branch A", "Company A")

        # immediate = min(50/1, 2/1) = 2; projection reports 10 producible
        # from raw-material top-up of RICE.
        self.assertEqual(result["reason_code"], "AVAILABLE")
        self.assertTrue(result["sellable"])
        self.assertEqual(result["available_qty"], 2)
        self.assertEqual(result["max_producible"], 10)
        mock_plan.assert_not_called()
        # The filler passed its already-resolved context straight through.
        mock_project.assert_called_once()
        args, kwargs = mock_project.call_args
        self.assertEqual(args, ("ITEM-BURGER", "Company A", "Kitchen Warehouse - URY"))
        self.assertEqual(kwargs["parent_components"], mock_compile.return_value["components"])
        self.assertEqual(kwargs["immediate_capacity"], 2)
        self.assertEqual(kwargs["allocatable_by_component"], {"BUN": 50, "RICE": 2})
        self.assertEqual(kwargs["branch"], "Branch A")

    @patch(f"{MODULE}.project_mto_capacity")
    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_component_allocatable")
    @patch(f"{MODULE}.compile_bom_vector")
    @patch(f"{MODULE}._resolve_production_config")
    def test_made_to_order_plan_available_does_not_project(
        self, mock_config, mock_compile, mock_alloc, mock_plan, mock_project
    ):
        # Regression: projection is a Stock Available behavior only; the
        # default Plan Available path keeps max_producible = recipe_capacity
        # and never consults the projection service.
        mock_config.return_value = _config(
            production_policy="MADE_TO_ORDER", availability_mode="Plan Available"
        )
        mock_compile.return_value = {
            "item_code": "ITEM-BURGER",
            "components": [
                {"component_item": "BUN", "qty": 1, "qty_per_unit": 1, "stock_uom": "Nos"},
                {"component_item": "RICE", "qty": 1, "qty_per_unit": 1, "stock_uom": "Nos"},
            ],
        }
        mock_alloc.return_value = {
            "BUN": {"allocatable_qty": 50},
            "RICE": {"allocatable_qty": 2},
        }
        mock_plan.return_value = {"plan_qty": 30, "plan_remaining": 30}

        result = get_item_availability("ITEM-BURGER", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "AVAILABLE")
        self.assertEqual(result["available_qty"], 2)  # min(plan_remaining, capacity)
        self.assertEqual(result["max_producible"], 2)
        mock_project.assert_not_called()

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._resolve_production_config")
    def test_stock_available_plan_gate_polarity_invariant(self, mock_config, mock_fg, mock_plan):
        # controlled_by_sales_plan=1 vs 0 must produce identical results under
        # Stock Available: the mode overrides the flag, not composes with it.
        fg = {"allocatable_qty": 20, "bin_actual_qty": 60, "bin_projected_qty": 20}
        for controlled in (0, 1):
            with self.subTest(controlled_by_sales_plan=controlled):
                mock_config.return_value = _config(
                    controlled_by_sales_plan=controlled, availability_mode="Stock Available"
                )
                mock_fg.return_value = fg
                mock_plan.return_value = {"plan_qty": 5, "plan_remaining": 0}

                result = get_item_availability("ITEM-CAKE", "Branch A", "Company A")

                self.assertEqual(result["reason_code"], "AVAILABLE")
                self.assertTrue(result["sellable"])
                self.assertEqual(result["available_qty"], 20)
                self.assertIsNone(result["plan_qty"])
                self.assertIsNone(result["plan_remaining"])

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._resolve_production_config")
    def test_plan_available_mode_still_enforces_sales_plan(self, mock_config, mock_fg, mock_plan):
        # Regression: "Plan Available" (the default) must keep enforcing every
        # plan gate strictly -- Stock Available must not leak into it.
        mock_config.return_value = _config(availability_mode="Plan Available")
        mock_fg.return_value = {"allocatable_qty": 15, "bin_actual_qty": 60, "bin_projected_qty": 15}
        mock_plan.return_value = {"plan_qty": 80, "plan_remaining": 0}

        result = get_item_availability("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "PLAN_EXHAUSTED")
        self.assertFalse(result["sellable"])
        self.assertEqual(result["available_qty"], 0)
        self.assertEqual(result["plan_remaining"], 0)

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._resolve_production_config")
    def test_plan_available_mode_still_fails_closed_without_plan(
        self, mock_config, mock_fg, mock_plan
    ):
        mock_config.return_value = _config(availability_mode="Plan Available")
        mock_fg.return_value = {"allocatable_qty": 20, "bin_actual_qty": 60, "bin_projected_qty": 20}
        mock_plan.return_value = None

        result = get_item_availability("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result["reason_code"], "NO_ACTIVE_PLAN")
        self.assertFalse(result["sellable"])

    @patch(f"{MODULE}._resolve_plan_remaining")
    @patch(f"{MODULE}.project_fg_allocatable")
    @patch(f"{MODULE}._resolve_production_config")
    def test_always_available_mode_still_overrides_and_stock_available_does_not(
        self, mock_config, mock_fg, mock_plan
    ):
        # Regression + contrast: with zero stock, "Always Available" forces
        # sellable (its override), while "Stock Available" must NOT -- it is
        # stock-driven and fails closed on FG_OUT_OF_STOCK/NOT_PRODUCED.
        mock_fg.return_value = {"allocatable_qty": 0, "bin_actual_qty": 60, "bin_projected_qty": 0}
        mock_plan.return_value = {"plan_qty": 10, "plan_remaining": 10}

        mock_config.return_value = _config(availability_mode="Always Available")
        always = get_item_availability("ITEM-CAKE", "Branch A", "Company A")
        self.assertEqual(always["reason_code"], "AVAILABLE")
        self.assertTrue(always["sellable"])
        self.assertIsNone(always["available_qty"])

        mock_config.return_value = _config(availability_mode="Stock Available")
        stock = get_item_availability("ITEM-CAKE", "Branch A", "Company A")
        self.assertEqual(stock["reason_code"], "FG_OUT_OF_STOCK")
        self.assertFalse(stock["sellable"])
        self.assertEqual(stock["available_qty"], 0)


    """`_resolve_plan_remaining` must read the real committed_qty/fulfilled_qty
    counters instead of the old hardcoded committed=fulfilled=0 (which made
    plan_remaining always equal the full plan_qty, regardless of how many
    orders had actually been placed against the plan)."""

    @patch(f"{MODULE}.resolve_plan_item_rows")
    def test_full_plan_qty_when_nothing_committed_yet(self, mock_rows):
        mock_rows.return_value = [
            {"name": "PLI-1", "parent": "PLAN-1", "qty": 50, "committed_qty": 0, "fulfilled_qty": 0}
        ]

        result = _resolve_plan_remaining("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result, {"plan_qty": 50, "plan_remaining": 50})

    @patch(f"{MODULE}.resolve_plan_item_rows")
    def test_plan_remaining_shrinks_as_committed_and_fulfilled_grow(self, mock_rows):
        mock_rows.return_value = [
            {"name": "PLI-1", "parent": "PLAN-1", "qty": 50, "committed_qty": 20, "fulfilled_qty": 15}
        ]

        result = _resolve_plan_remaining("ITEM-CAKE", "Branch A", "Company A")

        # No longer always equal to plan_qty -- this is exactly the bug fix.
        self.assertEqual(result, {"plan_qty": 50, "plan_remaining": 15})

    @patch(f"{MODULE}.resolve_plan_item_rows")
    def test_plan_remaining_can_go_to_zero_when_fully_committed(self, mock_rows):
        mock_rows.return_value = [
            {"name": "PLI-1", "parent": "PLAN-1", "qty": 10, "committed_qty": 10, "fulfilled_qty": 0}
        ]

        result = _resolve_plan_remaining("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result["plan_remaining"], 0)

    @patch(f"{MODULE}.resolve_plan_item_rows")
    def test_sums_committed_and_fulfilled_across_matching_rows(self, mock_rows):
        mock_rows.return_value = [
            {"name": "PLI-1", "parent": "PLAN-1", "qty": 30, "committed_qty": 5, "fulfilled_qty": 0},
            {"name": "PLI-2", "parent": "PLAN-2", "qty": 20, "committed_qty": 3, "fulfilled_qty": 2},
        ]

        result = _resolve_plan_remaining("ITEM-CAKE", "Branch A", "Company A")

        self.assertEqual(result["plan_qty"], 50)
        self.assertEqual(result["plan_remaining"], 40)  # 50 - (5+3) - (0+2)

    @patch(f"{MODULE}.resolve_plan_item_rows")
    def test_no_matching_rows_is_no_active_plan(self, mock_rows):
        mock_rows.return_value = []

        result = _resolve_plan_remaining("ITEM-CAKE", "Branch A", "Company A")

        self.assertIsNone(result)


class TestGetItemAvailabilityBranchScopePermissionBoundary(FrappeTestCase):
    """Real, un-mocked negative-permission coverage for
    ury_availability.get_item_availability's branch-scope guard
    (_verify_branch_scope), which the file's own module docstring admits
    has never been run against a live bench/DB.

    _verify_branch_scope() (read directly in source before writing this
    test) raises frappe.PermissionError when the calling user is not
    Administrator/System Manager/URY Admin and has no `URY User` row
    assigning them to the requested branch. That check runs immediately
    after the item_code presence check, before any config/DB lookups
    this suite's other tests mock out -- so a roleless user with no
    branch assignment must be rejected before reaching those mocked
    helpers at all.
    """

    NEGATIVE_USER = "test_availability_negative@example.com"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not frappe.db.exists("User", cls.NEGATIVE_USER):
            frappe.get_doc(
                {
                    "doctype": "User",
                    "email": cls.NEGATIVE_USER,
                    "first_name": "Availability Negative",
                    "send_welcome_email": 0,
                    "roles": [],
                }
            ).insert(ignore_permissions=True)

        cls.branch = frappe.db.get_value("Branch", {}, ["name", "company"], as_dict=True)

    def setUp(self):
        frappe.set_user("Administrator")

    def tearDown(self):
        frappe.set_user("Administrator")

    def test_roleless_user_with_no_branch_assignment_is_rejected(self):
        if not self.branch:
            self.skipTest("No Branch fixture available on this bench to test against")

        # Confirm the negative user really has no URY User row on this branch.
        self.assertFalse(
            frappe.db.exists(
                "URY User",
                {
                    "parenttype": "Branch",
                    "parent": self.branch.name,
                    "user": self.NEGATIVE_USER,
                },
            )
        )

        frappe.set_user(self.NEGATIVE_USER)
        with self.assertRaises(frappe.PermissionError):
            get_item_availability(
                item_code="_Test Item Not Reached",
                branch=self.branch.name,
                company=self.branch.company,
            )
