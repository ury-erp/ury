# Copyright (c) 2023, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import json

import functools
import hashlib
from collections import defaultdict
from contextlib import contextmanager

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt, get_datetime
from erpnext.controllers.queries import item_query
from ury.ury_pos.api import getBranch, getBranchRoom, getRoom, posOpening
from ury.ury.utils.branch_settings import (
	get_branch_menu,
	get_branch_order_type_menu,
	get_branch_room_menu,
	get_branch_settings,
)
from ury.ury_pos.default_customer import get_default_customer_config, resolve_default_customer
from ury.ury.api.ury_kot_generate import ORDER_KOT_TYPES, kot_execute
from ury.ury.api.ury_kot_generate import process_items_for_cancel_kot
from ury.ury.api.ury_order_reservation_service import (
    _line_ref,
    reconcile_order_reservations,
    release_order_reservations,
    resolve_production_context,
    _warehouse_for_context,
)
from ury.ury.api.ury_production_context import (
    prefetch_production_contexts,
    production_context_memo,
    remember_doc,
    request_doc,
)
from ury.ury.api.ury_stock_policy import get_branch_stock_policy
from ury.ury.api.table_occupancy import publish_table_occupancy_updates
from ury.ury.doctype.alert_settings.alert_settings import get_alert_rule
from ury.ury.utils.menu_price import get_selling_rates
from ury.ury.api.ury_kot_notification import create_system_notification, get_users_with_role

from frappe import cache
from ury.ury.api.realtime import publish_to_branch
from ury.ury.utils.branch_access import check_permitted_branches


class URYOrder(Document):
    pass

def _check_table_access(tables):
    frappe.has_permission("URY Table", "read", throw=True)
    check_permitted_branches(frappe.db.get_value("URY Table", table, "branch") for table in tables)


@frappe.whitelist()
def merge_free_tables(table1, table2):
    """Merges two tables in the same room; allows one occupied and one free."""
    return merge_tables_batch(table1, [table2])


@frappe.whitelist()
def merge_tables_batch(anchor_table, tables):

    if isinstance(tables, str):
        tables = json.loads(tables)

    targets = list(
        dict.fromkeys(
            t
            for t in tables
            if t and t != anchor_table
        )
    )

    if not targets:
        frappe.throw(
            _("Select at least one table to merge.")
        )

    _check_table_access([anchor_table, *targets])

    room = frappe.db.get_value(
        "URY Table",
        anchor_table,
        "restaurant_room",
    )

    if not room:
        frappe.throw(
            _("Table not found.")
        )

    # Start from anchor cluster only
    cluster, table_map = _get_merge_cluster(
        anchor_table
    )

    cluster = set(cluster)

    for target in targets:

        target_room = frappe.db.get_value(
            "URY Table",
            target,
            "restaurant_room",
        )

        if target_room != room:
            frappe.throw(
                _("Cannot merge tables from different rooms.")
            )

        target_cluster, _target_table_map = _get_merge_cluster(
            target
        )

        # Prevent importing another merged group
        if len(target_cluster) > 1:
            frappe.throw(
                _(
                    "Cannot merge an already merged table."
                )
            )

        # Prevent occupied table merge
        occupied = frappe.db.get_value(
            "URY Table",
            target,
            "occupied",
        )

        if occupied:
            frappe.throw(
                _("Occupied tables cannot be merged.")
            )

        cluster.add(target)

    if _count_separate_active_orders(cluster) > 1:
        frappe.throw(
            _(
                "Cannot merge tables with separate active orders."
            )
        )

    cluster = sorted(cluster)

    # Make relationships symmetric
    for table in cluster:

        partners = [
            t
            for t in cluster
            if t != table
        ]

        frappe.db.set_value(
            "URY Table",
            table,
            "merged_with",
            ",".join(partners)
            if partners
            else None,
            update_modified=False,
        )

    # Sync order only to selected cluster
    _sync_active_order_with_merge_cluster(
        anchor_table
    )

    _reconcile_open_invoices_for_tables(
        cluster
    )

    frappe.db.commit()

    return True
def _append_merged_partner(table_name, partner):
    merged = frappe.db.get_value(
        "URY Table",
        table_name,
        "merged_with"
    ) or ""
    partners = _parse_merged_with(merged)
    if partner not in partners:
        partners.append(partner)
    frappe.db.set_value(
        "URY Table",
        table_name,
        "merged_with",
        ",".join(sorted(set(partners))),
    )

def _sync_active_order_with_merge_cluster(table):

    members = _get_cluster_table_names(table)

    invoices = frappe.get_all(
        "POS Invoice",
        filters={
            "docstatus": 0,
            "invoice_printed": 0,
        },
        fields=[
            "name",
            "restaurant_table",
            "creation",
        ],
    )

    active = [
        x
        for x in invoices
        if x.restaurant_table in members
    ]

    if not active:
        return

    primary = sorted(
        active,
        key=lambda x: x.creation
    )[0]

    merged_tables = ",".join(
        sorted(
            [
                x
                for x in members
                if x != primary.restaurant_table
            ]
        )
    )

    frappe.db.set_value(
        "POS Invoice",
        primary.name,
        "custom_merged_tables",
        merged_tables,
        update_modified=False,
    )

    for table_name in members:

        frappe.db.set_value(
            "URY Table",
            table_name,
            {
                "occupied": 1,
                "latest_invoice_time": primary.creation,
            },
        )

    publish_table_occupancy_updates(members)

def _parse_merged_with(merged_with):
    if not merged_with:
        return []
    return [partner.strip() for partner in merged_with.split(",") if partner.strip()]


def _table_has_active_order(table_name):
    return bool(
        frappe.db.exists(
            "POS Invoice",
            {
                "docstatus": 0,
                "restaurant_table": table_name,
                "invoice_printed": 0,
            },
        )
    )


def _count_separate_active_orders(table_names):
    return sum(1 for name in table_names if _table_has_active_order(name))


def _get_merge_cluster(table):
    room = frappe.db.get_value("URY Table", table, "restaurant_room")
    if not room:
        frappe.throw(_("Table not found."))

    room_tables = frappe.get_all(
        "URY Table",
        filters={"restaurant_room": room},
        fields=["name", "merged_with", "occupied"],
    )
    table_by_name = {row.name: row for row in room_tables}

    if table not in table_by_name:
        frappe.throw(_("Table not found."))

    visited = set()
    members = []
    queue = [table]

    while queue:
        name = queue.pop(0)
        if name in visited:
            continue
        visited.add(name)
        members.append(name)

        row = table_by_name.get(name)
        if not row:
            continue

        for partner in _parse_merged_with(row.merged_with):
            if partner in table_by_name and partner not in visited:
                queue.append(partner)

    return members, table_by_name


def _get_cluster_table_names(table):
    if not table:
        return []
    try:
        members, _table_map = _get_merge_cluster(table)
        return members
    except Exception:
        return [table]


def _merged_partners_for_primary(primary_table):
    if not primary_table:
        return []
    members = _get_cluster_table_names(primary_table)
    return sorted(name for name in members if name != primary_table)


def _merged_partners_csv(primary_table):
    partners = _merged_partners_for_primary(primary_table)
    return ",".join(partners) if partners else None


def _normalize_merged_partners_csv(csv_value):
    if not csv_value:
        return []
    return sorted(_parse_merged_with(csv_value))


def _reconcile_invoice_merged_tables(invoice, persist=False):
    """Align custom_merged_tables on an invoice with the live table merge cluster."""
    primary = invoice.get("restaurant_table")
    if not primary:
        return invoice

    expected = _merged_partners_for_primary(primary)
    current = _normalize_merged_partners_csv(invoice.get("custom_merged_tables"))

    if expected == current:
        return invoice

    partners_value = ",".join(expected) if expected else None
    invoice.custom_merged_tables = partners_value

    if persist and invoice.get("name"):
        frappe.db.set_value(
            "POS Invoice",
            invoice.name,
            "custom_merged_tables",
            partners_value,
            update_modified=False,
        )

    return invoice


def _table_in_invoice(row, table):
    """Exact membership: the table is the invoice's own table or one of its merged partners."""
    return row.get("restaurant_table") == table or table in _parse_merged_with(row.get("custom_merged_tables"))


def _invoices_holding_table(table, exclude=None, unprinted_only=False, extra_filters=None):
    """Draft POS Invoices that hold `table`, newest first, matched exactly (not by substring)."""
    if not table:
        return []
    filters = {"docstatus": 0}
    if unprinted_only:
        filters["invoice_printed"] = 0
    if extra_filters:
        filters.update(extra_filters)
    excluded = {name for name in (exclude or []) if name}
    rows = frappe.get_all(
        "POS Invoice",
        filters=filters,
        or_filters={
            "restaurant_table": table,
            # Prefilter only; _table_in_invoice drops substring hits such as T1 inside T12.
            "custom_merged_tables": ["like", f"%{table}%"],
        },
        fields=["name", "restaurant_table", "custom_merged_tables", "invoice_printed"],
        order_by="creation desc",
    )
    return [row for row in rows if row.name not in excluded and _table_in_invoice(row, table)]


def _open_invoice_names_for_table(table):
    return {row.name for row in _invoices_holding_table(table)}


def _reconcile_open_invoices_for_tables(table_names):
    seen = set()
    for table in table_names:
        for invoice_name in _open_invoice_names_for_table(table):
            if invoice_name in seen:
                continue
            seen.add(invoice_name)
            invoice = frappe.get_doc("POS Invoice", invoice_name)
            _reconcile_invoice_merged_tables(invoice, persist=True)


TABLE_RELEASE_FIELDS = {
    "occupied": 0,
    "latest_invoice_time": None,
    "merged_with": None,
}


def release_merge_cluster_tables(table_or_tables, commit=True):
    # Pass commit=False from document hooks: Frappe v16 forbids commits inside doc events.

    if isinstance(table_or_tables, (list, tuple, set)):
        cluster = list(table_or_tables)
    else:
        cluster = _get_table_group(table_or_tables)

    for member in cluster:
        frappe.db.set_value(
            "URY Table",
            member,
            TABLE_RELEASE_FIELDS,
            update_modified=False,
        )

    publish_table_occupancy_updates(cluster)

    if commit:
        frappe.db.commit()


# Occupancy only: keeps table merge links (merged_with) intact.
TABLE_OCCUPANCY_RELEASE_FIELDS = {"occupied": 0, "latest_invoice_time": None}


def release_tables_without_open_order(tables, exclude_invoices=None, fields=None):
    """Free tables unless another open, unprinted draft order still holds them.

    Used by release paths for one invoice (submit, cancel, delete, bill print). An older
    invoice settled or reprinted after a new order was taken on the same table must not
    free that table. `fields` defaults to TABLE_RELEASE_FIELDS (also clears merge links).
    """
    fields = fields or TABLE_RELEASE_FIELDS
    released = []
    for table in dict.fromkeys(t for t in (tables or []) if t):
        if _invoices_holding_table(table, exclude=exclude_invoices, unprinted_only=True):
            continue
        frappe.db.set_value("URY Table", table, fields, update_modified=False)
        released.append(table)

    publish_table_occupancy_updates(released)
    return released


@frappe.whitelist()
def release_tables_after_print(invoice):

    invoice_doc = frappe.get_doc(
        "POS Invoice",
        invoice,
    )

    if not frappe.has_permission("POS Invoice", "write", doc=invoice_doc):
        frappe.throw(_("Not permitted to release tables for this invoice"), frappe.PermissionError)

    tables = _get_table_group(
        invoice_doc.restaurant_table,
        invoice_doc.custom_merged_tables,
    )

    release_tables_without_open_order(
        tables, exclude_invoices=[invoice_doc.name], fields=TABLE_OCCUPANCY_RELEASE_FIELDS
    )
    frappe.db.commit()

    return True


def _has_open_pos_invoices_for_cluster(tables):
    """True when an open, unprinted order holds any of `tables` (matched exactly)."""
    return any(_invoices_holding_table(table, unprinted_only=True) for table in tables or [])


@frappe.whitelist()
def unmerge_tables(table):

    _check_table_access([table])

    cluster = _get_cluster_table_names(
        table
    )

    if len(cluster) <= 1:
        frappe.throw(
            _("Table is not merged.")
        )

    if _has_open_pos_invoices_for_cluster(
        cluster
    ):
        frappe.throw(
            _("Cannot unmerge active tables.")
        )

    for member in cluster:

        frappe.db.set_value(
            "URY Table",
            member,
            "merged_with",
            None,
        )

    frappe.db.commit()

    return True


def _get_table_group(restaurant_table, custom_merged_tables=None):
    tables = _get_cluster_table_names(restaurant_table)
    if custom_merged_tables:
        for table_name in custom_merged_tables.split(","):
            table_name = table_name.strip()
            if table_name and table_name not in tables:
                tables.append(table_name)
    return tables


def _has_open_pos_invoices_for_tables(tables):
    return _has_open_pos_invoices_for_cluster(tables)


def _free_tables_if_no_open_invoices(
    restaurant_table,
    custom_merged_tables=None,
):

    if not restaurant_table:
        return

    tables = _get_table_group(
        restaurant_table,
        custom_merged_tables,
    )

    if _has_open_pos_invoices_for_cluster(tables):
        return

    release_merge_cluster_tables(tables)


def _copy_invoice_item_fields(item_row, qty):
    return dict(
        item_code=item_row.item_code,
        item_name=item_row.item_name,
        qty=qty,
        rate=item_row.rate,
        price_list_rate=item_row.price_list_rate,
        base_price_list_rate=item_row.base_price_list_rate,
        comment=item_row.get("comment"),
        custom_course=item_row.get("custom_course"),
        cost_center=item_row.cost_center,
        uom=item_row.uom,
        conversion_factor=item_row.conversion_factor,
        warehouse=item_row.warehouse,
        # Preserve the stable line identity the reservation/KOT layers key
        # on (see ury_order_reservation_service.LINE_REF_FIELDS). A row with
        # a real persisted key carries it forward as-is (sa-arch-splitbill).
        # A LEGACY row with no key (saved before this field existed) must
        # NOT fall back to its own row name: `_previous_line_snapshot` no
        # longer falls back to `name` either (see B02b), so a name-derived
        # key here would be a bogus, client-unmatchable value that also
        # stops `_align_line_keys` from adopting the client's key for this
        # row -- leaving `None` lets the split invoice's own alignment rescue
        # it on the next sync, the same way an un-split legacy invoice does.
        reservation_line_key=item_row.get("reservation_line_key") or None,
    )


@frappe.whitelist()
def split_bill(source_invoice, items_to_move, customer=None):
    """Move selected line items from a printed draft bill to a new sibling POS Invoice."""
    if isinstance(items_to_move, str):
        items_to_move = json.loads(items_to_move)

    source = frappe.get_doc("POS Invoice", source_invoice)

    if not frappe.has_permission("POS Invoice", "write", doc=source):
        frappe.throw(_("Not permitted to split this invoice."), frappe.PermissionError)

    try:
        user_branch = getBranch()
    except frappe.ValidationError:
        if frappe.session.user == "Administrator" or "System Manager" in frappe.get_roles():
            user_branch = None
        else:
            raise

    if user_branch and source.branch != user_branch:
        frappe.throw(_("Not permitted to split invoices from another branch."), frappe.PermissionError)

    # Same ownership / elevated / billing / billed / room gates as sync_order.
    _enforce_order_access(
        source,
        pos_profile_name=source.get("pos_profile"),
        require_modify=True,
        deny_message=_("Not permitted to split this invoice."),
    )

    if source.docstatus != 0:
        frappe.throw(_("Only draft invoices can be split."))

    move_map = {
        row["name"]: float(row["qty"])
        for row in items_to_move
        if row.get("name") and float(row.get("qty", 0)) > 0
    }
    if not move_map:
        frappe.throw(_("Select at least one item to move."))

    total_moving_qty = 0.0
    total_remaining_qty = 0.0
    for item in source.items:
        move_qty = move_map.get(item.name, 0)
        if move_qty > item.qty:
            frappe.throw(
                _("Cannot move more than available quantity for {0}.").format(item.item_name)
            )
        total_moving_qty += move_qty
        total_remaining_qty += item.qty - move_qty

    if total_moving_qty <= 0:
        frappe.throw(_("Select at least one item to move."))
    if total_remaining_qty <= 0:
        frappe.throw(_("At least one item must remain on the original bill."))

    new_invoice = frappe.new_doc("POS Invoice")
    header_fields = [
        "is_pos",
        "update_stock",
        "naming_series",
        "branch",
        "restaurant_table",
        "custom_restaurant_room",
        "custom_merged_tables",
        "waiter",
        "cashier",
        "pos_profile",
        "order_type",
        "no_of_pax",
        "customer",
        "customer_name",
        "selling_price_list",
        "taxes_and_charges",
        "company",
        "currency",
        "conversion_rate",
        "price_list_currency",
    ]
    for field in header_fields:
        if source.get(field) is not None:
            new_invoice.set(field, source.get(field))

    split_group = source.get("custom_split_group") or frappe.generate_hash(length=10)
    source.custom_split_group = split_group

    new_invoice.custom_split_from = source.name
    new_invoice.custom_split_group = split_group
    new_invoice.invoice_printed = 0
    new_invoice.invoice_created = 0

    if customer:
        new_invoice.customer = customer
        new_invoice.customer_name = frappe.db.get_value("Customer", customer, "customer_name")
        new_invoice.mobile_number = frappe.db.get_value("Customer", customer, "mobile_no")

    # Snapshot the pre-split source lines (stable reservation_line_key ->
    # item_code/qty) before anything is mutated/removed below. This is the
    # "previous_items" side of a reconcile_order_reservations() call further
    # down, exactly like sync_order's `past_item` (sa-arch-splitbill: without
    # this, reservations tied to lines that move to the new invoice are
    # never released from the source invoice, and the moved lines arrive on
    # the new invoice with zero reservation coverage).
    previous_source_items = [
        {
            "reservation_line_key": item.get("reservation_line_key") or item.name,
            "item_code": item.item_code,
            "item_name": item.item_name,
            "qty": item.qty,
        }
        for item in source.items
    ]

    items_to_remove = []
    moved_line_keys = set()
    for item in source.items:
        move_qty = move_map.get(item.name, 0)
        if move_qty <= 0:
            continue
        if move_qty >= item.qty:
            new_invoice.append("items", _copy_invoice_item_fields(item, item.qty))
            items_to_remove.append(item)
            moved_line_keys.add(item.get("reservation_line_key") or item.name)
        else:
            new_invoice.append("items", _copy_invoice_item_fields(item, move_qty))
            item.qty -= move_qty

    for item in items_to_remove:
        source.remove(item)

    payment_mode = source.payments[0].mode_of_payment if source.payments else None

    frappe.flags.ury_bill_split = True
    try:
        source.set_missing_values()
        source.run_method("set_missing_values")
        source.calculate_taxes_and_totals()

        new_invoice.set_missing_values()
        new_invoice.run_method("set_missing_values")
        new_invoice.calculate_taxes_and_totals()

        if payment_mode and new_invoice.invoice_created == 0:
            new_invoice.append(
                "payments",
                dict(mode_of_payment=payment_mode, amount=new_invoice.rounded_total),
            )
            new_invoice.invoice_created = 1

        new_invoice.insert()
        new_invoice.reload()
        frappe.db.set_value(
            "POS Invoice",
            new_invoice.name,
            {
                "custom_split_from": source.name,
                "custom_split_group": split_group,
            },
            update_modified=False,
        )
        source.save()

        # Reconcile reservations for both sides of the split, reusing the
        # same reconcile_order_reservations() primitive sync_order already
        # relies on (sa-arch-splitbill) rather than inventing a new
        # reservation lifecycle state or mutating existing `URY Stock
        # Reservation` rows' order_ref in place (that doctype's rows are
        # meant to be an append-only audit trail of what was reserved when
        # -- see ury_stock_reservation.py docstring -- so "moving" a
        # reservation to a different invoice is modelled the same way any
        # other quantity change is: release/shrink the old side, create the
        # new side).
        company = source.company or frappe.db.get_value("Branch", source.branch, "company")

        accepted_source_items = [
            {
                "reservation_line_key": item.get("reservation_line_key") or item.name,
                "item_code": item.item_code,
                "item_name": item.item_name,
                "qty": item.qty,
            }
            for item in source.items
        ]
        if get_branch_stock_policy(branch=source.branch, company=company).reservation_control_enabled:
            reconcile_order_reservations(
                order_ref=source.name,
                previous_items=previous_source_items,
                accepted_items=accepted_source_items,
                branch=source.branch,
                company=company,
                actor=frappe.session.user,
            )

        new_invoice_items = [
            {
                "reservation_line_key": item.get("reservation_line_key") or item.name,
                "item_code": item.item_code,
                "item_name": item.item_name,
                "qty": item.qty,
            }
            for item in new_invoice.items
        ]
        if get_branch_stock_policy(branch=new_invoice.branch, company=company).reservation_control_enabled:
            reconcile_order_reservations(
                order_ref=new_invoice.name,
                previous_items=[],
                accepted_items=new_invoice_items,
                branch=new_invoice.branch,
                company=company,
                actor=frappe.session.user,
            )

        # Best-effort KOT reassignment: URY KOT has a single `invoice` link
        # (not a per-line one), so a KOT can only be reassigned wholesale to
        # the new invoice when EVERY one of its items moved there. A KOT
        # that mixes moved and staying items has no correct single owner
        # under the current schema -- that is a genuine data-model gap
        # (URY KOT Items would need its own invoice/order_ref per row to
        # resolve it), so such KOTs are deliberately left pointing at the
        # source invoice rather than guessed at. Downstream fulfilment
        # posting resolves an order_ref via `_kot_order_ref()` -> KOT.invoice,
        # so this is what lets `mark_item_ready`/posting find the reservation
        # that just moved to the new invoice for fully-moved KOTs.
        if moved_line_keys:
            kot_names = frappe.get_all(
                "URY KOT", filters={"invoice": source.name}, pluck="name"
            )
            for kot_name in kot_names:
                kot_item_rows = frappe.get_all(
                    "URY KOT Items",
                    filters={"parent": kot_name, "parenttype": "URY KOT"},
                    fields=["reservation_line_key"],
                )
                kot_line_keys = {
                    row.reservation_line_key for row in kot_item_rows if row.reservation_line_key
                }
                if kot_line_keys and kot_line_keys.issubset(moved_line_keys):
                    frappe.db.set_value(
                        "URY KOT", kot_name, "invoice", new_invoice.name, update_modified=False
                    )
    finally:
        frappe.flags.ury_bill_split = False

    return {
        "source_invoice": source.name,
        "new_invoice": new_invoice.name,
    }



def _resolve_pos_invoice_naming_series(branch):
    """Resolve the POS Invoice naming series for `branch`.

    Single source of truth for both the dine-in (table) and non-dine-in
    (Take Away/Aggregator) new-invoice paths in `_resolve_or_create_pos_invoice`,
    so they cannot structurally drift apart on this field again. Returns
    None when the branch has no `custom_invoice_series_prefix` configured, so a new POS Invoice falls back to
    ERPNext's default POS Profile series exactly as the dine-in path already
    does in that case.
    """
    return get_branch_settings(branch).get("custom_invoice_series_prefix") or None


def _resolve_or_create_pos_invoice(table, invoiceNo, order_type, is_payment, check_permission=True, override_branch=None):
    """Find an existing draft POS Invoice or build a new (unsaved) one.

    Contains the same lookup/creation logic that used to live inline in
    `get_order_invoice`. When `check_permission` is True (the default, used
    by the staff-facing `get_order_invoice`), the same read-permission and
    branch-match checks `get_order_invoice` used to perform run at the exact
    same point they used to — immediately after an existing invoice is
    loaded, BEFORE any of the unconditional branch/restaurant/price-list
    resolution below — so an unauthorized caller still gets rejected before
    any of that extra work happens, not after.

    Pass `check_permission=False` for a customer-safe caller that has
    already authorized the request through its own mechanism (e.g. a
    verified ordering-session token) rather than a Frappe user session —
    `frappe.has_permission`/`getBranch()` assume a real staff session and
    are not meaningful for an elevated/technical caller.

    `override_branch` lets such a caller supply the branch directly for the
    no-`table` (pickup) path instead of relying on `getBranch()`, which
    resolves branch from `frappe.session.user`'s `URY User` assignment —
    meaningless for an elevated technical user with no such assignment.
    Ignored for the `table` path, which always derives branch from the table.

    Returns (invoice, invoice_name) where invoice_name is None when a new,
    unsaved invoice was created.
    """

    def _enforce_read_permission(invoice):
        if not check_permission:
            return
        if not frappe.has_permission("POS Invoice", "read", doc=invoice):
            frappe.throw(frappe._("Not permitted to view this order"), frappe.PermissionError)
        user_branch = getBranch()
        if invoice.branch and user_branch and invoice.branch != user_branch:
            frappe.throw(frappe._("Not permitted to view orders outside your active branch"), frappe.PermissionError)

    if table:
        extra_filters = {}
        if invoiceNo:
            extra_filters["name"] = invoiceNo
        elif is_payment != "Payments":
            extra_filters["invoice_printed"] = 0

        invoices = _invoices_holding_table(table, extra_filters=extra_filters)
        invoice_name = invoices[0].name if invoices else None
        branch, menu_name, _unused = get_restaurant_and_menu_name(table)

        if invoice_name:
            invoice = frappe.get_doc("POS Invoice", invoice_name)
            _enforce_read_permission(invoice)

            # Captain/waiter ownership + room-access validation (Phase 3): a
            # Captain without elevated/billing access may only view this
            # table's order if they're its assigned waiter and it's within
            # their assigned room. Skipped for a customer-safe/technical
            # caller (check_permission=False) the same way
            # _enforce_read_permission is above — getRoom()/frappe.session
            # assume a real staff session, meaningless for that caller.
            if check_permission:
                _enforce_order_access(
                    invoice, deny_message=frappe._("Not permitted to view this order")
                )

        else:
            invoice = frappe.new_doc("POS Invoice")

            invoice.naming_series = _resolve_pos_invoice_naming_series(branch)

            invoice.is_pos = 1
            invoice.branch = branch

            is_take_away = frappe.db.get_value("URY Table", table, "is_take_away")
            if is_take_away == 1:
                invoice.order_type = "Take Away"
            else:
                invoice.order_type= "Dine In"

        invoice.taxes_and_charges = get_branch_settings(branch).get("custom_default_tax_template")

        invoice.selling_price_list = frappe.db.get_value(
            "Price List", dict(restaurant_menu=menu_name, enabled=1)
        )

        if not getattr(invoice, "customer", None) or invoice.customer == "Guest":
            from ury.ury.api.table_reservation import get_completed_reservation_for_table
            completed_res = get_completed_reservation_for_table(table, branch)
            if completed_res and completed_res.get("customer"):
                invoice.customer = completed_res.get("customer")
                if completed_res.get("customer_name"):
                    invoice.customer_name = completed_res.get("customer_name")
                if completed_res.get("customer_phone"):
                    invoice.mobile_number = completed_res.get("customer_phone")
                if completed_res.get("no_of_pax"):
                    invoice.no_of_pax = completed_res.get("no_of_pax")
                if completed_res.get("name") and not completed_res.get("pos_invoice") and invoice_name:
                    frappe.db.set_value("URY Table Reservation", completed_res.get("name"), "pos_invoice", invoice_name)

        if invoice_name and invoice.restaurant_table:
            _reconcile_invoice_merged_tables(invoice, persist=True)

    else:

        if is_payment == "Payments":
            invoice_name = frappe.get_value(
                "POS Invoice", dict(restaurant_table=table, docstatus=0, name=invoiceNo)
            )

        else:
            invoice_name = frappe.get_value(
                "POS Invoice", dict(docstatus=0, name=invoiceNo)
            )

        if invoice_name:
            invoice = frappe.get_doc("POS Invoice", invoice_name)
            _enforce_read_permission(invoice)

            # Same ownership + room-access validation as the table-lookup
            # branch above, skipped for a customer-safe/technical caller.
            if check_permission:
                _enforce_order_access(
                    invoice, deny_message=frappe._("Not permitted to view this order")
                )

        else:
            invoice = frappe.new_doc("POS Invoice")
            invoice.is_pos = 1

        branch = override_branch or getBranch()
        invoice.branch = branch

        if not invoice_name:
            invoice.naming_series = _resolve_pos_invoice_naming_series(branch)

        # A self-order runs as Administrator, whose own branch can be another one.
        menu = (
            get_branch_menu(override_branch, order_type=order_type, cashier=True)
            if override_branch
            else get_menu_name(order_type)
        )

        if (order_type == "Aggregators" and frappe.db.get_value("Branch", branch, "custom_no_taxes") == 0) or order_type != "Aggregators":
            invoice.taxes_and_charges = get_branch_settings(branch).get("custom_default_tax_template")

        invoice.selling_price_list = frappe.db.get_value(
            "Price List", dict(restaurant_menu=menu, enabled=1)
        )

        if invoice_name and invoice.restaurant_table:
            _reconcile_invoice_merged_tables(invoice, persist=True)

    return invoice, invoice_name


@frappe.whitelist()
def get_order_invoice(table=None, invoiceNo=None, order_type=None, is_payment=None):
    """returns the active invoice linked to the given table"""

    # check_permission defaults to True: read-permission and branch-match
    # checks run inside the helper, immediately after an existing invoice is
    # loaded — the same point they ran at before this function was split.
    invoice, invoice_name = _resolve_or_create_pos_invoice(table, invoiceNo, order_type, is_payment)
    return invoice


def _department_warehouse_for_item(item_code, branch, company):
    """sa-architecture-closure (Gap B): resolve the same department warehouse
    the availability/reservation/fulfilment pipeline uses for this item, via
    `resolve_production_context` + `_warehouse_for_context` -- the exact pair
    `ury_order_reservation_service._reserve_line` already uses to pick a
    warehouse for reservation.

    Returns `None` when the item has no resolvable department-controlled
    production config (e.g. a genuinely direct-retail item, or the
    production-config table/row is missing) -- callers should fall back to
    ERPNext's own default (POS Profile warehouse) in that case, which is
    correct for direct-retail items that aren't tied to a department.
    """
    if not item_code or not branch:
        return None
    try:
        context = resolve_production_context(item_code, branch, company)
    except Exception:
        return None
    if not context:
        return None
    return _warehouse_for_context(context)


def price_items_for_invoice(items, price_list, pos_profile, branch, menu):
    """Resolve course and price for each item and build the invoice item dicts.

    Returns a list of dicts in the same shape previously passed directly to
    `invoice.append("items", ...)` inside `sync_order`. Does not append to
    the invoice itself.

    sa-architecture-closure (Gap B): also resolves each item's
    `department_warehouse` (the same warehouse availability/reservation/
    fulfilment already agree on) and sets it explicitly on the item dict.

    This is load-bearing for stock correctness, not tidiness. The POS
    Invoice itself never posts a stock ledger entry -- `POS Invoice` has no
    `update_stock` field at all. The sale-side deduction happens once per
    session, at POS Closing Entry: consolidation copies each POS Invoice
    Item onto a consolidated `Sales Invoice` **with its warehouse carried
    over verbatim** and sets `update_stock = 1` on that document, whose
    submit writes the SLEs. So the warehouse set here is the warehouse the
    sale is ultimately deducted from, hours later.

    That is what makes a made-to-order item net out correctly: the
    fulfilment posting service receives the finished good into this same
    department warehouse at KOT READY, and closing then issues it from
    there. Weaken this resolution and the two land in different warehouses.

    Items with no resolvable department (genuinely direct-retail) are left
    unset, so ERPNext's own POS Profile default still applies for them --
    they are deducted once, at closing, from that default warehouse.
    """
    company = frappe.db.get_value("Branch", branch, "company")
    item_codes = list(dict.fromkeys(d.get("item") for d in items if d.get("item")))
    # One read each for the courses and prices of all lines, and for the
    # production contexts that give the department warehouse
    # (tracks/sa-sync-order-performance). The first row per item wins, as
    # the per-line `get_value` / `get_list(...)[0]` did.
    courses = {}
    prices = get_selling_rates(item_codes, price_list)
    if item_codes:
        for row in frappe.get_all(
            "URY Menu Item",
            filters={"parent": menu, "item": ["in", item_codes]},
            fields=["item", "course"],
        ):
            courses.setdefault(row.item, row.course)
        prefetch_production_contexts(item_codes, branch)
    cost_center = frappe.db.get_value("POS Profile", pos_profile, "cost_center")

    priced_items = []
    for d in items:
        if d.get("item") not in prices:
            frappe.throw(_("No item price found for Item: {0} in Price List: {1}. Please check the price list settings.").format(d.get("item"), price_list))

        course = courses.get(d.get("item"))
        rate = prices[d.get("item")]
        department_warehouse = _department_warehouse_for_item(d.get("item"), branch, company)
        priced_items.append(
            dict(
                item_code=d.get("item"),
                item_name=d.get("item_name"),
                qty=d.get("qty"),
                reservation_line_key=d.get("reservation_line_key"),
                **({"custom_course": course} if course else {}),
                **({"warehouse": department_warehouse} if department_warehouse else {}),
                comment=d.get("comment"),
                rate=rate,
                price_list_rate=rate,
                base_price_list_rate=rate,
                cost_center=cost_center,
            )
        )

    return priced_items


def _keep_quoted_prices(priced_items, previous_items, invoice_items):
    """Price lines already on the order as they were saved, not as the price
    list reads now.

    `previous_items` is the aligned snapshot of `invoice_items`, row for row.
    A line is matched by its line key, then by item, so a line whose key
    changed (an edited instruction) keeps its price too.
    """
    saved = list(zip(previous_items, invoice_items))
    unmatched = list(priced_items)
    for fields in (("item_code", "reservation_line_key"), ("item_code",)):
        for line in list(unmatched):
            for index, (previous, row) in enumerate(saved):
                if all(line.get(field) == previous.get(field) for field in fields):
                    line["rate"] = row.rate
                    line["price_list_rate"] = row.price_list_rate
                    line["base_price_list_rate"] = row.base_price_list_rate
                    del saved[index]
                    unmatched.remove(line)
                    break


def _has_role(user_roles, role_permitted_rows):
    """True if any role in `user_roles` appears in a POS Profile Table MultiSelect
    of "Role Permitted" rows (e.g. transfer_role_permissions, role_allowed_for_billing,
    role_restricted_for_table_order)."""
    return any(row.role in user_roles for row in (role_permitted_rows or []))


def _ensure_invoice_reservation_ref(invoice):
    if invoice.name:
        return invoice.name

    set_new_name = getattr(invoice, "set_new_name", None)
    if callable(set_new_name):
        set_new_name()

    if not invoice.name:
        frappe.throw(_("Unable to allocate an order reference for stock reservation."), frappe.ValidationError)

    return invoice.name


def _order_ownership_flags(invoice, pos_profile_name=None):
    """Compute the same is_mine / has_elevated_access / is_billing_user /
    can_view / can_modify booleans that `get_table_order_context()` derives
    (Phase 2), for reuse by other endpoints (`get_order_invoice`, `sync_order`,
    `reprint_kot`) without touching that already-reviewed function's body.

    An "order" only has an owner to protect once it actually exists
    (`invoice.name` truthy) — mirrors the `if order: ... else: can_view = True`
    branch in `get_table_order_context()`.
    """
    order_exists = bool(invoice.name)
    is_mine = order_exists and frappe.session.user == invoice.waiter

    pos_profile_name = pos_profile_name or invoice.get("pos_profile")

    has_elevated_access = False
    is_billing_user = False
    if pos_profile_name:
        pos_profile = frappe.get_doc("POS Profile", pos_profile_name)
        user_roles = frappe.get_roles()
        has_elevated_access = _has_role(user_roles, pos_profile.transfer_role_permissions)
        is_billing_user = _has_role(user_roles, pos_profile.role_allowed_for_billing)

    # Administrator/System Manager is exempt from the ownership formula
    # itself, matching this file's own established convention for every
    # getBranch()/getRoom() call elsewhere (e.g. _enforce_order_access below).
    # Without this, an admin account not personally listed in the POS
    # Profile's transfer/billing role tables and not the order's waiter would
    # be hard-denied by checks that previously didn't exist at all.
    is_super_user = frappe.session.user == "Administrator" or "System Manager" in frappe.get_roles()

    can_view = is_super_user or ((is_mine or has_elevated_access or is_billing_user) if order_exists else True)

    invoice_billed = order_exists and bool(invoice.get("invoice_printed"))
    can_modify = is_super_user or (can_view and (not invoice_billed or is_billing_user))

    return {
        "is_mine": is_mine,
        "has_elevated_access": has_elevated_access,
        "is_billing_user": is_billing_user,
        "can_view": can_view,
        "can_modify": can_modify,
    }


def _reduces_sent_items(previous_items, items):
    """Whether `items` holds less of any item than the order already has.

    Compared per item, not per line: one item can sit on several lines, and a
    line-by-line check would miss a reduction spread over them.
    """
    requested_qty = defaultdict(float)
    for row in items:
        requested_qty[row.get("item")] += flt(row.get("qty"))

    previous_qty = defaultdict(float)
    for row in previous_items:
        previous_qty[row["item_code"]] += flt(row["qty"])

    return any(requested_qty[item] < qty for item, qty in previous_qty.items())


def _adds_items(previous_items, items):
    """Whether `items` holds more of any item than the order already has."""
    requested_qty = defaultdict(float)
    for row in items:
        requested_qty[row.get("item")] += flt(row.get("qty"))

    previous_qty = defaultdict(float)
    for row in previous_items:
        previous_qty[row["item_code"]] += flt(row["qty"])

    return any(qty > previous_qty[item] for item, qty in requested_qty.items())


def _reopen_printed_bill(invoice, previous_items, items):
    """Mark a printed table bill as not printed when dishes are added to it.

    The guests are still at the table and the paper bill is out of date. Left
    printed, the bill does not hold its table and a second one can be opened.
    """
    if invoice.invoice_printed != 1 or not invoice.restaurant_table:
        return
    if not _adds_items(previous_items, items):
        return
    # A new party already has an open order there: two would compete for it.
    tables = _get_table_group(invoice.restaurant_table, invoice.custom_merged_tables)
    if any(_invoices_holding_table(t, exclude=[invoice.name], unprinted_only=True) for t in tables):
        return
    invoice.db_set("invoice_printed", 0, update_modified=False)


def _changes_order_details(invoice, customer, no_of_pax, comments):
    """Whether saving would replace the customer, guest count or note of an order that has items.

    `None` means the client did not send the value, so nothing is replaced by it.
    """
    if not (invoice.name and invoice.items):
        return False
    return bool(
        (customer and customer != invoice.customer)
        or (no_of_pax is not None and cint(no_of_pax) != cint(invoice.no_of_pax))
        or (comments is not None and comments != (invoice.custom_comments or ""))
    )


def _drops_saved_notes(previous_items, items):
    """Whether a note saved on an item of the order is missing from `items`."""
    sent_notes = {(row.get("item"), _client_comment(row)) for row in items}
    return any(
        _saved_comment(row) and (row["item_code"], _saved_comment(row)) not in sent_notes
        for row in previous_items
    )


def _throw_order_needs_reload(message):
    frappe.throw(message, title=_("Order Needs Reload"))


def _can_remove_sent_items(pos_profile, invoice=None, pos_profile_name=None):
    """Whether the acting user may reduce or remove an already-sent line.

    The POS Profile `remove_items` flag grants this to everyone on the
    profile. Without it, two groups may still correct a sent order:
    managers (the elevated roles named in `transfer_role_permissions`, the
    same set that gates table and captain transfer) and captains, meaning
    users without the billing role. Billing users (cashiers) need the flag.
    """
    if bool(pos_profile.remove_items):
        return True
    if invoice is None:
        return False
    flags = _order_ownership_flags(invoice, pos_profile_name or pos_profile.name)
    return bool(flags["has_elevated_access"]) or not bool(flags.get("is_billing_user"))


def _enforce_order_access(invoice, pos_profile_name=None, require_modify=False, deny_message=None):
    """Fail-closed ownership + room-scoping gate for reading/modifying an
    existing order. Reuses `_order_ownership_flags()` (Phase 2's ownership
    formula) for the Captain/waiter check, then additionally requires the
    acting user's assigned room (via `getRoom()`, the same `URY User`
    source used elsewhere) to include the order's table room — unless the
    user already has elevated or billing access.
    """
    flags = _order_ownership_flags(invoice, pos_profile_name)
    allowed = flags["can_modify"] if require_modify else flags["can_view"]

    if not allowed:
        frappe.throw(
            deny_message or _("Not permitted to access this order"),
            frappe.PermissionError,
        )

    if flags["has_elevated_access"] or flags["is_billing_user"]:
        return flags

    table = invoice.get("restaurant_table")
    if not table:
        return flags

    table_room = frappe.db.get_value("URY Table", table, "restaurant_room")
    if not table_room:
        return flags

    try:
        assigned_rooms = {row.get("name") for row in getRoom()}
    except frappe.ValidationError:
        if frappe.session.user == "Administrator" or "System Manager" in frappe.get_roles():
            return flags
        raise

    # getRoom() returns room=None for a branch-level (not room-specific)
    # `URY User` assignment — that's "access to every room in the branch",
    # not "assigned to a room named None". Found via live E2E test: a real
    # branch-assigned Captain was wrongly denied here before this check.
    if None not in assigned_rooms and table_room not in assigned_rooms:
        frappe.throw(
            _("Not permitted to access orders outside your assigned room"),
            frappe.PermissionError,
        )

    return flags


def _branch_has_open_pos(branch):
    """True when the branch has at least one submitted Open POS Opening Entry."""
    return bool(
        frappe.db.exists(
            "POS Opening Entry",
            {"branch": branch, "status": "Open", "docstatus": 1},
        )
    )


def _room_has_open_pos(branch, room):
    """True when a multi-cashier opening covers `room` on `branch`."""
    if not room:
        return False
    rows = frappe.db.sql(
        """
        SELECT DISTINCT `tabPOS Opening Entry`.name
        FROM `tabPOS Opening Entry`
        INNER JOIN `tabMultiple Rooms`
            ON `tabMultiple Rooms`.parent = `tabPOS Opening Entry`.name
        WHERE `tabPOS Opening Entry`.branch = %s
            AND `tabPOS Opening Entry`.status = 'Open'
            AND `tabPOS Opening Entry`.docstatus = 1
            AND `tabMultiple Rooms`.room = %s
        LIMIT 1
        """,
        (branch, room),
    )
    return bool(rows)


def _resolve_sync_opening_room(table=None, room=None, invoice=None):
    """Prefer the table's restaurant room over a client-supplied room string."""
    if table:
        table_room = frappe.db.get_value("URY Table", table, "restaurant_room")
        if table_room:
            return table_room
    if invoice and invoice.get("restaurant_table"):
        table_room = frappe.db.get_value(
            "URY Table", invoice.restaurant_table, "restaurant_room"
        )
        if table_room:
            return table_room
    if room:
        return room
    if invoice and invoice.get("custom_restaurant_room"):
        return invoice.custom_restaurant_room
    return None


def _require_open_cashier_session(
    pos_profile,
    branch,
    room=None,
    *,
    billing_user=False,
    order_type=None,
):
    """Fail closed unless a valid open cashier session covers this sync.

    Single-cashier: any open POS Opening Entry on the branch.
    Multi-cashier: open entry must include the table/order room.
    Billing takeaway (no room, non-Dine-In) still requires a branch opening so
    cashier attribution remains valid without inventing a room scope.
    """
    if not branch:
        frappe.throw(_("Cannot sync order without a branch."))

    multi = bool(pos_profile.custom_enable_multiple_cashier)
    is_takeaway_flow = (order_type or "") != "Dine In" and not room

    if multi and billing_user and is_takeaway_flow:
        if not _branch_has_open_pos(branch):
            frappe.throw(
                _("POS is closed. Please open a POS entry before taking orders.")
            )
        return

    if multi:
        if not room or not _room_has_open_pos(branch, room):
            frappe.throw(
                _("POS is closed or no cashier session is open for this room.")
            )
        return

    if not _branch_has_open_pos(branch):
        frappe.throw(_("POS is closed. Please open a POS entry before taking orders."))


def _resolve_menu_for_sync(branch, table=None, room=None, order_type=None):
    """Authoritative menu for sync validation (room-wise / order-type-wise)."""
    if not branch or not frappe.db.exists("Branch", branch):
        return None

    if table:
        _branch, menu, _restaurant = get_restaurant_and_menu_name(table)
        return menu

    settings = get_branch_settings(branch)

    # Room row, then order-type row, then default. Order type is not
    # cashier-gated here and is still consulted when the room has no row.
    if room and settings.custom_room_wise_menu:
        menu = get_branch_room_menu(branch, room)
        if menu:
            return menu

    if order_type and settings.custom_order_type_wise_menu:
        menu = get_branch_order_type_menu(branch, order_type)
        if menu:
            return menu

    return settings.custom_active_menu


def _validate_sync_items_against_menu(
    items,
    past_item,
    branch,
    table=None,
    room=None,
    order_type=None,
):
    """Reject newly added disabled / off-menu lines; keep historic + aggregators.

    Aggregator flows price from Aggregator Settings (not restaurant menu).
    Historic item codes already on the invoice may stay even if later disabled
    or removed from the menu so captains can still update notes/qty of sent lines.
    """
    historic_codes = {prev["item_code"] for prev in (past_item or []) if prev.get("item_code")}
    new_codes = []
    for row in items or []:
        code = row.get("item")
        if code and code not in historic_codes and code not in new_codes:
            new_codes.append(code)

    if not new_codes:
        return

    if order_type == "Aggregators":
        for code in new_codes:
            if frappe.db.get_value("Item", code, "disabled"):
                frappe.throw(
                    _("Item {0} is disabled and cannot be added to the order.").format(code)
                )
        return

    menu = _resolve_menu_for_sync(branch, table=table, room=room, order_type=order_type)
    if not menu:
        frappe.throw(_("Please set an active menu for this restaurant."))

    menu_rows = frappe.get_all(
        "URY Menu Item",
        filters={"parent": menu, "item": ["in", new_codes], "disabled": 0},
        fields=["item"],
    )
    allowed = {row.item for row in menu_rows}

    for code in new_codes:
        if code not in allowed:
            frappe.throw(
                _("Item {0} is not available on the menu.").format(code)
            )
        if frappe.db.get_value("Item", code, "disabled"):
            frappe.throw(
                _("Item {0} is disabled and cannot be added to the order.").format(code)
            )


def _validate_dine_in_pax(no_of_pax, order_type):
    """Dine In requires a positive integer guest count."""
    if order_type != "Dine In":
        return no_of_pax

    try:
        pax = cint(no_of_pax)
    except Exception:
        pax = 0

    # cint("abc") / None / "" -> 0; reject non-positive and non-integral floats.
    if no_of_pax is None or no_of_pax == "" or pax < 1:
        frappe.throw(_("Number of guests must be a positive integer for Dine In orders."))

    if isinstance(no_of_pax, float) and no_of_pax != int(no_of_pax):
        frappe.throw(_("Number of guests must be a positive integer for Dine In orders."))

    if isinstance(no_of_pax, str) and "." in no_of_pax.strip():
        frappe.throw(_("Number of guests must be a positive integer for Dine In orders."))

    return pax


def _has_eligible_captain_transfer_target(branch, room, exclude_user):
    """Whether at least one other user is assigned to `room` under `branch`,
    via the same `URY User` child-table (Branch.user) that captain_transfer()
    itself queries for room-scoped eligibility."""
    if not branch or not room:
        return False

    rows = frappe.db.sql(
        """
        SELECT user
        FROM `tabURY User`
        WHERE parent = %s AND room = %s AND user != %s
        """,
        (branch, room, exclude_user),
    )
    return bool(rows)


@frappe.whitelist()
def get_table_order_context(table):
    """Return table + active order + assignment + a computed permission map for `table`.

    This is the server-authoritative replacement for the ownership check V1
    performed client-side only (`urypos/src/stores/Table.js:379-397`): a
    Captain without elevated (`transfer_role_permissions`) or billing
    (`role_allowed_for_billing`) access may only view/modify a table's order
    if they are its assigned `waiter`. Combines Frappe DocType permission,
    branch/room scoping, and POS Profile capability fields into one payload
    so the frontend doesn't have to re-derive this per component.
    """
    if not table:
        frappe.throw(_("Please select a table"))

    table_doc = frappe.get_doc("URY Table", table)

    if not frappe.has_permission("URY Table", "read", doc=table_doc):
        frappe.throw(_("Not permitted to view this table"), frappe.PermissionError)

    denied_permissions = {
        "view": False,
        "modify": False,
        "reduce_items": False,
        "remove_items": False,
        "transfer_table": False,
        "transfer_captain": False,
        "print_bill": False,
        "reprint_kot": False,
        "settle": False,
        "cancel": False,
    }

    try:
        user_branch = getBranch()
    except frappe.ValidationError:
        if frappe.session.user == "Administrator" or "System Manager" in frappe.get_roles():
            user_branch = None
        else:
            raise

    # Branch scoping: deny outright (mirrors get_order_invoice's branch check)
    # rather than leaking table/order details for a table outside the user's
    # active branch.
    if user_branch and table_doc.branch != user_branch:
        return {
            "table": table_doc.as_dict(),
            "order": None,
            "assignment": None,
            "permissions": denied_permissions,
        }

    # Resolve the active order the same way get_order_invoice does: a draft,
    # not-yet-printed POS Invoice on this table or a table merged into it.
    invoices = _invoices_holding_table(table, unprinted_only=True)
    invoice_name = invoices[0].name if invoices else None

    order = None
    invoice = None
    is_mine = False

    if invoice_name:
        invoice = frappe.get_doc("POS Invoice", invoice_name)

        if not frappe.has_permission("POS Invoice", "read", doc=invoice):
            frappe.throw(_("Not permitted to view this order"), frappe.PermissionError)

        if invoice.branch and user_branch and invoice.branch != user_branch:
            frappe.throw(
                _("Not permitted to view orders outside your active branch"),
                frappe.PermissionError,
            )

        order = invoice.as_dict()
        is_mine = frappe.session.user == invoice.waiter

    assignment = (
        {"waiter": invoice.waiter, "is_mine": is_mine} if invoice else None
    )

    pos_profile_name = invoice.pos_profile if invoice else None
    if not pos_profile_name:
        pos_profile_name = frappe.db.exists("POS Profile", {"branch": table_doc.branch})

    if not pos_profile_name:
        # No POS Profile resolvable for this table's branch: fail closed.
        return {
            "table": table_doc.as_dict(),
            "order": order,
            "assignment": assignment,
            "permissions": denied_permissions,
        }

    pos_profile = frappe.get_doc("POS Profile", pos_profile_name)
    user_roles = frappe.get_roles()

    has_elevated_access = _has_role(user_roles, pos_profile.transfer_role_permissions)
    is_billing_user = _has_role(user_roles, pos_profile.role_allowed_for_billing)

    # Ported V1 ownership check (Table.js:379-397): only applies once a table
    # is occupied. A free table has no owner to protect.
    if order:
        can_view = is_mine or has_elevated_access or is_billing_user
    else:
        can_view = True

    # Room scoping: _enforce_order_access() (used by get_order_invoice/
    # sync_order) additionally requires the acting user's assigned room to
    # cover this table's room, unless elevated/billing — mirror that here so
    # this reported permission map can't say "view: true" for a table the
    # mutation APIs would then hard-deny on the next call.
    if can_view and order and not (has_elevated_access or is_billing_user):
        table_room = table_doc.restaurant_room
        if table_room:
            try:
                assigned_rooms = {row.get("name") for row in getRoom()}
            except frappe.ValidationError:
                assigned_rooms = set() if not (
                    frappe.session.user == "Administrator" or "System Manager" in user_roles
                ) else None
            # getRoom() returns room=None for a branch-level assignment —
            # that means access to every room in the branch, not "assigned
            # to a room named None" (found via live E2E test).
            if assigned_rooms is not None and None not in assigned_rooms and table_room not in assigned_rooms:
                can_view = False

    invoice_billed = bool(order) and order.get("invoice_printed") == 1
    can_modify = can_view and (not order or not invoice_billed or is_billing_user)

    # Managers (elevated roles) and captains (users without the billing role)
    # may correct a sent order even when the profile withholds `remove_items`.
    # Billing users (cashiers) need the flag. Same rule as
    # _can_remove_sent_items(), which sync_order enforces.
    may_remove_sent = (
        bool(pos_profile.remove_items) or has_elevated_access or not is_billing_user
    )
    can_reduce_items = can_modify and may_remove_sent
    can_remove_items = can_modify and may_remove_sent

    # Table transfer has its own role list; elevated access alone (captain
    # transfer roles) no longer grants it. Mirrors table_transfer().
    can_transfer_table = can_modify and _has_role(
        user_roles, pos_profile.get("role_allowed_for_table_transfer")
    )

    # captain_transfer() itself, when custom_enable_multiple_cashier is set,
    # only allows transferring to a captain assigned to the table's own room
    # (queried via the Branch.user "URY User" child table). Mirror that here
    # so the capability reflects whether a transfer is actually possible, not
    # just whether the role is elevated.
    can_transfer_captain = bool(order) and has_elevated_access
    if can_transfer_captain and pos_profile.custom_enable_multiple_cashier:
        can_transfer_captain = _has_eligible_captain_transfer_target(
            table_doc.branch, table_doc.restaurant_room, frappe.session.user
        )

    # Same rule as reprint_kot(): own order, transfer role, billing role or
    # Administrator/System Manager. A plain Captain still cannot reprint
    # another Captain's order.
    is_super_user = frappe.session.user == "Administrator" or "System Manager" in user_roles
    can_reprint_kot = (
        bool(order)
        and bool(pos_profile.custom_enable_kot_reprint)
        and (is_mine or has_elevated_access or is_billing_user or is_super_user)
    )

    # Gated by can_view (not just the bare DocType-level print permission)
    # so a Captain without ownership/elevated/billing access can't bypass the
    # ownership check above by printing another Captain's bill.
    can_print_bill = (
        bool(order)
        and can_view
        and frappe.has_permission("POS Invoice", "print", doc=invoice)
    )

    # Captain has no submit/cancel at the DocType level (see
    # ury/patches/v2_0/default_permissions.py), so these derive from real
    # permission checks rather than a hardcoded role check, and stay correct
    # if DocType permissions change later.
    can_settle = (
        bool(order)
        and is_billing_user
        and frappe.has_permission("POS Invoice", "submit", doc=invoice)
    )
    can_cancel = (
        bool(order)
        and is_billing_user
        and frappe.has_permission("POS Invoice", "cancel", doc=invoice)
    )

    permissions = {
        "view": can_view,
        "modify": can_modify,
        "reduce_items": can_reduce_items,
        "remove_items": can_remove_items,
        "transfer_table": can_transfer_table,
        "transfer_captain": can_transfer_captain,
        "print_bill": can_print_bill,
        "reprint_kot": can_reprint_kot,
        "settle": can_settle,
        "cancel": can_cancel,
    }

    return {
        "table": table_doc.as_dict(),
        "order": order,
        "assignment": assignment,
        "permissions": permissions,
    }


@frappe.whitelist()
def get_captain_context():
    """Return the current session's operational POS context: identity,
    roles, branch, assigned room(s), relevant POS Profile capability fields,
    and current POS opening state.

    Room assignment is sourced from `getRoom()` (`ury.ury_pos.api`), the same
    `URY User` child-table (Branch.user) source used elsewhere for
    branch/room resolution.

    POS opening state mirrors RN `MenuContext.getPos`:
    - single-cashier: branch-wide `posOpening()` (0 = open, 1 = closed)
    - multi-cashier (`custom_enable_multiple_cashier`): room-scoped
      `pos_opening_check().opening_exists` for the user's assigned room
      via `getBranchRoom()` - not any open room on the branch

    Failures while resolving opening state return `opening_state: None`
    (fail closed). Capability field names mirror what
    `derivePOSCapabilities()` in `@ury/core` reads from POS Profile.
    """
    user = frappe.session.user
    user_roles = frappe.get_roles()

    try:
        branch = getBranch()
    except frappe.ValidationError:
        if user == "Administrator" or "System Manager" in user_roles:
            branch = None
        else:
            raise

    rooms = []
    if branch:
        try:
            rooms = getRoom()
        except frappe.ValidationError:
            rooms = []

    pos_profile_name = frappe.db.exists("POS Profile", {"branch": branch}) if branch else None

    pos_profile_context = None
    role_restricted_for_table_order = False
    multi_cashier = False

    if pos_profile_name:
        pos_profile = frappe.get_doc("POS Profile", pos_profile_name)
        multi_cashier = bool(pos_profile.custom_enable_multiple_cashier)

        role_restricted_for_table_order = _has_role(
            user_roles, pos_profile.role_restricted_for_table_order
        )

        pos_profile_context = {
            "name": pos_profile.name,
            "transfer_role_permissions": _has_role(
                user_roles, pos_profile.transfer_role_permissions
            ),
            "role_allowed_for_table_transfer": _has_role(
                user_roles, pos_profile.get("role_allowed_for_table_transfer")
            ),
            "role_allowed_for_billing": _has_role(
                user_roles, pos_profile.role_allowed_for_billing
            ),
            "role_restricted_for_table_order": role_restricted_for_table_order,
            # Serve takeaway: billing roles keep access; the multiselect adds
            # non-billing roles (e.g. captains) without granting settlement.
            "serve_takeaway_allowed": _has_role(user_roles, pos_profile.role_allowed_for_billing)
            or _has_role(user_roles, pos_profile.get("role_allowed_for_serve_takeaway")),
            "remove_items": bool(pos_profile.remove_items),
            "show_image": bool(pos_profile.show_image),
            "custom_enable_kot_reprint": bool(pos_profile.custom_enable_kot_reprint),
            "custom_enable_multiple_cashier": multi_cashier,
            **get_default_customer_config(pos_profile),
        }

    opening_state = None
    if branch:
        try:
            if multi_cashier:
                # RN parity: open only when the user's assigned room has an
                # open POS Opening Entry (tabMultiple Rooms), not when any
                # room on the branch is open.
                check = pos_opening_check()
                opening_state = {"pos_open": bool(check.get("opening_exists"))}
            else:
                # posOpening() returns 1 when no open POS Opening Entry exists
                # for the branch (and msgprints a notice in that case), 0 when
                # open.
                opening_state = {"pos_open": posOpening() == 0}
        except Exception:
            opening_state = None

    return {
        "user": user,
        "roles": user_roles,
        "branch": branch,
        "rooms": rooms,
        "pos_profile": pos_profile_context,
        "role_restricted_for_table_order": role_restricted_for_table_order,
        "opening_state": opening_state,
    }


def _validate_customer_change(invoice, customer):
    """Allow replacing the customer on an open order, except for Aggregators.

    A walk-in or provisional customer is routinely replaced with the real one
    before payment, and the server accepts that. An Aggregators order's customer
    is the aggregator itself and drives its price list, so it must not change.
    """
    if not getattr(invoice, "name", None):
        return

    current = getattr(invoice, "customer", None)
    if current and current != customer and getattr(invoice, "order_type", None) == "Aggregators":
        frappe.throw(_("The customer of an Aggregators order cannot be changed."))


def _previous_line_snapshot(invoice_items):
    """Snapshot the already-saved invoice lines for the previous-vs-current diff.

    The `reservation_line_key` here is the STABLE, client-supplied line
    identity persisted on `POS Invoice Item-reservation_line_key` (the POS
    cart's `uniqueId`, round-tripped back to the client on reload).

    It deliberately does NOT fall back to `item.name`. The child row's
    autoname is regenerated every time `sync_order` rebuilds `invoice.items`,
    so it cannot carry identity across saves — and worse, using it produced a
    `ref:<item>:<rowname>` key on the PREVIOUS side that the CURRENT side
    could never produce, so EVERY edit to an existing line diffed as
    "remove the old line + add a brand-new one". That is what made a plain
    1 -> 2 quantity bump cancel the original KOT and re-raise a full KOT for
    the new quantity instead of raising a clean +1 delta (B02b).

    A row with no persisted key yields `reservation_line_key: None`, which
    lets `_line_key()` in `ury_order_reservation_service` fall back to its
    context/occurrence keying — the same fallback the current-items side
    uses for an unkeyed line, so the two still agree.
    """
    snapshot = []
    for item in invoice_items or []:
        snapshot.append(
            {
                "reservation_line_key": item.get("reservation_line_key") or None,
                "item_code": item.item_code,
                "item_name": item.item_name,
                "qty": item.qty,
                "comments": "",
                "saved_comment": item.get("comment") or "",
            }
        )
    return snapshot


def _normalize_current_line_keys(items):
    """Promote whatever stable line identity the client sent into
    `reservation_line_key`, so it is (a) used by the diff and (b) persisted
    by `price_items_for_invoice` for the NEXT sync's previous-side snapshot.

    `_line_ref` is the shared accessor already used by the reservation and
    KOT-generation sides (`reservation_line_key` / `reservation_line_ref` /
    `line_ref` / `pos_line_ref` / `pos_line_id` / `unique_id` / `uniqueId`),
    so no new client contract is invented here — the POS cart's `uniqueId`
    is accepted as-is.
    """
    for item in items or []:
        if item.get("reservation_line_key"):
            continue
        # `name` is last in LINE_REF_FIELDS and is never present on a client
        # payload; guard anyway so a stray echoed row name cannot become an
        # identity (same trap as the previous-side `or item.name` bug).
        probe = {key: value for key, value in item.items() if key != "name"}
        line_ref = _line_ref(probe)
        if line_ref:
            item["reservation_line_key"] = line_ref
    return items


def _align_line_keys(previous_items, current_items):
    """Give each saved line and its client line one shared `reservation_line_key`.

    Clients send different keys for the same saved line (Serve saves
    "ITEM|||15||0", POS Orders > Edit sends "ITEM-default-no-addons"), and
    desk rows send no key. Unless the keys agree, an unchanged line diffs as
    "old line removed + new line added" and its KOT is repeated.

    Matching runs per item_code, in passes. A row matched in one pass is not
    used by a later pass:
      1. same non-empty key on both sides: already aligned, left as is.
      2. same comment: each remaining client line takes the first remaining
         saved line with an equal comment.
      3. no key sent: each remaining keyless client line takes the first
         remaining saved line.
      4. legacy: an item_code with exactly one saved line without a key and
         exactly one keyed client line left over pairs those two.
    A matched pair shares the saved line's key, else the client's key, else a
    new hash. A keyed client line whose comment matches no remaining saved
    line stays unmatched on purpose, so a changed instruction shows as a
    cancel plus a new line.

    Mutates both lists in place and returns (previous_items, current_items).
    """
    previous_items = previous_items or []
    current_items = current_items or []
    item_codes = {p.get("item_code") for p in previous_items} | {
        _client_item_code(c) for c in current_items
    }
    for item_code in sorted(code for code in item_codes if code):
        prev_rows = [p for p in previous_items if p.get("item_code") == item_code]
        cur_rows = [c for c in current_items if _client_item_code(c) == item_code]
        for prev, cur in _pair_item_rows(prev_rows, cur_rows):
            key = _key_of(prev) or _key_of(cur) or frappe.generate_hash(length=10)
            prev["reservation_line_key"] = key
            cur["reservation_line_key"] = key
    return previous_items, current_items


def _pair_item_rows(prev_rows, cur_rows):
    """Return (saved row, client row) pairs for one item_code; see `_align_line_keys`."""
    # Pass 1: keys present on both sides are already aligned.
    shared = {_key_of(p) for p in prev_rows if _key_of(p)} & {_key_of(c) for c in cur_rows if _key_of(c)}
    free_prev = [p for p in prev_rows if _key_of(p) not in shared]
    free_cur = [c for c in cur_rows if _key_of(c) not in shared]
    pairs = []

    # Pass 2: same comment.
    unmatched_cur = []
    for cur in free_cur:
        saved, free_prev = _take_first(free_prev, lambda p: _saved_comment(p) == _client_comment(cur))
        if saved is None:
            unmatched_cur.append(cur)
        else:
            pairs.append((saved, cur))
    free_cur = unmatched_cur

    # Pass 3: client sent no key.
    unmatched_cur = []
    for cur in free_cur:
        if _key_of(cur) or not free_prev:
            unmatched_cur.append(cur)
        else:
            pairs.append((free_prev.pop(0), cur))
    free_cur = unmatched_cur

    # Pass 4: legacy saved row without a key, one keyed client line left.
    unkeyed_saved = [p for p in prev_rows if not _key_of(p)]
    keyed_client = [c for c in free_cur if _key_of(c)]
    if len(unkeyed_saved) == 1 and len(keyed_client) == 1:
        if any(p is unkeyed_saved[0] for p in free_prev):
            pairs.append((unkeyed_saved[0], keyed_client[0]))

    return pairs


def _take_first(rows, predicate):
    """Return (first row matching `predicate` or None, the other rows)."""
    for index, row in enumerate(rows):
        if predicate(row):
            return row, rows[:index] + rows[index + 1 :]
    return None, rows


def _key_of(row):
    return row.get("reservation_line_key")


def _client_item_code(row):
    return row.get("item") or row.get("item_code")


def _saved_comment(row):
    return str(row.get("saved_comment") or "").strip()


def _client_comment(row):
    return str(row.get("comment") or row.get("comments") or "").strip()


def _resolve_order_type_change(invoice_name, order_type, posprofile):
    """Describe an order type change on an existing invoice, or return None.

    Changing the order type of an open invoice is allowed only when the POS
    Profile has "Enable Order Type Edit" (`custom_edit_order_type`) set.
    """
    if not invoice_name or not order_type:
        return None

    existing = frappe.db.get_value(
        "POS Invoice",
        invoice_name,
        ["order_type", "restaurant_table", "custom_merged_tables"],
        as_dict=True,
    )
    if not existing or not existing.order_type or existing.order_type == order_type:
        return None

    if not cint(posprofile.get("custom_edit_order_type")):
        frappe.throw(
            _("Changing the order type is not enabled in the POS Profile."),
            frappe.PermissionError,
        )

    # Every table the invoice currently holds (primary + merged partners). The
    # ones the order will no longer occupy are freed after the save; entering
    # Dine In removes the newly chosen table from this list.
    release = []
    for t in [existing.restaurant_table] + (existing.custom_merged_tables or "").split(","):
        t = (t or "").strip()
        if t and t not in release:
            release.append(t)

    return {
        "old": existing.order_type,
        "new": order_type,
        "release": release,
    }


def _apply_order_type_change(invoice, change, table):
    """Re-resolve table, price list and taxes on an invoice whose order type changed.

    The invoice must have been loaded without a table lookup, so its price list
    comes from the new order type's menu (`get_menu_name`, which honours
    "Order Type Wise Menu"). Returns the table `sync_order` should use: the
    requested table for Dine In, otherwise None. Tables of an order that leaves
    a table are released by the caller after the invoice saves
    (`change["release"]`).
    """
    if change["new"] == "Dine In":
        if not table:
            frappe.throw(_("Please select a table for a Dine In order."))
        if table != invoice.restaurant_table and (
            frappe.db.get_value("URY Table", table, "occupied") or _open_invoice_names_for_table(table)
        ):
            frappe.throw(_("Table {0} is already occupied.").format(table))

        table_branch, menu_name, _restaurant = get_restaurant_and_menu_name(table)
        # Tables the order held before (e.g. a take-away table) are freed,
        # except the one it is now seated at.
        change["release"] = [t for t in change["release"] if t != table]
        invoice.restaurant_table = table
        invoice.custom_merged_tables = None
        invoice.taxes_and_charges = get_branch_settings(table_branch).get("custom_default_tax_template")
        invoice.selling_price_list = frappe.db.get_value(
            "Price List", dict(restaurant_menu=menu_name, enabled=1)
        )
        return table

    invoice.restaurant_table = None
    invoice.custom_merged_tables = None

    if change["new"] == "Aggregators":
        branch_applies_taxes = frappe.db.get_value("Branch", invoice.branch, "custom_no_taxes") == 0
        if not branch_applies_taxes:
            # The non-table lookup leaves the previous template in place for
            # this case; an Aggregators order without taxes must not keep it.
            invoice.taxes_and_charges = None
            invoice.set("taxes", [])
    # Aggregators price list is resolved from Aggregator Settings in sync_order.
    return None


def _with_request_memos(fn):
    """Run `fn` with the production context and table reservation memos on.

    Pricing, reservation and KOT routing each resolve the same items'
    production configuration, and `sync_order` and the POS Invoice hooks each
    check the same table's reservation; inside one order request each is read
    once (tracks/sa-sync-order-performance).
    """

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        from ury.ury.api.table_reservation import table_reservation_memo

        with production_context_memo(), table_reservation_memo():
            return fn(*args, **kwargs)

    return wrapper


# How long a send waits for another send on the same table/order to finish.
SYNC_ORDER_LOCK_TIMEOUT = 15
# A request id replays its first result this long (covers a retry after a lost response).
SYNC_REQUEST_REPLAY_TTL = 300
# A table-less order with the same content from the same user replays within this window.
SYNC_DUPLICATE_WINDOW = 10


def _sync_order_lock_name(table, invoice, order_type):
    """Name the lock that serialises sends touching the same table or order.

    A table order locks on the table, so two sends for one table never both
    pass the "no open invoice here" check. An edit of a table-less order locks
    on the invoice; a new table-less order locks per user and order type.
    """
    if table:
        scope = f"table:{table}"
    elif invoice:
        scope = f"invoice:{invoice}"
    else:
        scope = f"user:{frappe.session.user}:{order_type or ''}"
    return "sync_order_" + hashlib.sha1(scope.encode()).hexdigest()[:20]


@contextmanager
def _serialized_order_sync(lock_name):
    """Hold the lock for one send and read fresh data once it is held.

    The wait ends only after the earlier send has committed, so the open-invoice
    lookup inside sees the invoice that send created. The commit on entry ends
    the transaction opened by the request so its next read is a new snapshot.
    """
    from frappe.utils.file_lock import LockTimeoutError
    from frappe.utils.synchronization import filelock

    try:
        with filelock(lock_name, timeout=SYNC_ORDER_LOCK_TIMEOUT):
            if not frappe.flags.in_test:
                frappe.db.commit()
            yield
    except LockTimeoutError:
        frappe.throw(
            _(
                "Another update for this order is still in progress. Wait a moment and check "
                "the order list before sending again."
            ),
            title=_("Order Busy"),
        )


def _request_replay_key(request_id):
    return f"ury_sync_order_request:{frappe.local.site}:{frappe.session.user}:{request_id}"


def _duplicate_window_key(items, customer, order_type):
    content = json.dumps(
        [frappe.session.user, order_type, customer, items], sort_keys=True, default=str
    )
    digest = hashlib.sha1(content.encode()).hexdigest()
    return f"ury_sync_order_content:{frappe.local.site}:{digest}"


def _recorded_invoice(key, open_only):
    """Return the invoice an earlier send recorded under `key`, if it still exists."""
    name = frappe.cache.get_value(key)
    if not name:
        return None
    filters = {"name": name}
    if open_only:
        filters["docstatus"] = 0
    if not frappe.db.exists("POS Invoice", filters):
        return None
    return frappe.get_doc("POS Invoice", name)


def _record_invoice(key, result, ttl):
    name = result.get("name") if isinstance(result, dict) else None
    if name:
        frappe.cache.set_value(key, name, expires_in_sec=ttl)
        not_sent = result.get("items_not_sent_to_kitchen")
        if not_sent:
            frappe.cache.set_value(_not_sent_key(key), not_sent, expires_in_sec=ttl)


def _not_sent_key(key):
    return f"{key}:not_sent_to_kitchen"


def _order_reply(invoice, not_sent):
    """The saved order, with the dishes of this send that no kitchen unit received."""
    order = invoice.as_dict()
    order["items_not_sent_to_kitchen"] = list(not_sent or [])
    return order


def _replayed_order(key, open_only):
    """The reply of an earlier send recorded under `key`, warning included, or None."""
    invoice = _recorded_invoice(key, open_only)
    if not invoice:
        return None
    return _order_reply(invoice, frappe.cache.get_value(_not_sent_key(key)))


@frappe.whitelist()
@_with_request_memos
def sync_order(
    items,
    cashier,
    owner,
    mode_of_payment,
    customer,
    no_of_pax,
    last_invoice,
    waiter,
    pos_profile,
    last_modified_time=None,
    table=None,
    invoice=None,
    comments=None,
    order_type=None,
    aggregator_id=None,
    room=None,
    merged_tables=None,
    request_id=None,
):
    """Create or update an order, once per request.

    Sends for the same table (or order) run one at a time, so a double tap or a
    send that overlaps a slow earlier one cannot create a second invoice. A
    request that carries a `request_id` already handled returns that result
    instead of running again, which makes a retry after a lost response safe.
    """
    if request_id is not None and (not isinstance(request_id, str) or len(request_id) > 64):
        frappe.throw(_("Invalid request id."), title=_("Invalid Order Request"))

    lock_name = _sync_order_lock_name(table, invoice, order_type)

    with _serialized_order_sync(lock_name):
        replay_key = _request_replay_key(request_id) if request_id else None
        if replay_key:
            earlier = _replayed_order(replay_key, open_only=False)
            if earlier:
                return earlier

        # Older clients send no request id; for them, an identical new table-less
        # order inside a few seconds is the same tap, not a second customer.
        window_key = None
        if not request_id and not table and not invoice:
            window_key = _duplicate_window_key(items, customer, order_type)
            earlier = _replayed_order(window_key, open_only=True)
            if earlier:
                return earlier

        result = _sync_order(
            items,
            cashier,
            owner,
            mode_of_payment,
            customer,
            no_of_pax,
            last_invoice,
            waiter,
            pos_profile,
            last_modified_time=last_modified_time,
            table=table,
            invoice=invoice,
            comments=comments,
            order_type=order_type,
            aggregator_id=aggregator_id,
            room=room,
            merged_tables=merged_tables,
        )

        if replay_key:
            _record_invoice(replay_key, result, SYNC_REQUEST_REPLAY_TTL)
        if window_key:
            _record_invoice(window_key, result, SYNC_DUPLICATE_WINDOW)

        # Publish the invoice before the lock is released so the next send sees it.
        if not frappe.flags.in_test:
            frappe.db.commit()
        return result


def _sync_order(
    items,
    cashier,
    owner,
    mode_of_payment,
    customer,
    no_of_pax,
    last_invoice,
    waiter,
    pos_profile,
    last_modified_time=None,
    table=None,
    invoice=None,
    comments=None,
    order_type=None,
    aggregator_id=None,
    room=None,
    merged_tables=None,
):

    user_role = frappe.get_roles()
    posprofile = request_doc("POS Profile", pos_profile)
    
    billing_user = any(
        role.role in user_role for role in posprofile.role_allowed_for_billing
    )

    # Check if the last invoice was already billed
    if (
        last_invoice
        and frappe.db.get_value("POS Invoice", last_invoice, "invoice_printed") == 1
        and (not billing_user)
    ):
        frappe.msgprint(
            title="Invoice Already Billed",
            indicator="red",
            msg=("This order has already been billed. Please reload the page."),
        )
        return {"status": "Failure"}

    # The table lookup below can find an open order the client did not know about.
    # The desk form names the order it edits in `last_invoice` only.
    is_new_cart = not invoice and not last_invoice

    order_type_change = _resolve_order_type_change(invoice, order_type, posprofile)
    previous_order_type = previous_customer = None  # stays unset when the order type changes
    if order_type_change:
        # Load by name without the table lookup: the price list then comes from
        # the new order type's menu, and a requested Dine In table (not the
        # invoice's current one) would not be found by a table lookup.
        invoice = get_order_invoice(None, invoice, order_type)
        table = _apply_order_type_change(invoice, order_type_change, table)
    else:
        invoice = get_order_invoice(table, invoice,order_type)
        previous_order_type, previous_customer = invoice.order_type, invoice.customer

    if invoice.name and not frappe.has_permission("POS Invoice", "write", doc=invoice):
        frappe.throw(_("Not permitted to modify this order"), frappe.PermissionError)

    # Reuse Phase 2's ownership formula (_has_role + is_mine/elevated/billing)
    # directly: block a Captain from modifying another Captain's table order,
    # and block modification of an already-billed/printed invoice unless the
    # acting user holds billing access. Only applies once an order actually
    # exists — a brand-new invoice has no owner or billed state to protect.
    elevated_user = _has_role(user_role, posprofile.transfer_role_permissions)
    if invoice.name:
        is_mine = frappe.session.user == invoice.waiter
        can_view_order = is_mine or elevated_user or billing_user
        if not can_view_order:
            frappe.throw(_("Not permitted to modify this order"), frappe.PermissionError)

        if bool(invoice.invoice_printed) and not billing_user:
            frappe.throw(
                _("This order has already been billed and cannot be modified."),
                frappe.PermissionError,
            )

    # role_restricted_for_table_order enforcement + requested-table
    # branch/room validation. Applies to both new and existing orders since
    # `table` reflects the table currently being requested, not just the
    # invoice's already-persisted restaurant_table.
    if table:
        table_branch, table_room = frappe.db.get_value(
            "URY Table", table, ["branch", "restaurant_room"]
        ) or (None, None)

        if not table_branch:
            frappe.throw(_("Table not found."), frappe.PermissionError)

        # Enforce server-side reservation lock check ONLY for NEW table orders or table changes
        is_new_order = not bool(getattr(invoice, "name", None)) or (
            getattr(invoice, "restaurant_table", None) and invoice.restaurant_table != table
        ) or bool(order_type_change and order_type_change["new"] == "Dine In")
        if is_new_order and (order_type == "Dine In" or (invoice and getattr(invoice, "order_type", None) == "Dine In")):
            from ury.ury.api.table_reservation import check_table_reservation, parse_to_datetime
            active_res = check_table_reservation(table)
            if active_res and active_res.get("is_lock_window_active") and active_res.get("status") == "Confirmed":
                res_time_raw = active_res.get("reserved_at")
                formatted_res_time = ""
                if res_time_raw:
                    try:
                        res_dt = parse_to_datetime(res_time_raw)
                        formatted_res_time = res_dt.strftime("%I:%M %p").lstrip("0")
                    except Exception:
                        formatted_res_time = str(res_time_raw)
                frappe.throw(
                    _("Table {0} is reserved for {1}. Please choose another table.").format(table, formatted_res_time)
                )

        try:
            requesting_user_branch = getBranch()
        except frappe.ValidationError:
            if frappe.session.user == "Administrator" or "System Manager" in user_role:
                requesting_user_branch = None
            else:
                raise

        if requesting_user_branch and table_branch != requesting_user_branch:
            frappe.throw(
                _("Not permitted to take orders for a table outside your active branch."),
                frappe.PermissionError,
            )

        if table_room and not (elevated_user or billing_user):
            try:
                assigned_rooms = {row.get("name") for row in getRoom()}
            except frappe.ValidationError:
                if frappe.session.user == "Administrator" or "System Manager" in user_role:
                    assigned_rooms = None
                else:
                    raise

            # getRoom() returns room=None for a branch-level assignment —
            # that means access to every room in the branch, not "assigned
            # to a room named None" (found via live E2E test: this exact
            # throw wrongly blocked a real branch-assigned Captain).
            if assigned_rooms is not None and None not in assigned_rooms and table_room not in assigned_rooms:
                frappe.throw(
                    _("Not permitted to take orders for a table outside your assigned room."),
                    frappe.PermissionError,
                )

    version_checked = bool(last_invoice and last_modified_time)
    if version_checked:
        lastModifiedTime = invoice.modified
        from datetime import datetime

        if isinstance(last_modified_time, str):
            try:
                last_modified_time = datetime.strptime(
                    last_modified_time, "%Y-%m-%d %H:%M:%S.%f"
                )
            except ValueError:
                last_modified_time = datetime.strptime(
                    last_modified_time, "%Y-%m-%d %H:%M:%S"
                )
        if isinstance(lastModifiedTime, str):
            try:
                lastModifiedTime = datetime.strptime(
                    lastModifiedTime, "%Y-%m-%d %H:%M:%S.%f"
                )
            except ValueError:
                lastModifiedTime = datetime.strptime(
                    lastModifiedTime, "%Y-%m-%d %H:%M:%S"
                )
        if lastModifiedTime != last_modified_time:
            frappe.msgprint(
                title="Order has been modified",
                indicator="red",
                msg=(
                    "This order has been modified. Please reload the page to retrieve the latest edits."
                ),
            )
            return {"status": "Failure"}
    else:
        # Saving a new cart would replace the items of the order already open on
        # the table, so billing users are stopped too. They may still reuse an
        # order whose items were all removed: the POS shows that table as empty.
        overwrites_open_order = is_new_cart and bool(invoice.items)
        if invoice.name and invoice.invoice_printed == 0 and (not billing_user or overwrites_open_order):
            frappe.msgprint(
                title="Table occupied ",
                indicator="red",
                msg=("{0} is already occupied . Please refresh the page.").format(
                    table
                ),
            )
            return {"status": "Failure"}

        if _changes_order_details(invoice, customer, no_of_pax, comments):
            _throw_order_needs_reload(
                _("The customer, guest count or note of this order would be replaced, but it may have changed on another screen. Please reload the page and open the order again.")
            )

    # New order with no customer from the client (older cached client, offline
    # replay, legacy POS, kiosk): fall back to the POS Profile's configured
    # default for this order type. Never overrides a customer the client sent,
    # and never applies to an existing order.
    if not customer and not invoice.name:
        customer = resolve_default_customer(
            posprofile, order_type or getattr(invoice, "order_type", None)
        )

    if not customer:
        frappe.throw("Please enter valid customer details")
    else:
        if not order_type_change:
            _validate_customer_change(invoice, customer)
        invoice.customer = customer

    if order_type:
        invoice.order_type = order_type

    # role_restricted_for_table_order stops this role from opening a Dine-In
    # table order (a new order, or converting an order to Dine In). It may
    # still add items to an existing Dine-In order; removing sent items stays
    # governed by `remove_items` (see _can_remove_sent_items).
    if (
        invoice.order_type == "Dine In"
        and (not invoice.name or order_type_change)
        and _has_role(user_role, posprofile.role_restricted_for_table_order)
    ):
        frappe.throw(
            _("You are not permitted to take Dine In table orders."),
            frappe.PermissionError,
        )

    customerdoc = frappe.get_doc("Customer", customer)
    invoice.customer_name = customerdoc.customer_name
    invoice.mobile_number = customerdoc.mobile_number
    previous_comments = invoice.get("custom_comments")
    if comments is not None:
        invoice.custom_comments = comments
    effective_order_type = order_type or invoice.order_type
    invoice.no_of_pax = _validate_dine_in_pax(no_of_pax, effective_order_type)
    invoice.pos_profile = pos_profile
    invoice.company = posprofile.company
    invoice.currency = posprofile.currency
    opening_room = _resolve_sync_opening_room(table=table, room=room, invoice=invoice)
    _require_open_cashier_session(
        posprofile,
        invoice.branch,
        room=opening_room,
        billing_user=billing_user,
        order_type=effective_order_type,
    )
    
    # Secure server-side attribution of cashier and waiter
    multiple_cashier = posprofile.custom_enable_multiple_cashier
    if multiple_cashier:
        pos_opening_list = frappe.db.sql("""
            SELECT DISTINCT `tabPOS Opening Entry`.name 
            FROM `tabPOS Opening Entry`
            INNER JOIN `tabMultiple Rooms` 
            ON `tabMultiple Rooms`.parent = `tabPOS Opening Entry`.name
            WHERE `tabPOS Opening Entry`.branch = %s
            AND `tabPOS Opening Entry`.status = 'Open'
            AND `tabPOS Opening Entry`.docstatus = 1
            AND `tabMultiple Rooms`.room = %s
        """, (invoice.branch, opening_room or room), as_dict=True)

        pos_opened_cashier = frappe.db.get_value("POS Opening Entry", pos_opening_list[0].name, "user") if pos_opening_list else None

        main_cashier = None
        for user_details in posprofile.applicable_for_users:
            if user_details.custom_main_cashier:
                main_cashier = user_details.user
        
        if frappe.session.user == main_cashier:
            invoice.cashier = main_cashier
        else:
            invoice.cashier = pos_opened_cashier
    else:
        invoice.cashier = posprofile.applicable_for_users[0].user if posprofile.applicable_for_users else frappe.session.user

    if not invoice.waiter:
        invoice.waiter = frappe.session.user

    invoice.custom_aggregator_id = aggregator_id
    invoice.custom_restaurant_room = room
    if not invoice.restaurant_table:
        invoice.restaurant_table = table

    if invoice.restaurant_table:
        _reconcile_invoice_merged_tables(invoice)
    
    if order_type == "Aggregators":
        price_list = frappe.db.get_value("Aggregator Settings",{"customer": customer, "parent": invoice.branch, "parenttype": "Branch"},"price_list",)
        
        if not price_list:
            frappe.throw(f"Price list for customer {customer} in branch {invoice.branch} not found in Aggregator Settings.")
    else:
        price_list = invoice.selling_price_list

    # dummy payment
    if invoice.invoice_created == 0:
        invoice.append(
            "payments",
            dict(mode_of_payment=mode_of_payment, amount=invoice.grand_total),
        )
        invoice.invoice_created = 1

    past_item = _previous_line_snapshot(invoice.items)

    # Conditional checking for 'items' type:
    # - 'ury': JSON passed, hence using isinstance
    # - 'ury_pos': Already formatted list, hence using else
    if isinstance(items, str):
        items = json.loads(items)

    # Preserve the stable line identity supplied by POS clients. This is
    # required so same-item lines cannot be reconciled into one reservation,
    # AND so a quantity change on an existing line matches its own previous
    # line instead of diffing as remove+add (B02b).
    items = _normalize_current_line_keys(items)
    past_item, items = _align_line_keys(past_item, items)

    # Reduction/removal permission: gate any decrease in a previously-sent
    # item's quantity (including full removal) by POS Profile `remove_items`,
    # matching Phase 2's can_reduce_items/can_remove_items derivation. Managers
    # (elevated roles) and non-billing users (captains) may still correct a sent
    # order even when the profile withholds this from billing users (cashiers)
    # — see _can_remove_sent_items().
    if _reduces_sent_items(past_item, items):
        if not _can_remove_sent_items(posprofile, invoice=invoice, pos_profile_name=pos_profile):
            frappe.throw(
                _("You are not permitted to reduce or remove items from this order."),
                frappe.PermissionError,
            )
        # Without the time the client last saw the order, a missing item may be
        # one that another screen added since, not one this user removed.
        if not version_checked:
            _throw_order_needs_reload(
                _("Items on this order would be removed, but it may have changed on another screen. Please reload the page and open the order again.")
            )

    if not version_checked and _drops_saved_notes(past_item, items):
        _throw_order_needs_reload(
            _("An item note on this order would be removed, but it may have changed on another screen. Please reload the page and open the order again.")
        )

    # Reject newly-added lines that are disabled or off the active menu
    # before pricing runs; historic lines already on the invoice are exempt
    # (see _validate_sync_items_against_menu docstring).
    _validate_sync_items_against_menu(
        items,
        past_item,
        invoice.branch,
        table=table,
        room=opening_room or room,
        order_type=effective_order_type,
    )

    menu = _resolve_menu_for_sync(invoice.branch, table=table or invoice.restaurant_table, room=opening_room or room, order_type=effective_order_type) or frappe.db.get_value("URY Menu", {"branch": invoice.branch}, "name")

    priced_items = price_items_for_invoice(items, price_list, pos_profile, invoice.branch, menu)
    # A new order type, or another aggregator, means another price list.
    if invoice.order_type == previous_order_type and (
        invoice.order_type != "Aggregators" or invoice.customer == previous_customer
    ):
        _keep_quoted_prices(priced_items, past_item, invoice.items)

    _sync_order_company = invoice.company or getattr(posprofile, "company", None) or frappe.db.get_value("Branch", invoice.branch, "company")
    if get_branch_stock_policy(branch=invoice.branch, company=_sync_order_company).reservation_control_enabled:
        reconcile_order_reservations(
            order_ref=_ensure_invoice_reservation_ref(invoice),
            previous_items=past_item,
            accepted_items=items,
            branch=invoice.branch,
            company=_sync_order_company,
            actor=frappe.session.user,
        )

    invoice.items = []
    for item_dict in priced_items:
        invoice.append("items", item_dict)

    try:
        invoice.save()
    except Exception as e:
        frappe.throw(f"Error while updating order: {e}")   

    # After save, so checks on a printed bill still run for this change.
    _reopen_printed_bill(invoice, past_item, items)

    # kot_execute reads this saved invoice instead of loading it again.
    remember_doc(invoice)
    try:
        kot_execute(invoice.name, customer, table, items, past_item, comments, previous_comments)
    except Exception as e:
        # KOT creation/routing failing is not a side detail to swallow: a
        # customer must never be charged for an item the kitchen never
        # receives. Log for diagnostics, then re-raise so the whole request
        # (including the invoice.save() above) rolls back and the caller
        # sees a real failure instead of a silently accepted order.
        # See sa-post-373-review-fixes Blocker 2.
        error_msg = f"KOT Creation Failed: {str(e)}"
        frappe.log_error(error_msg, "KOT Error")
        frappe.throw(_("Failed to create kitchen order ticket(s) for this order: {0}").format(str(e)))

    occupancy_changed_tables = list((order_type_change or {}).get("release", []))

    # An order moved off Dine In frees the table(s) it was holding.
    for released_table in occupancy_changed_tables:
        frappe.db.set_value(
            "URY Table",
            released_table,
            {"occupied": 0, "latest_invoice_time": None},
            update_modified=False,
        )

    # table status
    if invoice.invoice_printed == 0 and invoice.restaurant_table:
        frappe.db.set_value(
            "URY Table", invoice.restaurant_table, {"occupied": 1, "latest_invoice_time": invoice.creation}
        )
        occupancy_changed_tables.append(invoice.restaurant_table)
        if invoice.custom_merged_tables:
            for merged_table in invoice.custom_merged_tables.split(","):
                merged_table = merged_table.strip()
                frappe.db.set_value(
                    "URY Table", merged_table, {"occupied": 1, "latest_invoice_time": invoice.creation}
                )
                occupancy_changed_tables.append(merged_table)

    publish_table_occupancy_updates(occupancy_changed_tables)

    return _order_reply(invoice, invoice.flags.items_not_sent_to_kitchen)


@frappe.whitelist()
def item_query_restaurant(
    doctype="Item",
    txt="",
    searchfield="name",
    start=0,
    page_len=20,
    filters=None,
    as_dict=False,
):
    """Return items that are selected in active menu of the restaurant"""
    _branch, menu, _restaurant = get_restaurant_and_menu_name(filters["table"])
    items = frappe.db.get_all("URY Menu Item", ["item"], dict(parent=menu, disabled=0))
    del filters["table"]
    filters["name"] = ("in", [d.item for d in items])

    return item_query("Item", txt, searchfield, start, page_len, filters, as_dict)


@frappe.whitelist()
def get_restaurant_and_menu_name(table):
    """Return (branch, menu, None). Third element kept for tuple-shape compatibility."""
    if not table:
        frappe.throw(_("Please select a table"))

    branch, room = frappe.get_value(
        "URY Table",
        table,
        ["branch", "restaurant_room"],
    )
    settings = get_branch_settings(branch)
    # Room-wise on: the room's row is the only source (no default fallback).
    if settings.custom_room_wise_menu:
        menu = get_branch_room_menu(branch, room)
    else:
        menu = settings.custom_active_menu

    if not menu:
        frappe.throw(_("Please set a menu for Branch {0}").format(branch))

    return branch, menu, None

@frappe.whitelist()
def get_menu_name(order_type):
    branch = getBranch()
    return get_branch_menu(branch, order_type=order_type, cashier=True)


@frappe.whitelist()
def pos_opening_check():
    
    user = frappe.session.user
    # Handle the administrator case differently
    if user == "Administrator":
        return {
            "opening_exists": False,  # Assuming no POS opening entry is needed for Administrator
            "cashier": None,
            "pos_profile": None,
        }
    
    details = getBranchRoom()
    room = details[0].get('name')    # 'Beach'
    branch = details[0].get('branch') # 'Beach'
    
    pos_opening_list = frappe.db.sql("""
        SELECT DISTINCT `tabPOS Opening Entry`.name 
        FROM `tabPOS Opening Entry`
        INNER JOIN `tabMultiple Rooms` 
        ON `tabMultiple Rooms`.parent = `tabPOS Opening Entry`.name
        WHERE `tabPOS Opening Entry`.branch = %s
        AND `tabPOS Opening Entry`.status = 'Open'
        AND `tabPOS Opening Entry`.docstatus = 1
        AND `tabMultiple Rooms`.room = %s
    """, (branch, room), as_dict=True)
    
    
    result = {
        "opening_exists": len(pos_opening_list) > 0,
        "cashier": None,
        "pos_profile": None,
    }

    if result["opening_exists"]:
        # If POS opening entry exists, fetch the cashier from the first entry
        opening_entry = frappe.get_doc("POS Opening Entry", pos_opening_list[0].name)
        result["cashier"] = (
            opening_entry.user
        )  # Fetch values from POS Profile linked to POS Opening Entry
        result["pos_profile"] = opening_entry.pos_profile
        
    return result


@frappe.whitelist()
def table_transfer(table, newTable, invoice):
    current_table = frappe.get_doc("URY Table", table)
    pos_invoice = frappe.get_doc("POS Invoice", invoice)
    new_table = frappe.get_doc("URY Table", newTable)

    if not frappe.has_permission("POS Invoice", "write", doc=pos_invoice):
        frappe.throw(_("Not permitted to transfer this order"), frappe.PermissionError)

    # Explicit server-side transfer-permission check (POS Profile
    # role_allowed_for_table_transfer) — the frontend's canTableTransfer() is
    # UX only and must not be relied on for authorization.
    if not pos_invoice.pos_profile:
        frappe.throw(
            _("Cannot verify transfer permission: order has no POS Profile."),
            frappe.PermissionError,
        )

    pos_profile_doc = frappe.get_doc("POS Profile", pos_invoice.pos_profile)
    if not _has_role(frappe.get_roles(), pos_profile_doc.get("role_allowed_for_table_transfer")):
        frappe.throw(
            _("You are not permitted to transfer tables."),
            frappe.PermissionError,
        )

    # A stale screen can still show an order on a table it has already left;
    # moving it "from" there would leave its real table stuck as occupied.
    if pos_invoice.restaurant_table != table:
        frappe.throw(
            _("Order {0} is not on table {1}. Refresh and try again.").format(pos_invoice.name, table)
        )

    merge_members, _table_map = _get_merge_cluster(table)
    if len(merge_members) > 1:
        frappe.throw(_("Table transfer is not allowed for merged tables. Unmerge first."))

    if current_table.branch != new_table.branch:
        frappe.throw(_("Table transfer between different branches is restricted."))

    if new_table.occupied == 1:
        frappe.throw(f"Table {new_table.name} is already occupied")

    from ury.ury.api.table_reservation import check_table_reservation, parse_to_datetime
    active_res = check_table_reservation(new_table.name)
    if active_res and active_res.get("is_lock_window_active") and active_res.get("status") == "Confirmed":
        res_time_raw = active_res.get("reserved_at")
        formatted_res_time = ""
        if res_time_raw:
            try:
                res_dt = parse_to_datetime(res_time_raw)
                formatted_res_time = res_dt.strftime("%I:%M %p").lstrip("0")
            except Exception:
                formatted_res_time = str(res_time_raw)
        frappe.throw(
            frappe._("Table {0} is reserved for {1}. Please choose another table.").format(
                new_table.name, formatted_res_time
            )
        )

    frappe.db.set_value(
        "URY Table",
        new_table.name,
        {"occupied": 1, "latest_invoice_time": pos_invoice.creation},
    )
    # The old table stays occupied when another open order is still on it, e.g.
    # a printed bill moved away after new guests ordered on the same table.
    release_tables_without_open_order(
        [current_table.name],
        exclude_invoices=[pos_invoice.name],
        fields=TABLE_OCCUPANCY_RELEASE_FIELDS,
    )

    pos_invoice.restaurant_table = new_table.name
    pos_invoice.custom_restaurant_room = new_table.restaurant_room
    pos_invoice.save()

    # Do not swallow KOT-transfer failures: a raise here aborts the request
    # (and its transaction) so the table/invoice changes above are rolled
    # back instead of silently leaving order/table/KOT locations
    # inconsistent. An empty matching-KOT set is a valid no-op and does not
    # raise.
    change_table_in_kot(pos_invoice.name, new_table.name, pos_invoice.branch)
    publish_table_occupancy_updates([current_table.name, new_table.name])


# Only these roles can be picked as the new captain of an order.
CAPTAIN_TRANSFER_TARGET_ROLES = ("URY Cashier", "URY Captain", "URY Manager")


@frappe.whitelist()
def get_captain_transfer_candidates(search=None, exclude=None, limit=20):
    """Enabled users on the session user's branch (Branch.user rows) who hold
    URY Cashier, URY Captain or URY Manager: the captain-transfer picker list.

    captain_transfer() re-checks role, branch, table-order restriction and
    (multi-cashier) room on submit; this only narrows what the UI offers.
    """
    branch = getBranch()
    if not branch:
        return []

    limit = max(1, min(cint(limit) or 20, 100))
    search = (search or "").strip()

    URYUser = frappe.qb.DocType("URY User")
    User = frappe.qb.DocType("User")
    HasRole = frappe.qb.DocType("Has Role")

    query = (
        frappe.qb.from_(User)
        .inner_join(URYUser)
        .on((URYUser.user == User.name) & (URYUser.parenttype == "Branch") & (URYUser.parent == branch))
        .inner_join(HasRole)
        .on((HasRole.parent == User.name) & (HasRole.parenttype == "User"))
        .select(User.name, User.full_name)
        .distinct()
        .where(User.enabled == 1)
        .where(HasRole.role.isin(CAPTAIN_TRANSFER_TARGET_ROLES))
        .orderby(User.full_name)
        .limit(limit)
    )
    if exclude:
        query = query.where(User.name != exclude)
    if search:
        pattern = f"%{search}%"
        query = query.where(User.name.like(pattern) | User.full_name.like(pattern))

    return [
        {"name": row.name, "full_name": row.full_name or row.name}
        for row in query.run(as_dict=True)
    ]


@frappe.whitelist()
def captain_transfer(currentCaptain, newCaptain, invoice):
    pos_invoice_doc = frappe.get_doc("POS Invoice", invoice)

    # Invoice-write authorization: server-side, not just the frontend gate.
    if not frappe.has_permission("POS Invoice", "write", doc=pos_invoice_doc):
        frappe.throw(_("Not permitted to transfer this order"), frappe.PermissionError)

    pos_profile = pos_invoice_doc.pos_profile
    if not pos_profile:
        frappe.throw(
            _("Cannot verify transfer permission: order has no POS Profile."),
            frappe.PermissionError,
        )

    pos_profile_doc = frappe.get_doc("POS Profile", pos_profile)

    # Transfer-role authorization (POS Profile transfer_role_permissions).
    # Table transfer uses its own list (role_allowed_for_table_transfer).
    if not _has_role(frappe.get_roles(), pos_profile_doc.transfer_role_permissions):
        frappe.throw(
            _("You are not permitted to transfer captains."),
            frappe.PermissionError,
        )

    multiple_cashier = pos_profile_doc.custom_enable_multiple_cashier
    branch = pos_invoice_doc.branch

    # Branch validation: the target user must actually belong to this
    # invoice's branch (via the same URY User child-table source used
    # elsewhere for branch/room resolution).
    new_captain_branch_rows = frappe.db.sql(
        """
            SELECT room
            FROM `tabURY User`
            WHERE parent=%s AND user=%s
        """,
        (branch, newCaptain),
        as_dict=True,
    )
    if not new_captain_branch_rows:
        frappe.throw(
            _("The selected user is not assigned to this branch."),
            frappe.PermissionError,
        )

    # Target-user eligibility: there's no dedicated "order-taking role"
    # config field, so — per PHASE0_PERMISSION_MATRIX.md's capability
    # derivation table (`canTakeTableOrders` = NOT role_restricted_for_
    # table_order) — reuse the same POS Profile field that already governs
    # whether a role may take table orders at all, rather than hard-coding a
    # role name.
    new_captain_roles = frappe.get_roles(newCaptain)
    if not set(new_captain_roles) & set(CAPTAIN_TRANSFER_TARGET_ROLES):
        frappe.throw(
            _("The selected user must have the URY Cashier, URY Captain or URY Manager role."),
            frappe.PermissionError,
        )
    if _has_role(new_captain_roles, pos_profile_doc.role_restricted_for_table_order):
        frappe.throw(
            _("The selected user is not permitted to take table orders."),
            frappe.PermissionError,
        )

    if multiple_cashier:
        table = pos_invoice_doc.restaurant_table
        current_room = frappe.get_value("URY Table", table, "restaurant_room")
        room_match = any(row["room"] == current_room for row in new_captain_branch_rows)
        if not room_match:
            frappe.throw(_("Captain transfer is not allowed between different rooms"))

    current_captain_doc = frappe.get_doc("User", currentCaptain)
    pos_invoice = pos_invoice_doc
    new_captain_doc = frappe.get_doc("User", newCaptain)

    # Update the waiter field of the POS Invoice
    pos_invoice.waiter = new_captain_doc.name
    pos_invoice.save()


@frappe.whitelist()
def customer_favourite_item(customer_name):
    if not frappe.has_permission("Customer", "read", customer_name):
        frappe.throw(_("Not permitted to access this Customer"), frappe.PermissionError)

    filters = {"customer": customer_name}
    try:
        branch = getBranch()
        if branch:
            filters["branch"] = branch
    except frappe.exceptions.ValidationError:
        pass

    pos = frappe.db.get_list(
        "POS Invoice", filters=filters, fields=["name"]
    )

    item_qty = {}

    for invoice in pos:
        pos_invoice = frappe.get_doc("POS Invoice", invoice)
        for item in pos_invoice.items:
            item_name = item.item_name
            item_qty[item_name] = item_qty.get(item_name, 0) + item.qty

    result = [
        {"item_name": item_name, "qty": qty}
        for item_name, qty in item_qty.items()
        if qty > 1
    ]
    result = sorted(result, key=lambda x: x["qty"], reverse=True)[:3]

    return result


# Roles that may cancel a paid bill.
PAID_CANCEL_ROLES = frozenset(
    {"URY Manager", "Restaurant Manager", "Accounts Manager", "URY Admin", "System Manager", "Administrator"}
)


def _cancel_refusal(pos_invoice):
    """Why the session user may not cancel this bill, or None."""
    if not frappe.has_permission("POS Invoice", "cancel", doc=pos_invoice):
        return _("You do not have permission to cancel this invoice.")

    # The invoice must belong to the session user's branch.
    if frappe.session.user != "Administrator" and pos_invoice.branch != getBranch():
        return _("You are not allowed to cancel an invoice from another branch.")

    if pos_invoice.docstatus == 1:
        return _paid_cancel_refusal(pos_invoice)


def _paid_cancel_refusal(pos_invoice):
    if not PAID_CANCEL_ROLES.intersection(frappe.get_roles()):
        return _("Only a manager can cancel a paid bill.")

    # Consolidation can run in the background, so also look for the closing entry.
    if pos_invoice.consolidated_invoice or frappe.db.exists(
        "POS Invoice Reference",
        {"pos_invoice": pos_invoice.name, "parenttype": "POS Closing Entry", "docstatus": 1},
    ):
        return _("The shift of this bill is closed. Make a return instead.")


def guard_paid_cancel(invoice):
    """Refuse a cancel that does not come through cancel_order().

    Any other route skips the reason, branch and ticket checks and leaves the
    kitchen tickets open.
    """
    # Set by cancel_order() on its own document; Frappe drops flags sent in a request.
    if invoice.flags.get("ury_cancel_order"):
        return
    # A return has no tickets, and ERPNext cancels returns itself. Read the saved
    # value: a request can send its own is_return.
    if frappe.db.get_value("POS Invoice", invoice.name, "is_return"):
        return
    frappe.throw(
        _("Open this bill and use its Cancel button, so the reason is recorded and its kitchen tickets are cancelled."),
        frappe.PermissionError,
        title=_("Bill not cancelled"),
    )


@frappe.whitelist()
def can_cancel_order(invoice_id):
    """Whether cancel_order() would let the session user cancel this bill, for the screens."""
    pos_invoice = frappe.get_doc("POS Invoice", invoice_id)
    if pos_invoice.docstatus == 2 or not frappe.has_permission("URY KOT", "cancel"):
        return False
    # getBranch() raises for a user without a branch; the screens need a plain no.
    if frappe.session.user != "Administrator" and not frappe.db.exists("URY User", {"user": frappe.session.user}):
        return False
    return not _cancel_refusal(pos_invoice)


@frappe.whitelist()
def cancel_order(invoice_id, reason):
    pos_invoice = frappe.get_doc("POS Invoice", invoice_id)

    # Checked before any mutation.
    refusal = _cancel_refusal(pos_invoice)
    if refusal:
        frappe.throw(refusal, frappe.PermissionError)

    # cancel_kot() cancels the submitted KOTs after it has inserted the CNCL-
    # KOT, so a user without cancel rights on URY KOT would fail half way.
    # Check up front, before anything is created.
    if not frappe.has_permission("URY KOT", "cancel"):
        frappe.throw(
            _("You do not have permission to cancel KOTs."),
            frappe.PermissionError,
        )

    if not (reason or "").strip():
        frappe.throw(_("Enter a reason for cancelling the bill."))

    # Refuse before anything below starts changing tables, tickets or stock.
    if pos_invoice.docstatus == 2:
        frappe.throw(_("Invoice {0} is already cancelled.").format(invoice_id))

    # Release the full merge cluster, not only the primary table and CSV partners.
    # commit=False: the release must roll back with the rest of the cancellation
    # if a later step (KOT cancel, submit, cancel) throws; otherwise the table
    # shows free while the order is still open. The request commits on success.
    # Skipped when another open order still holds one of these tables (e.g. new
    # guests ordered after this bill was printed): they stay occupied and merged.
    if pos_invoice.restaurant_table:
        tables = _get_table_group(pos_invoice.restaurant_table, pos_invoice.custom_merged_tables)
        held = any(
            _invoices_holding_table(table, exclude=[pos_invoice.name], unprinted_only=True)
            for table in tables
        )
        if not held:
            release_merge_cluster_tables(tables, commit=False)

    # KOT cancellation is part of the order-cancellation transaction. If it
    # fails, stop immediately so the invoice is not cancelled while the KOT
    # state remains out of sync.
    cancel_kot(invoice_id)

    # Release any still-active stock reservations held for this order.
    # cancel_order() previously cancelled the KOT/invoice but left
    # `URY Stock Reservation` rows in Reserved status, leaking reserved
    # capacity indefinitely after cancellation (sa-post-373-review-fixes
    # Blocker 3). order_ref is the invoice name, matching how sync_order()
    # reserves via `_ensure_invoice_reservation_ref`.
    release_order_reservations(invoice_id, reason=f"Order cancelled: {reason}" if reason else "Order cancelled")

    # Best-effort delayed-cancellation fraud alert: notify if order was open longer than threshold
    try:
        alert_rule = get_alert_rule("Cancel Delay", branch=pos_invoice.branch)
        if alert_rule:
            creation_time = pos_invoice.creation
            current_time = get_datetime()
            time_diff = current_time - creation_time
            minutes_open = int(time_diff.total_seconds() / 60)

            threshold_minutes = alert_rule.get("threshold_minutes", 0)
            if minutes_open > threshold_minutes:
                # Resolve notify_roles to users and send notifications
                notify_roles = alert_rule.get("notify_roles", [])
                if notify_roles:
                    for role_row in notify_roles:
                        role_name = role_row.get("role") if isinstance(role_row, dict) else role_row.role
                        users = get_users_with_role(role_name, branch=pos_invoice.branch)
                        for user in users:
                            message = f"Invoice {invoice_id} has been cancelled after {minutes_open} minutes"
                            subject = f"Invoice {invoice_id} ({pos_invoice.branch}) is cancelled"
                            create_system_notification(message, user.get("name"), subject)
    except Exception as e:
        # Log error but don't block cancellation
        frappe.log_error(
            title="Delayed cancellation alert notification failed",
            message=f"Failed to send fraud alert for invoice {invoice_id}: {str(e)}"
        )

    # A merged pair link each other, which would block cancelling a paid one.
    _detach_merged_bill(pos_invoice)

    # Lets validate_invoice_print() and guard_paid_cancel() through.
    pos_invoice.flags.ury_cancel_order = True

    # Draft invoice: submit first so it can follow standard document lifecycle cancellation.
    # The submit is only a step towards docstatus=2, not a settlement, so the
    # print-before-submit rule (validate_invoice_print) must not apply: a table
    # order is normally cancelled before its bill is printed.
    if pos_invoice.docstatus == 0:
        pos_invoice.flags.ignore_mandatory = True
        _fill_full_payment(pos_invoice)
        pos_invoice.submit()

    # Cancel through standard document workflow so on_cancel hooks run and docstatus=2 is set
    pos_invoice.cancel()
    pos_invoice.db_set("cancel_reason", reason)

def _detach_merged_bill(invoice):
    """Unlink a merged pair so cancelling one bill leaves the other on its own."""
    partner_name = invoice.custom_merged_pos_invoice
    if not partner_name:
        return

    partner = frappe.get_doc("POS Invoice", partner_name)
    if partner.docstatus == 1:
        partner.db_set({"custom_merged_pos_invoice": None, "custom_merged_total": 0})
    elif partner.docstatus == 0:
        partner.custom_merged_pos_invoice = None
        partner.custom_merged_total = 0
        partner.set("custom_merged_pos_invoice_details", [])
        if not partner.additional_discount_percentage:
            # An unpaid merged bill holds the discount of both bills as one amount.
            partner.discount_amount = 0
        partner.flags.ignore_version = True
        partner.save(ignore_permissions=True)

    # A draft is about to be submitted; unlink it too so the other bill is not submitted with it.
    if invoice.docstatus == 0:
        invoice.custom_merged_pos_invoice = None
        invoice.custom_merged_total = 0
        invoice.set("custom_merged_pos_invoice_details", [])


def _fill_full_payment(invoice):
    """Record the invoice total as paid, so the submit before cancellation passes payment checks."""
    total = flt(invoice.rounded_total or invoice.grand_total)
    if invoice.redeem_loyalty_points:
        total -= flt(invoice.loyalty_amount)

    if invoice.payments:
        payment = invoice.payments[0]
    else:
        modes = frappe.get_cached_doc("POS Profile", invoice.pos_profile).payments
        default = next((row for row in modes if row.default), modes[0])
        payment = invoice.append("payments", {"mode_of_payment": default.mode_of_payment})

    payment.amount = total
    invoice.set("payments", [payment])
    invoice.change_amount = 0
    invoice.write_off_amount = 0


# Roles permitted to authorize an additional discount when settling an order.
DISCOUNT_ALLOWED_ROLES = frozenset(
    {"URY Manager", "URY Cashier", "System Manager", "Administrator"}
)
MAX_DISCOUNT_PERCENTAGE = 100


def _validate_additional_discount(additional_discount, pos_profile, discount_type="percentage"):
    """Server-side authorization for the discount applied in make_invoice.

    The client-side gate (POS Profile "Enable Discount" checkbox) is only a
    UI convenience; this check is authoritative. Returns the sanitized
    discount value (a percentage or an amount, per `discount_type`; 0 when no
    discount is applied). Raises before any invoice state is mutated on failure.
    """
    if additional_discount in (None, ""):
        return 0

    try:
        discount = flt(additional_discount)
    except (TypeError, ValueError):
        frappe.throw(
            _("Invalid discount value: {0}").format(additional_discount),
            frappe.ValidationError,
        )

    if discount <= 0:
        return 0

    if discount_type not in ("percentage", "amount"):
        frappe.throw(_("Invalid discount type: {0}").format(discount_type), frappe.ValidationError)

    profile = frappe.get_doc("POS Profile", pos_profile)

    if not profile.custom_enable_discount:
        frappe.throw(
            _("Discounts are not enabled for POS Profile {0}.").format(pos_profile),
            frappe.PermissionError,
        )

    if discount_type == "percentage" and discount > MAX_DISCOUNT_PERCENTAGE:
        frappe.throw(
            _("Discount of {0}% exceeds the maximum allowed discount of {1}%.").format(
                discount, MAX_DISCOUNT_PERCENTAGE
            )
        )

    if not DISCOUNT_ALLOWED_ROLES.intersection(frappe.get_roles()):
        frappe.throw(
            _("You do not have permission to apply a discount on this order."),
            frappe.PermissionError,
        )

    return discount


def _get_closing_user(pos_profile):
    """User whose POS Closing Entry must include invoices settled on this profile.

    ERPNext's POS Closing Entry only accepts invoices owned by its own user.
    Multi-cashier: the main cashier, as Sub POS Closing does not consolidate.
    Single-cashier: the user of the open POS Opening Entry, preferring the
    session user's own entry. Returns None when there is no such user.
    """
    if pos_profile.get("custom_enable_multiple_cashier"):
        for row in pos_profile.get("applicable_for_users") or []:
            if row.custom_main_cashier:
                return row.user
        return None

    open_users = frappe.get_all(
        "POS Opening Entry",
        filters={"pos_profile": pos_profile.name, "status": "Open", "docstatus": 1},
        order_by="period_start_date desc",
        pluck="user",
    )
    if frappe.session.user in open_users:
        return frappe.session.user
    return open_users[0] if open_users else None


def _set_closing_owner(invoice, closing_user):
    """Make `closing_user` own the invoice so POS closing consolidates it.

    `owner` is set-once in Frappe: assigning it and saving raises
    CannotChangeConstantError, so it is written with db_set before the save.
    """
    if closing_user and invoice.owner != closing_user:
        invoice.db_set("owner", closing_user, update_modified=False)


def _check_discount_allowed(pos_prof):
    if not pos_prof.get("allow_discount_change") and not pos_prof.get("custom_enable_discount"):
        frappe.throw(_("Discount is not allowed for this POS Profile"))

    allowed_roles = {"Administrator", "System Manager", "URY Admin", "URY Manager", "URY Cashier"}
    user_roles = set(frappe.get_roles(frappe.session.user))
    if not allowed_roles.intersection(user_roles):
        frappe.throw(_("Not permitted to apply discounts"), frappe.PermissionError)


def _check_discount_limit(pos_prof, discount_percentage):
    """POS Profile Max Discount %; 0 means no limit."""
    max_percentage = flt(pos_prof.get("custom_max_discount_percentage"))
    if max_percentage and flt(discount_percentage, 2) > max_percentage:
        frappe.throw(_("Discount is above the limit of {0}%").format(max_percentage))


def _payable_total(invoice):
    """The amount the guest owes. `rounded_total` is 0 when rounding is disabled."""
    return flt(invoice.rounded_total) or flt(invoice.grand_total)


def _set_merged_percentage_discount(invoice, target, percentage):
    """Put a percentage of both merged bills on the printed bill as one amount.

    The POS shows the percentage of the combined total. ERPNext applies a
    percentage to a single document, so the other bill would stay undiscounted.
    """
    invoice.additional_discount_percentage = 0
    invoice.discount_amount = 0
    invoice.apply_discount_on = "Grand Total"
    invoice.calculate_taxes_and_totals()

    bill_total = flt(invoice.grand_total)
    combined_total = _payable_total(invoice) + _payable_total(target)
    discount = flt(combined_total * percentage / 100, invoice.precision("discount_amount"))
    if discount > bill_total:
        frappe.throw(
            _("Discount {0} is more than the total {1} of bill {2}. Unmerge the bills and discount each one.").format(
                discount, bill_total, invoice.name
            ),
            title=_("Discount Exceeds Bill Total"),
        )
    invoice.discount_amount = discount


def _split_merged_payments(invoice, target, payments):
    """Pay the other bill exactly and leave the rest on the printed bill.

    The printed bill then carries the change or the shortfall, like an unmerged
    bill. Non-cash payments go to the other bill first, because change is given
    from the cash on the printed bill.
    """
    rows = [(d["mode_of_payment"], flt(d["amount"])) for d in payments]
    rows.sort(key=lambda row: frappe.get_cached_value("Mode of Payment", row[0], "type") == "Cash")

    target_due = _payable_total(target)
    target.set("payments", [])
    remaining = {}
    for mode, amount in rows:
        given = flt(min(amount, target_due), target.precision("grand_total"))
        if given > 0:
            target.append("payments", dict(mode_of_payment=mode, amount=given))
            target_due -= given
        remaining[mode] = flt(remaining.get(mode, 0) + amount - given, invoice.precision("grand_total"))

    for mode in dict.fromkeys(d["mode_of_payment"] for d in payments):
        if remaining[mode] > 0:
            invoice.append("payments", dict(mode_of_payment=mode, amount=remaining[mode]))

    if not invoice.payments and payments:
        # ERPNext needs a payment row even when nothing is left for this bill.
        invoice.append("payments", dict(mode_of_payment=payments[0]["mode_of_payment"], amount=0))


def _check_payment_profile(pos_profile, invoice):
    """The profile decides the payment rules and which shift gets the money,
    so it must belong to the bill's branch.
    """
    # The loaded bill can carry the session user's branch, so read the saved one.
    bill_branch = (
        frappe.db.get_value("POS Invoice", invoice.name, "branch") if invoice.name else invoice.branch
    )
    if bill_branch and frappe.db.get_value("POS Profile", pos_profile, "branch") != bill_branch:
        frappe.throw(
            _("POS Profile {0} does not belong to branch {1}.").format(pos_profile, bill_branch),
            frappe.PermissionError,
        )


def _refuse_settled(invoice, docstatus):
    """Refuse to settle a bill that is already submitted or cancelled."""
    if docstatus == 1:
        frappe.throw(_("Invoice {0} is already submitted and cannot be settled again.").format(invoice))
    if docstatus == 2:
        frappe.throw(_("Invoice {0} is already cancelled and cannot be settled again.").format(invoice))


def _prepare_invoice_for_payment(pos_profile, additionalDiscount=None, table=None, invoice=None, discountType=None):
    """Load the bill and calculate it with the discount, without saving it.

    Used to show the total and to save the payment, so both are always the same.
    Returns the bill and the bill it is merged with, if any.
    """
    discount_type = (discountType or "percentage").strip().lower()
    additionalDiscount = _validate_additional_discount(additionalDiscount, pos_profile, discount_type)

    order_type, docstatus = frappe.get_value("POS Invoice", invoice, ["order_type", "docstatus"]) or (None, 0)

    # get_order_invoice only finds drafts; settled bills would fail with a TypeError.
    if invoice:
        _refuse_settled(invoice, docstatus)

    invoice = get_order_invoice(table, invoice, order_type, "Payments")
    _check_payment_profile(pos_profile, invoice)

    invoice.pos_profile = pos_profile
    
    pos_prof = frappe.get_cached_doc("POS Profile", pos_profile)
    invoice.company = pos_prof.company
    invoice.currency = pos_prof.currency

    target = None
    if invoice.custom_merged_pos_invoice:
        target = frappe.get_doc("POS Invoice", invoice.custom_merged_pos_invoice)
        target.calculate_taxes_and_totals()

    # A discount already on the bill is not checked again: it may come from a Pricing Rule
    saved_discount = invoice.get(
        "discount_amount" if discount_type == "amount" else "additional_discount_percentage"
    )
    is_new_discount = additionalDiscount and flt(additionalDiscount) != flt(saved_discount)

    if additionalDiscount and discount_type == "amount":
        _check_discount_allowed(pos_prof)
        # Fixed-amount invoice discount: a standard ERPNext discount_amount,
        # applied on the POS Profile's "Apply Discount On".
        invoice.additional_discount_percentage = 0
        invoice.discount_amount = 0
        if not (target and not is_new_discount):
            # A reopened merged bill keeps the base its discount was calculated on.
            invoice.apply_discount_on = pos_prof.get("apply_discount_on") or "Grand Total"
        invoice.calculate_taxes_and_totals()
        discount_base = flt(
            invoice.net_total if invoice.apply_discount_on == "Net Total" else invoice.grand_total
        )
        if flt(additionalDiscount) > discount_base:
            frappe.throw(
                _("Discount amount {0} cannot be more than the bill total {1}.").format(
                    additionalDiscount, discount_base
                )
            )
        invoice.discount_amount = flt(additionalDiscount)
        discount_percentage = flt(additionalDiscount) * 100 / discount_base
    elif additionalDiscount:
        discount_val = frappe.utils.flt(additionalDiscount)
        if discount_val < 0 or discount_val > 100:
            frappe.throw(_("Discount percentage must be between 0 and 100"))
        _check_discount_allowed(pos_prof)
        if target:
            _set_merged_percentage_discount(invoice, target, discount_val)
        else:
            invoice.additional_discount_percentage = discount_val
            if discountType:
                # New POS clients: a percentage replaces any earlier amount discount.
                invoice.discount_amount = 0
        discount_percentage = discount_val
    else:
        invoice.additional_discount_percentage = 0
        if discountType:
            # New POS clients send discountType; no discount clears an earlier amount.
            invoice.discount_amount = 0

    if is_new_discount:
        _check_discount_limit(pos_prof, discount_percentage)

    invoice.calculate_taxes_and_totals()
    return invoice, target


@frappe.whitelist(methods=["GET"])
def get_payment_totals(pos_profile, invoice, additionalDiscount=None, table=None, discountType=None):
    """Totals `make_invoice` will save for this bill and discount, for the payment screen."""
    bill, other_bill = _prepare_invoice_for_payment(pos_profile, additionalDiscount, table, invoice, discountType)
    bills = [bill, other_bill] if other_bill else [bill]

    discount = flt(bill.discount_amount)
    grand_total = sum(flt(row.grand_total) for row in bills)
    precision = bill.precision("grand_total")
    return {
        "subtotal": flt(grand_total + discount, precision),
        "discount": discount,
        "payable": flt(sum(_payable_total(row) for row in bills), precision),
    }


# Method for URY POS
@frappe.whitelist()
def make_invoice(customer, payments, cashier, pos_profile, owner, additionalDiscount=None, table=None, invoice=None, submit_invoice=1, discountType=None):
    submit_invoice = frappe.utils.cint(submit_invoice) if submit_invoice is not None else 1
    invoice, target = _prepare_invoice_for_payment(pos_profile, additionalDiscount, table, invoice, discountType)
    # The bill's own customer: a part payment leaves the debt on this account.
    invoice.customer = invoice.customer or customer
    closing_user = _get_closing_user(frappe.get_cached_doc("POS Profile", pos_profile))

    invoice.set("payments", [])

    if target:
        _split_merged_payments(invoice, target, payments)
        # The other bill shows this bill's total, which a discount may have changed.
        target.custom_merged_total = _payable_total(invoice)
        target.flags.ignore_payment_sync = True
        
        _set_closing_owner(target, closing_user)
        frappe.flags.in_bill_merge_sync = True
        try:
            target.save(ignore_permissions=True)
        finally:
            frappe.flags.in_bill_merge_sync = False
            
        invoice.flags.ignore_payment_sync = True
    else:
        for d in payments:
            invoice.append(
                "payments", dict(mode_of_payment=d["mode_of_payment"], amount=d["amount"])
            )

    # ERPNext 17 has no set_paid_amount; saving the POS Invoice sums the payments
    if hasattr(invoice, "set_paid_amount"):
        invoice.set_paid_amount()
    _set_closing_owner(invoice, closing_user)
    invoice.save()

    if not submit_invoice:
        return {"name": invoice.name, "status": "Draft"}

    _submit_and_release_tables(invoice)
    return {"name": invoice.name, "status": "Submitted"}


def _submit_and_release_tables(invoice):
    try:
        invoice.submit()
    except Exception as e:
        frappe.throw(f"Error while settling order: {e}")

    # Free the table when no other open drafts remain on this table group
    release_invoice = invoice

    # If this invoice is a secondary merged bill,
    # resolve the primary invoice that owns the tables.
    if (
        not release_invoice.restaurant_table
        and release_invoice.custom_merged_pos_invoice
    ):
        release_invoice = frappe.get_doc(
            "POS Invoice",
            release_invoice.custom_merged_pos_invoice,
        )

    if release_invoice.restaurant_table:
        _free_tables_if_no_open_invoices(
            release_invoice.restaurant_table,
            release_invoice.custom_merged_tables,
        )


@frappe.whitelist()
def submit_order_invoice(invoice):
    doc = frappe.get_doc("POS Invoice", invoice)
    if doc.docstatus == 1:
        return {"name": doc.name, "status": "Submitted"}
    _refuse_settled(doc.name, doc.docstatus)

    if doc.custom_merged_pos_invoice:
        # make_invoice already split payments across both merged bills when the draft was saved; skip re-sync on submit.
        doc.flags.ignore_payment_sync = True

    _submit_and_release_tables(doc)
    return {"name": doc.name, "status": "Submitted"}
        
        

# Cancel KOT Doc Creation
def cancel_kot(invoice_id):

    # An invoice that never reached the kitchen (return, desk-entered invoice,
    # profile without a KOT series) has nothing to cancel there.
    if not frappe.db.exists(
        "URY KOT",
        {"invoice": invoice_id, "type": ("in", ORDER_KOT_TYPES)},
    ):
        return

    pos_invoice = frappe.get_doc("POS Invoice", invoice_id)
    pos_profile_id = pos_invoice.pos_profile
    pos_profile = frappe.get_doc("POS Profile", pos_profile_id)
    kot_naming_series = pos_profile.custom_kot_naming_series
    cancel_kot_naming_series = "CNCL-" + kot_naming_series

    items = []
    # Create a list of items for the canceled KOT
    for item in pos_invoice.items:
        order_item = {
            "item_code": item.get("item", item.get("item_code")),
            "qty": item.qty,
            "item_name": item.item_name,
        }
        items.append(order_item)

    if pos_invoice.restaurant_table:
        restaurant_table = pos_invoice.restaurant_table
    else:
        restaurant_table = None

    # Process items for a canceled KOT
    process_items_for_cancel_kot(
        invoice_id,
        pos_invoice.customer,
        restaurant_table,
        items,
        "",
        pos_profile_id,
        cancel_kot_naming_series,
        "Cancelled",
        items,
    )

    # Set the KOTs associated with the invoice as canceled
    kot_list = frappe.db.get_list(
        "URY KOT",
        filters={
            "invoice": invoice_id,
            "type": ("in", ORDER_KOT_TYPES),
            "docstatus": 1,
        },
        fields=("*"),
    )

    for item in kot_list:
        kot_doc = frappe.get_doc("URY KOT", item.name)
        kot_doc.docstatus = 2
        # cancel_order() has authorised the bill; a manager has no cancel right on tickets.
        kot_doc.flags.ignore_permissions = True
        kot_doc.save()


def change_table_in_kot(invoice, new_table, branch):
    # Get a list of KOTs associated with the POS Invoice
    kot_list = frappe.get_all(
        "URY KOT",
        filters={
            "invoice": invoice,
            "docstatus": 1,
            "order_status": "Ready For Prepare",
            "verified": 0,
        },
    )

    # Update each KOT's restaurant_table and send a real-time update
    for kot in kot_list:
        frappe.db.set_value("URY KOT", kot.name, "restaurant_table", new_table)
        production = frappe.db.get_value("URY KOT", kot.name, "production")
        kot_channel = "{}_{}_{}".format("kot_update", branch, production)
        publish_to_branch(branch, kot_channel, after_commit=True)
