from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api.ury_kot_routing import (
    ROUTING_NOT_CONFIGURED,
    RoutingError,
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

        self.assertEqual(resolve_production_units(item_code=ITEM, branch=BRANCH), [])

    def test_item_group_in_no_unit_returns_empty(self):
        self._unit("_Test Routing Bar", BRANCH, [OTHER_GROUP])

        self.assertEqual(resolve_production_units(item_code=ITEM, branch=BRANCH), [])

    def test_missing_item_or_branch_raises(self):
        with self.assertRaises(RoutingError) as ctx:
            resolve_production_units(item_code=None, branch=BRANCH)
        self.assertEqual(ctx.exception.reason_code, ROUTING_NOT_CONFIGURED)

        with self.assertRaises(RoutingError) as ctx2:
            resolve_production_units(item_code=ITEM, branch=None)
        self.assertEqual(ctx2.exception.reason_code, ROUTING_NOT_CONFIGURED)
