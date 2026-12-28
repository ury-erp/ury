from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api.ury_kot_routing import (
    ROUTING_NOT_CONFIGURED,
    RoutingError,
    is_production_owner,
    items_missing_production_unit,
    production_owner_unit,
    resolve_production_units,
)

BRANCH = "_Test Routing Branch"
OTHER_BRANCH = "_Test Routing Other Branch"
ITEM_GROUP = "_Test Routing Pastry"
OTHER_GROUP = "_Test Routing Drinks"
ITEM = "_Test Routing Croissant"


class TestResolveProductionUnits(FrappeTestCase):
    """Routing follows URY Production Unit Item Groups only."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for group in (ITEM_GROUP, OTHER_GROUP):
            if not frappe.db.exists("Item Group", group):
                frappe.get_doc(
                    {"doctype": "Item Group", "item_group_name": group, "parent_item_group": "All Item Groups"}
                ).insert(ignore_permissions=True)
        if not frappe.db.exists("Item", ITEM):
            frappe.get_doc(
                {
                    "doctype": "Item",
                    "item_code": ITEM,
                    "item_group": ITEM_GROUP,
                    "stock_uom": "Nos",
                    "is_stock_item": 0,
                }
            ).insert(ignore_permissions=True)

    def setUp(self):
        frappe.db.savepoint("kot_routing_test")

    def tearDown(self):
        frappe.db.rollback(save_point="kot_routing_test")

    def _unit(self, name, branch, groups):
        doc = frappe.get_doc(
            {
                "doctype": "URY Production Unit",
                "production": name,
                "branch": branch,
                "item_groups": [{"item_group": g} for g in groups],
            }
        )
        # Department and Branch links are irrelevant to routing.
        doc.flags.ignore_mandatory = True
        doc.flags.ignore_links = True
        doc.insert(ignore_permissions=True)

    def test_item_group_in_two_units_routes_to_both(self):
        self._unit("_Test Routing Hot Kitchen", BRANCH, [OTHER_GROUP, ITEM_GROUP])
        self._unit("_Test Routing Pastry Unit", BRANCH, [ITEM_GROUP])
        self._unit("_Test Routing Bar", BRANCH, [OTHER_GROUP])

        self.assertEqual(
            resolve_production_units(item_code=ITEM, branch=BRANCH),
            ["_Test Routing Hot Kitchen", "_Test Routing Pastry Unit"],
        )

    def test_item_configuration_does_not_override_item_groups(self):
        self._unit("_Test Routing Hot Kitchen", BRANCH, [ITEM_GROUP])
        self._unit("_Test Routing Pastry Unit", BRANCH, [ITEM_GROUP])

        with patch("frappe.get_all") as get_all:
            units = resolve_production_units(item_code=ITEM, branch=BRANCH)

        self.assertEqual(units, ["_Test Routing Hot Kitchen", "_Test Routing Pastry Unit"])
        get_all.assert_not_called()

    def test_units_of_other_branches_are_ignored(self):
        self._unit("_Test Routing Other Unit", OTHER_BRANCH, [ITEM_GROUP])

        with self._context(None):
            self.assertEqual(resolve_production_units(item_code=ITEM, branch=BRANCH), [])

    def test_item_group_in_no_unit_and_no_configuration_returns_empty(self):
        self._unit("_Test Routing Bar", BRANCH, [OTHER_GROUP])

        with self._context(None):
            self.assertEqual(resolve_production_units(item_code=ITEM, branch=BRANCH), [])

    def test_missing_item_or_branch_raises(self):
        with self.assertRaises(RoutingError) as ctx:
            resolve_production_units(item_code=None, branch=BRANCH)
        self.assertEqual(ctx.exception.reason_code, ROUTING_NOT_CONFIGURED)

        with self.assertRaises(RoutingError) as ctx2:
            resolve_production_units(item_code=ITEM, branch=None)
        self.assertEqual(ctx2.exception.reason_code, ROUTING_NOT_CONFIGURED)

    def _context(self, production_unit):
        return patch(
            "ury.ury.api.ury_kot_routing.resolve_production_context",
            return_value=frappe._dict(production_unit=production_unit) if production_unit else None,
        )

    def test_production_owner_is_the_configured_unit_when_routed_there(self):
        self._unit("_Test Routing Hot Kitchen", BRANCH, [ITEM_GROUP])
        self._unit("_Test Routing Pastry Unit", BRANCH, [ITEM_GROUP])

        with self._context("_Test Routing Pastry Unit"):
            self.assertEqual(production_owner_unit(ITEM, BRANCH), "_Test Routing Pastry Unit")
            self.assertTrue(is_production_owner("_Test Routing Pastry Unit", ITEM, BRANCH))
            self.assertFalse(is_production_owner("_Test Routing Hot Kitchen", ITEM, BRANCH))

    def test_production_owner_falls_back_to_first_routed_unit(self):
        self._unit("_Test Routing Hot Kitchen", BRANCH, [ITEM_GROUP])
        self._unit("_Test Routing Pastry Unit", BRANCH, [ITEM_GROUP])

        for configured in (None, "_Test Routing Unrouted Unit"):
            with self.subTest(configured=configured), self._context(configured):
                self.assertEqual(production_owner_unit(ITEM, BRANCH), "_Test Routing Hot Kitchen")
                self.assertFalse(is_production_owner("_Test Routing Pastry Unit", ITEM, BRANCH))

    def test_item_group_on_no_unit_falls_back_to_configured_unit(self):
        self._unit("_Test Routing Bar", BRANCH, [OTHER_GROUP])

        with self._context("_Test Routing Pastry Unit"):
            self.assertEqual(resolve_production_units(item_code=ITEM, branch=BRANCH), ["_Test Routing Pastry Unit"])
            self.assertEqual(production_owner_unit(ITEM, BRANCH), "_Test Routing Pastry Unit")
        with self._context(None):
            self.assertEqual(resolve_production_units(item_code=ITEM, branch=BRANCH), [])

    def test_configured_unit_is_ignored_when_the_item_group_is_routed(self):
        self._unit("_Test Routing Hot Kitchen", BRANCH, [ITEM_GROUP])

        with self._context("_Test Routing Pastry Unit"):
            self.assertEqual(resolve_production_units(item_code=ITEM, branch=BRANCH), ["_Test Routing Hot Kitchen"])

    def test_unrouted_item_or_unknown_scope_keeps_production_on_the_line(self):
        with self._context(None):
            self.assertIsNone(production_owner_unit(ITEM, BRANCH))
            self.assertTrue(is_production_owner("_Test Routing Hot Kitchen", ITEM, BRANCH))
        self.assertTrue(is_production_owner(None, ITEM, BRANCH))
        self.assertTrue(is_production_owner("_Test Routing Hot Kitchen", ITEM, None))

    def _configuration(self, **values):
        return patch("ury.ury.api.ury_kot_routing.resolve_production_context", return_value=frappe._dict(values))

    def test_missing_unit_lists_only_items_the_kitchen_would_not_get(self):
        self._unit("_Test Routing Bar", BRANCH, [OTHER_GROUP])

        with self._configuration(production_policy="PRE_PRODUCED"):
            self.assertEqual(items_missing_production_unit([ITEM, ITEM], BRANCH), [ITEM])
        with self._configuration(production_policy="PRE_PRODUCED", production_unit="_Test Routing Bar"):
            self.assertEqual(items_missing_production_unit([ITEM], BRANCH), [])

        self._unit("_Test Routing Hot Kitchen", BRANCH, [ITEM_GROUP])
        with self._configuration(production_policy="PRE_PRODUCED"):
            self.assertEqual(items_missing_production_unit([ITEM], BRANCH), [])

    def test_missing_unit_ignores_items_that_need_no_warning(self):
        with self._configuration(production_policy="PRE_PRODUCED"):
            self.assertEqual(items_missing_production_unit([ITEM], BRANCH), [], "branch without units")

        self._unit("_Test Routing Bar", BRANCH, [OTHER_GROUP])
        with self._configuration(production_policy="DIRECT_RETAIL"):
            self.assertEqual(items_missing_production_unit([ITEM], BRANCH), [], "bought-in item")
        with self._context(None):
            self.assertEqual(items_missing_production_unit([ITEM], BRANCH), [], "item that cannot be sold")
