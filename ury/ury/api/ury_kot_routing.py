# ury_kot_routing.py
#
# Read-only item-to-production-unit routing for KOT generation, cancel KOTs and
# KOT reprints.
#
# An item routes to every `URY Production Unit` in the branch whose
# `item_groups` table contains the item's Item Group. The `URY Item Production
# Configuration` unit is used only when no unit lists the Item Group: it used to
# override the Item Group match, so an Item Group listed on two units produced
# only one KOT.

import frappe
from frappe.query_builder import DocType

from ury.ury.api.ury_production_context import resolve_production_context

PRODUCTION_UNIT_DOCTYPE = "URY Production Unit"
PRODUCTION_ITEM_GROUPS_DOCTYPE = "URY Production Item Groups"

# Bought-in goods (bottled drinks and the like) are sold without a kitchen ticket.
POLICY_DIRECT_RETAIL = "DIRECT_RETAIL"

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


def resolve_production_units(item_code, branch, company=None):
    """Names of the branch's Production Units whose Item Groups contain the
    item's Item Group, in name order.

    When no unit lists the Item Group, falls back to the production_unit on the
    item's active URY Item Production Configuration for the branch. Returns an
    empty list when neither applies; the caller decides how to treat an
    unrouted item.
    """
    if not item_code:
        raise RoutingError(ROUTING_NOT_CONFIGURED, "item_code is required to resolve routing")
    if not branch:
        raise RoutingError(ROUTING_NOT_CONFIGURED, "branch is required to resolve routing")

    item_group = frappe.db.get_value("Item", item_code, "item_group")
    if not item_group:
        return _configured_unit(item_code, branch, company)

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
    return [row.name for row in rows] or _configured_unit(item_code, branch, company)


def _configured_unit(item_code, branch, company=None):
    """Fallback for an item whose Item Group is on no unit. Inside sync_order
    pricing and reservation have already resolved the configuration under the
    same (item, branch, company) key, so this adds no query there."""
    context = resolve_production_context(item_code, branch, company=company)
    unit = context.get("production_unit") if context else None
    return [unit] if unit else []


def expects_kitchen_ticket(item_code, branch, company=None):
    """False for an item configured as DIRECT_RETAIL in the branch; an item
    without a configuration is expected in the kitchen."""
    context = resolve_production_context(item_code, branch, company=company)
    return not context or context.get("production_policy") != POLICY_DIRECT_RETAIL


def items_missing_production_unit(item_codes, branch):
    """The given items that can be sold and expect a kitchen ticket but reach
    no Production Unit of the branch, in the given order.

    Leaves out items without a production configuration (the order screens show
    them as unavailable). Returns an empty list for a branch without Production
    Units, where orders are refused.
    """
    units = frappe.get_all(PRODUCTION_UNIT_DOCTYPE, filters={"branch": branch}, pluck="name")
    if not item_codes or not units:
        return []

    routed_groups = set(
        frappe.get_all(
            PRODUCTION_ITEM_GROUPS_DOCTYPE,
            filters={"parent": ["in", units], "parenttype": PRODUCTION_UNIT_DOCTYPE},
            pluck="item_group",
        )
    )
    group_by_item = dict(
        frappe.get_all(
            "Item",
            filters={"name": ["in", list(set(item_codes))]},
            fields=["name", "item_group"],
            as_list=True,
        )
    )
    return [
        item_code
        for item_code in dict.fromkeys(item_codes)
        if group_by_item.get(item_code) not in routed_groups
        and resolve_production_context(item_code, branch)
        and not _configured_unit(item_code, branch)
        and expects_kitchen_ticket(item_code, branch)
    ]


def production_owner_unit(item_code, branch):
    """The one Production Unit whose KOT line carries the item's production
    (MTO Work Orders, manufacture posting), or None when the item routes to no
    unit.

    An Item Group listed on several units puts the item on several KOTs, but it
    is produced once: on the item configuration's production_unit when the item
    routes there (the unit KOT routing used before it ignored the
    configuration), otherwise on the first routed unit.
    """
    if not item_code or not branch:
        return None
    units = resolve_production_units(item_code=item_code, branch=branch)
    if not units:
        return None
    context = resolve_production_context(item_code, branch)
    configured = context.get("production_unit") if context else None
    return configured if configured in units else units[0]


def is_production_owner(production_unit, item_code, branch):
    """False only when the item's production belongs to a different unit's KOT
    line. Unknown scope, or an item that routes nowhere (for example a KOT
    created before its Item Group was removed from a unit), keeps production on
    this line, as before."""
    if not production_unit or not item_code or not branch:
        return True
    owner = production_owner_unit(item_code, branch)
    return owner is None or owner == production_unit
