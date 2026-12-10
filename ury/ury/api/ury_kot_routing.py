# ury_kot_routing.py
#
# Read-only item-to-production-unit routing for KOT generation, cancel KOTs and
# KOT reprints.
#
# An item routes to every `URY Production Unit` in the branch whose
# `item_groups` table contains the item's Item Group. `URY Item Production
# Configuration` is not consulted: an item configuration pinned to one unit used
# to override the Item Group match, so an Item Group listed on two units
# produced only one KOT.

import frappe
from frappe.query_builder import DocType

PRODUCTION_UNIT_DOCTYPE = "URY Production Unit"
PRODUCTION_ITEM_GROUPS_DOCTYPE = "URY Production Item Groups"

# Stable reason code. Treat this string as a contract for callers.
ROUTING_NOT_CONFIGURED = "ROUTING_NOT_CONFIGURED"


class RoutingError(Exception):
    """Raised when routing cannot be resolved at all (missing item or branch).

    `reason_code` is a stable constant above. Callers should branch on
    `reason_code`, not on the message text.
    """

    def __init__(self, reason_code, message=None):
        self.reason_code = reason_code
        super().__init__(message or reason_code)


def resolve_production_units(item_code, branch):
    """Names of the branch's Production Units whose Item Groups contain the
    item's Item Group, in name order.

    Returns an empty list when no unit lists the Item Group; the caller decides
    how to treat an unrouted item.
    """
    if not item_code:
        raise RoutingError(ROUTING_NOT_CONFIGURED, "item_code is required to resolve routing")
    if not branch:
        raise RoutingError(ROUTING_NOT_CONFIGURED, "branch is required to resolve routing")

    item_group = frappe.db.get_value("Item", item_code, "item_group")
    if not item_group:
        return []

    unit = DocType(PRODUCTION_UNIT_DOCTYPE)
    unit_group = DocType(PRODUCTION_ITEM_GROUPS_DOCTYPE)
    rows = (
        frappe.qb.from_(unit)
        .inner_join(unit_group)
        .on((unit_group.parent == unit.name) & (unit_group.parenttype == PRODUCTION_UNIT_DOCTYPE))
        .select(unit.name)
        .distinct()
        .where(unit.branch == branch)
        .where(unit_group.item_group == item_group)
        .orderby(unit.name)
    ).run(as_dict=True)
    return [row.name for row in rows]
