"""N4: Per-item Work Order creation for MADE_TO_ORDER KOT lines.

Design decision (documented here per this task's instructions): this module
is an ADDITIVE layer, not a replacement of the existing reservation-only MTO
fulfilment path (`ury_mto_fulfilment_service.py` /
`ury_reservation_service.py`). It creates real ERPNext `Work Order` documents
per made-to-order item, part by part, at KOT creation time, alongside --
never instead of -- the reservation-group flow those modules already
implement. This is the lowest-blast-radius choice available:

- `ury_mto_fulfilment_service.py` already documents itself as "additive...
  not called by any live POS flow" for its own exactly-once posting layer;
  this module follows the same additive posture for Work Order creation, so
  a failure or bug here can never regress the reservation/fulfilment path
  those modules own.
- `ury_batch_work_order_adapter.py` deliberately, structurally excludes
  MADE_TO_ORDER items from ITS Work Order integration (see its own
  docstring: "must NOT touch: every-plate Work Order", referring to a
  *batch/aggregated* Work Order flow for PRE_PRODUCED items). This module
  does not conflict with that exclusion -- it is a different, per-order-line
  Work Order flow scoped exclusively to MADE_TO_ORDER items, wired from KOT
  creation rather than any batch/aggregation process. The two modules will
  never both attempt to create a Work Order for the same item: one is
  permanently restricted to non-MTO items, this one is restricted to MTO
  items only.
- Replacing the reservation-only MTO path outright was rejected: it is the
  currently-relied-upon stock authority for MTO fulfilment
  (`fulfil_mto_order` in `ury_mto_fulfilment_service.py` requires an active
  reservation group and would need a coordinated redesign to consume Work
  Order-based stock movements instead). Layering Work Order creation
  alongside it lets Work Orders exist as manufacturing-visibility/planning
  records without requiring any change to the already-reviewed reservation/
  fulfilment contract.

This module reads `URY KOT`, `URY Item Production Configuration` (via
`ury_production_context`'s existing resolver), `BOM`, and (for production
plan linking) `URY Sales Plan Item`, `URY Sales Plan`, and
`Production Plan Item` -- all read-only. It creates/submits `Work Order`
documents and writes back `custom_ury_work_order` onto the KOT item row.
It never touches `ury_batch_manufacture_service.py`,
`ury_fulfilment_posting_service.py`, `ury_production_plan_adapter.py`,
`ury_sales_plan.py`, `ury_reservation_service.py`, or
`ury_mto_fulfilment_service.py`.

Idempotency: the created Work Order's name is written back onto the KOT
item row's `custom_ury_work_order` field (see
`ury/ury/fixtures/custom_field.json`) so a repeated call for the same KOT
never double-creates a Work Order for a row that already has one. Callers
are serialized per KOT by a row lock taken in `create_work_orders_for_kot`:
the post-commit job (`ury_kot_generate.run_kot_create_production`) and a
posting that finds a Work Order missing (`ury_fulfilment_posting_service.
_ensure_work_order_created`) can both call it for the same KOT.

Failure isolation: each item row is processed inside its own
`frappe.db.savepoint`/try-except so one item's failure (e.g. no resolvable
BOM) never blocks Work Order creation for the KOT's other rows. Failures are
logged via `frappe.log_error` and recorded in the returned summary's
`errors` list rather than raised.
"""

import frappe
from erpnext.manufacturing.doctype.work_order.work_order import OverProductionError
from frappe import _
from frappe.utils import flt

from ury.ury.api.ury_kot_routing import is_production_owner
from ury.ury.api.ury_production_context import resolve_production_context

KOT_DOCTYPE = "URY KOT"
WORK_ORDER_DOCTYPE = "Work Order"
BOM_DOCTYPE = "BOM"

MADE_TO_ORDER = "MADE_TO_ORDER"

WORK_ORDER_LINK_FIELD = "custom_ury_work_order"
WORK_ORDER_KOT_ITEM_FIELD = "custom_ury_kot_item"


def _resolve_bom(item_code, configured_bom=None):
    """Resolve an active BOM for `item_code`.

    Prefers the BOM explicitly configured on the item's
    `URY Item Production Configuration` row (if any and still active),
    otherwise falls back to the default/active BOM lookup, read-only, same
    shape as `ury_batch_work_order_adapter._resolve_active_bom` (not
    imported/reused directly since that helper `frappe.throw`s on a miss --
    this module needs a non-raising resolution so a missing BOM is recorded
    as a per-item error instead of aborting the whole KOT).
    """
    if configured_bom and frappe.db.get_value(BOM_DOCTYPE, configured_bom, "docstatus") == 1:
        return configured_bom

    bom_no = frappe.db.get_value(
        BOM_DOCTYPE,
        {"item": item_code, "is_active": 1, "is_default": 1, "docstatus": 1},
        "name",
    )
    if not bom_no:
        bom_no = frappe.db.get_value(
            BOM_DOCTYPE, {"item": item_code, "is_active": 1, "docstatus": 1}, "name"
        )
    return bom_no


def _resolve_production_plan_link(item_code, branch, company, allow_no_work_order_row=False, qty=None):
    """Return (production_plan_name, production_plan_item_name) or (None, None).

    Finds the submitted Production Plan for today that contains `item_code` by
    querying `Production Plan Item` directly -- joined to its parent plan so we
    can filter by ``docstatus = 1`` and ``company`` in one pass.

    Using `planned_start_date = today` (the date the URY Sales Plan adapter
    stamps on every ``po_items`` row from the Sales Plan's ``plan_date``) as
    the date anchor correctly handles multiple Production Plans on the same day:
    we pick the plan that actually carries this item, not just any plan for the
    branch.

    On a URY Sales Plan's plan, only a made-to-order item's own row in the same
    branch is linked. A plan created without a Sales Plan keeps the rules below.

    Returns ``(None, None)`` if no usable submitted plan is found, or if any
    exception occurs.  The Work Order is still created without the links rather
    than blocking the Mosaic serve flow.

    A Production Plan Item row flagged ``custom_ury_no_work_order`` (a
    MADE_TO_ORDER item's own row) means "never build a *batch* Work Order for
    this row from Prepare Production" -- it must NOT prevent an order-triggered
    MTO Work Order from referencing the row it was actually produced for.
    Unflagged rows are always preferred. Flagged rows are returned only when
    ``allow_no_work_order_row`` is set -- which
    :func:`create_work_orders_for_kot` does, having marked its Work Order with
    ``flags.from_mto_kot`` so ``ury_work_order_hooks.validate`` allows the link
    (see that module's "MADE_TO_ORDER item's own row" section). Without that
    carve-out the insert would be refused and the per-item try/except would
    swallow the refusal into ``errors``/log_error, leaving the served order
    with no Work Order at all (the CBTEST / MFG-PP-2026-00025 incident).
    """
    from frappe.query_builder import DocType
    from frappe.utils import getdate

    try:
        today = getdate()

        PP = DocType("Production Plan")
        PPI = DocType("Production Plan Item")
        SP = DocType("URY Sales Plan")

        rows = (
            frappe.qb.from_(PPI)
            .join(PP).on(PP.name == PPI.parent)
            .left_join(SP).on(SP.name == PP.custom_ury_sales_plan)
            .select(
                PPI.name.as_("pp_item_name"),
                PPI.parent.as_("pp_name"),
                PPI.custom_ury_no_work_order.as_("no_work_order"),
            )
            .where(PPI.item_code == item_code)
            .where(PPI.planned_start_date == today)
            .where(PP.docstatus == 1)
            .where(PP.company == company)
            # Prepare Production makes a Sales Plan's other rows and allows one
            # Work Order for each, so an order may link only to its own
            # branch's made-to-order row.
            .where(SP.name.isnull() | ((SP.branch == branch) & (PPI.custom_ury_no_work_order == 1)))
            # A finished plan takes no more Work Orders: link only plans that are
            # still open (the order is then produced unlinked, with its own
            # Manufacture entry).
            .where(PP.status.notin(["Completed", "Closed", "Cancelled"]))
            .run(as_dict=True)
        )
        if qty is not None:
            # ...and only rows with room left for this Work Order. ERPNext refuses
            # a Work Order larger than the row's remaining planned quantity.
            rows = [row for row in rows if _plan_row_has_room(row["pp_item_name"], flt(qty))]

        # Filter in Python rather than in the query: an unflagged row must
        # win over a flagged one regardless of ordering, and only an
        # explicitly MTO-order-triggered caller (allow_no_work_order_row)
        # may fall back to a flagged row at all.
        row = _first_usable_plan_row(rows, allow_no_work_order_row=allow_no_work_order_row)
        if not row:
            return None, None

        return row["pp_name"], row["pp_item_name"]
    except Exception:
        frappe.log_error(
            title="ury_mto_work_order_service._resolve_production_plan_link",
            message=frappe.get_traceback(),
        )
        return None, None


def _plan_row_has_room(pp_item_name, qty):
    planned, ordered = frappe.db.get_value("Production Plan Item", pp_item_name, ["planned_qty", "ordered_qty"]) or (0, 0)
    return flt(planned) - flt(ordered) + 1e-9 >= qty


def _first_usable_plan_row(rows, allow_no_work_order_row=False):
    """First linkable Production Plan Item row.

    Unflagged rows (``custom_ury_no_work_order`` falsy -- covering both 0/1
    flags and unset/NULL rows created outside the URY Sales Plan adapter,
    which a SQL ``== 0`` filter would wrongly drop) always win. When no
    unflagged row exists, a flagged row is returned only if
    ``allow_no_work_order_row`` is set -- the order-triggered MTO KOT path,
    whose Work Order carries ``flags.from_mto_kot`` and is therefore allowed
    by ``ury_work_order_hooks.validate`` to reference its item's own guarded
    row. Returns ``None`` when no row qualifies or the list is empty.
    """
    for row in rows or []:
        if not row.get("no_work_order"):
            return row
    if allow_no_work_order_row:
        for row in rows or []:
            if row.get("no_work_order"):
                return row
    return None


@frappe.whitelist()
def create_work_orders_for_kot(kot_name):
    """For a given URY KOT, create (and submit) one ERPNext Work Order per
    made-to-order line item that has a resolvable BOM, one per part/item --
    idempotent per KOT (skip items that already have a linked Work Order).

    Returns a summary dict: `{"created": [...], "skipped": [...], "errors": [...]}`.
    Never raises for a per-item failure -- each item is processed under its
    own savepoint and any exception is caught, logged via
    `frappe.log_error`, and recorded under `errors`.
    """
    result = {"created": [], "skipped": [], "errors": []}

    if not kot_name or not frappe.db.exists(KOT_DOCTYPE, kot_name):
        result["errors"].append({"kot": kot_name, "reason": "KOT_NOT_FOUND"})
        return result

    # Serialize callers per KOT. The second caller waits here, then sees the
    # first one's Work Order links and skips those rows, so a line never gets
    # two Work Orders. Held until the caller's transaction ends.
    frappe.db.get_value(KOT_DOCTYPE, kot_name, "name", for_update=True)

    kot = frappe.get_doc(KOT_DOCTYPE, kot_name)
    branch = kot.get("branch")

    has_link_field = frappe.get_meta("URY KOT Items").has_field(WORK_ORDER_LINK_FIELD)

    for row in kot.get("kot_items") or []:
        item_code = row.get("item")
        if not item_code:
            continue

        if has_link_field and row.get(WORK_ORDER_LINK_FIELD) and not _is_bundle_row(item_code, branch):
            result["skipped"].append(
                {
                    "item_code": item_code,
                    "reason": "ALREADY_HAS_WORK_ORDER",
                    "work_order": row.get(WORK_ORDER_LINK_FIELD),
                }
            )
            continue

        # The item can sit on several units' KOTs (one Item Group on many
        # units); only the production owner's line gets a Work Order.
        if not is_production_owner(kot.get("production"), item_code, branch):
            result["skipped"].append({"item_code": item_code, "reason": "NOT_PRODUCTION_OWNER"})
            continue

        savepoint = f"ury_mto_wo_{row.name or item_code}"
        frappe.db.savepoint(savepoint)
        try:
            context = resolve_production_context(item_code, branch)
            if not context:
                result["skipped"].append(
                    {
                        "item_code": item_code,
                        "reason": "NOT_CONFIGURED",
                    }
                )
                continue

            line_qty = frappe.utils.flt(row.get("quantity")) or 1
            company = context.get("company")

            is_bundle = context.production_policy == "BUNDLE"
            if is_bundle:
                # One Work Order per MADE_TO_ORDER child, each from its own BOM
                # into its own warehouse (previously only the first child).
                from ury.ury.api.ury_fulfilment_posting_service import _bundle_mto_children

                children = _bundle_mto_children(item_code, branch, company)
                if not children:
                    result["skipped"].append(
                        {
                            "item_code": item_code,
                            "reason": "BUNDLE_HAS_NO_MTO_CHILD",
                        }
                    )
                    continue
                targets = [
                    (
                        child["item"],
                        line_qty * frappe.utils.flt(child["multiplier"]),
                        child["context"].get("bom"),
                        child["context"].get("warehouse") or context.get("warehouse"),
                    )
                    for child in children
                ]
            elif context.production_policy != MADE_TO_ORDER:
                result["skipped"].append(
                    {
                        "item_code": item_code,
                        "reason": "NOT_MADE_TO_ORDER",
                    }
                )
                continue
            else:
                targets = [(item_code, line_qty, context.get("bom"), context.get("warehouse"))]

            created = []
            for target_item, target_qty, configured_bom, target_wh in targets:
                if is_bundle and _existing_work_order_for(row.name, target_item):
                    continue
                created.append(
                    _create_work_order(target_item, target_qty, configured_bom, target_wh, company, branch, row.name)
                )

            if has_link_field and created and not row.get(WORK_ORDER_LINK_FIELD):
                frappe.db.set_value(
                    "URY KOT Items", row.name, WORK_ORDER_LINK_FIELD, created[0]
                )

            for wo_name in created:
                result["created"].append({"item_code": item_code, "work_order": wo_name})
        except Exception as exc:
            frappe.db.rollback(save_point=savepoint)
            frappe.log_error(
                title="ury_mto_work_order_service.create_work_orders_for_kot",
                message=frappe.get_traceback(),
            )
            result["errors"].append({"item_code": item_code, "reason": str(exc)})

    return result


def _is_bundle_row(item_code, branch):
    context = resolve_production_context(item_code, branch)
    return bool(context) and context.production_policy == "BUNDLE"


def _existing_work_order_for(kot_item, production_item):
    if not frappe.get_meta(WORK_ORDER_DOCTYPE).has_field(WORK_ORDER_KOT_ITEM_FIELD):
        return None
    return frappe.db.get_value(
        WORK_ORDER_DOCTYPE,
        {WORK_ORDER_KOT_ITEM_FIELD: kot_item, "production_item": production_item, "docstatus": ["<", 2]},
        "name",
    )


def _create_work_order(target_item, target_qty, configured_bom, target_wh, company, branch, kot_item):
    """Create and submit one order-triggered Work Order; returns its name."""
    bom_no = _resolve_bom(target_item, configured_bom)
    if not bom_no:
        raise frappe.ValidationError(
            _("No active BOM found for item {0}").format(target_item)
        )

    pp_name, pp_item_name = _resolve_production_plan_link(
        target_item, branch, company, allow_no_work_order_row=True, qty=target_qty
    )

    wo_doc = frappe.get_doc(
        {
            "doctype": WORK_ORDER_DOCTYPE,
            "production_item": target_item,
            "bom_no": bom_no,
            "qty": target_qty,
            "company": company,
            "fg_warehouse": target_wh,
            "source_warehouse": target_wh,
            # skip_transfer = 1: ERPNext's validate_work_order() (in
            # Stock Entry) requires the Work Order to be "In Process"
            # before accepting a Manufacture SE. Without this flag the
            # Work Order stays "Not Started" after submit (because no
            # Material Transfer is ever done in the Mosaic serve path)
            # and ERPNext blocks the Manufacture SE entirely. With it,
            # ERPNext skips the transfer-completion check and allows the
            # Manufacture SE to move the Work Order directly from
            # "Not Started" → "In Process" → "Completed".
            "skip_transfer": 1,
            # use_multi_level_bom = 0: only consume the direct BOM
            # components of this item. Sub-assembly explosion is handled
            # separately by the reservation/BOM-compiler layer; having
            # ERPNext recurse into sub-assemblies here would produce a
            # duplicate component deduction on top of what the
            # reservation snapshot already accounts for.
            "use_multi_level_bom": 0,
            # Link to the day's Production Plan and the specific
            # Production Plan Item row for this item. Both are None
            # only when no submitted Production Plan for today
            # carries this item. The row may legitimately be a
            # MADE_TO_ORDER row flagged custom_ury_no_work_order --
            # that flag only forbids BATCH Work Orders from Prepare
            # Production, and this order-triggered Work Order is
            # exactly the "produced from the actual order" case.
            # flags.from_mto_kot below tells ury_work_order_hooks.
            # validate to allow the link to a flagged row.
            "production_plan": pp_name,
            "production_plan_item": pp_item_name,
            # Which KOT item this Work Order serves (bundles create one per
            # made-to-order child; the posting service looks it up by this).
            WORK_ORDER_KOT_ITEM_FIELD: kot_item,
        }
    )

    savepoint = "ury_mto_work_order_link"
    frappe.db.savepoint(savepoint)
    try:
        return _insert_and_submit_work_order(wo_doc)
    except OverProductionError:
        # The Production Plan row is the day's planned quantity. An
        # order-triggered Work Order can exceed what is left on that row;
        # ERPNext then refuses it. The link is for visibility only, so
        # produce the order without it rather than leaving the order with
        # no Work Order.
        frappe.db.rollback(save_point=savepoint)
        fields = wo_doc.as_dict(no_default_fields=True)
        fields.update({"doctype": WORK_ORDER_DOCTYPE, "production_plan": None, "production_plan_item": None})
        return _insert_and_submit_work_order(frappe.get_doc(fields))


def _insert_and_submit_work_order(wo_doc):
    wo_doc.flags.from_mto_kot = True
    wo_doc.insert(ignore_permissions=True)
    wo_doc.flags.ignore_permissions = True
    wo_doc.submit()
    return wo_doc.name
