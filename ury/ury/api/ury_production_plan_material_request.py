# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Purchase Material Requests for a URY Sales Plan's department Production Plans.

Requirements come from ``ury_production_target_compiler`` (already-compiled
department targets) and ``ury_production_readiness`` (already-computed stock
shortages). This module invents no requirement calculation of its own.

## Entry point

    generate_purchase_material_request_for_sales_plan(sales_plan)

Creates **one Purchase Material Request per live department Production Plan**
that still owes Store replenishment -- the same per-plan document shape as
Transfer MRs. The Transfer Material Request path (Store -> Department
Warehouse) lives in ``ury_production_transfer`` and is not touched here.

## Purchase requirement formula

    Total department demand
    - Current department stock
    - Store stock
    - Outstanding incoming supply
    = Purchase requirement

The first three terms are ``ury_production_readiness.compute_readiness``'s
``department_shortage`` and ``store_shortage``. Outstanding incoming supply
is netted here: the sum of ``qty`` on non-cancelled linked Purchase Material
Request rows for that item (see ``_existing_purchase_qty_by_item``).

## Shared Store shortfall, separate documents

Per item, once Store-wide demand exceeds Store stock and outstanding supply,
the delta is split across every contributing department proportional to each
department's ``department_shortage`` (see ``_allocate_purchase_requirement``).
Each department's share becomes rows on **that department's own** Purchase
Material Request. The sum of every plan's rows for an item is exactly the
shared Store shortfall -- never each department's full, unshared need --
which stops two department plans from purchasing the same shortage twice.

## Target warehouse modes (Part B)

``purchase_request_warehouse_mode()`` and ``use_store_stock_before_purchase()``
(URY Production Settings) select one of three behaviours:

- **Store** (default): the shared Store shortfall
  (``store_shortage - outstanding``) is split across departments and received
  into the Store Warehouse. ``mr_items.warehouse`` and the Material Request
  Item ``warehouse`` are the Store Warehouse. Unchanged from before Part B.
- **Department, Store first**: the same proportional split of the Store
  shortfall as Store mode, but received into each department's own warehouse.
  ``mr_items.warehouse`` and the MR Item ``warehouse`` are the department
  warehouse.
- **Department, bypass Store**: Store stock is ignored. Per department plan
  row, the requirement is ``department_shortage`` minus the outstanding
  Purchase qty for that same plan and item (``_existing_purchase_qty_by_plan_item``).
  Received into the department warehouse.

An allocation whose department has no warehouse is dropped with a
``department_warehouse_missing`` blocker in both Department modes.

## Native per-row traceability (D8)

Every Purchase MR row sets ``Material Request Item.production_plan`` and
``material_request_plan_item``. A ``Material Request Plan Item`` row is
appended onto that Production Plan's ``mr_items`` *before* the Material
Request is created, so ERPNext's ``Material Request.on_submit`` ->
``update_requested_qty_in_production_plan`` credits ``requested_qty`` and
status for free.

Appending to ``mr_items`` on an already-submitted Production Plan (D14) uses
``doc.flags.ignore_validate_update_after_submit = True`` before ``save()``.

``mr_items.warehouse`` is the Store Warehouse in Store mode and the department
warehouse in both Department modes (the receive location of the Purchase).
The Purchase destination is therefore always carried by ``warehouse``.

## Idempotency (D15)

Each Purchase MR is inserted **and submitted** on creation -- never a draft.
A recalculation that finds the requirement has grown creates a
**supplementary** Material Request for the delta on the affected plan(s),
and never amends or cancels an earlier one. Outstanding supply already
counts every previously-submitted linked Purchase MR row, so an unchanged
picture yields nothing new.

## D19 -- EXTERNAL_RECEIPT demand

``ury_production_readiness`` already folds ``external_receipt_targets`` into
its demand rows; this module never special-cases ``sourcing_mode``.
"""

import frappe
from frappe import _
from frappe.query_builder.functions import Sum
from frappe.utils import flt, nowdate

from ury.ury.api.ury_production_readiness import _bin_actual_qty, compute_readiness
from ury.ury.api.ury_production_settings import (
	PURCHASE_WAREHOUSE_DEPARTMENT,
	get_store_warehouse,
	purchase_request_warehouse_mode,
	use_store_stock_before_purchase,
)
from ury.ury.api.ury_production_plan_quantities import apply_production_plan_quantities
from ury.ury.api.ury_production_target_compiler import compile_production_targets
from ury.ury.api.ury_sales_plan_production_plan import (
	PP_DEPARTMENT_FIELD,
	get_live_production_plans,
)

SALES_PLAN_DOCTYPE = "URY Sales Plan"
PRODUCTION_PLAN_DOCTYPE = "Production Plan"
MATERIAL_REQUEST_DOCTYPE = "Material Request"
MATERIAL_REQUEST_TYPE_PURCHASE = "Purchase"


@frappe.whitelist(methods=["POST"])
def generate_purchase_material_request_for_sales_plan(sales_plan):
	"""Compute and, if anything is owed, create+submit one supplementary
	Purchase Material Request **per** department Production Plan for the
	not-yet-requested portion of ``sales_plan``'s Store shortfall.

	Returns:

		{
		    "sales_plan": "SP-2026-00001",
		    "material_requests": [
		        {
		            "department": "Main Kitchen",
		            "production_plan": "MFG-PP-2026-00001",
		            "material_request": "MAT-MR-2026-00001",
		        },
		        ...
		    ],
		    "rows": [
		        {"item_code": ..., "department": ..., "production_plan": ..., "qty": ...},
		        ...
		    ],
		    "blockers": [...],
		}

	Safe to call repeatedly (see module docstring, "Idempotency").
	"""
	frappe.has_permission(SALES_PLAN_DOCTYPE, "read", sales_plan, throw=True)
	frappe.has_permission(MATERIAL_REQUEST_DOCTYPE, "create", throw=True)

	sales_plan_doc = frappe.get_doc(SALES_PLAN_DOCTYPE, sales_plan)
	snapshot = sales_plan_doc.get("approval_snapshot")
	if not snapshot:
		frappe.throw(
			_("{0} has no frozen approval snapshot; it must be Approved before Material Requests can be generated.").format(
				sales_plan
			),
			frappe.ValidationError,
		)

	branch = sales_plan_doc.get("branch")
	company = sales_plan_doc.get("company")
	departments, blockers = compile_production_targets(snapshot, branch, company)
	blockers = list(blockers)

	plan_by_department = _live_plan_by_department(sales_plan)
	departments = _apply_department_plan_quantities(departments, plan_by_department)

	mode = purchase_request_warehouse_mode()
	department_mode = mode == PURCHASE_WAREHOUSE_DEPARTMENT
	bypass = department_mode and not use_store_stock_before_purchase()

	store_warehouse = get_store_warehouse(company)
	readiness = compute_readiness(departments, store_warehouse=store_warehouse)
	readiness_blockers = readiness["blockers"]
	if bypass:
		# Store is ignored in bypass mode, so a missing Store Warehouse is not a
		# reason to block Purchase.
		readiness_blockers = [b for b in readiness_blockers if b["type"] != "store_warehouse_not_configured"]
	blockers.extend(readiness_blockers)

	department_plan_names = [row["name"] for row in plan_by_department.values()]
	if bypass:
		outstanding_by_plan_item = _existing_purchase_qty_by_plan_item(
			department_plan_names, _stock_by_plan_item(readiness["rows"], plan_by_department)
		)
		candidates = _bypass_allocations(readiness["rows"], plan_by_department, outstanding_by_plan_item)
	else:
		outstanding_by_item = _existing_purchase_qty_by_item(
			department_plan_names, _stock_by_item(readiness["rows"], store_warehouse)
		)
		candidates = []
		for item_code, rows_for_item in _group_rows_by_item(readiness["rows"]).items():
			outstanding = outstanding_by_item.get(item_code, 0.0)
			candidates.extend(_allocate_purchase_requirement(rows_for_item, outstanding))

	allocations = []
	for allocation in candidates:
		plan_row = plan_by_department.get(allocation["department"])
		if not plan_row:
			blockers.append(_missing_department_plan_blocker(allocation))
			continue
		if department_mode and not allocation["department_warehouse"]:
			blockers.append(_department_warehouse_missing_blocker(allocation))
			continue
		allocation["production_plan"] = plan_row["name"]
		allocation["warehouse"] = allocation["department_warehouse"] if department_mode else store_warehouse
		allocations.append(allocation)
	# Same raw material on one department plan must be one Purchase row
	# (lemon 0.1 + 0.1 → 0.2).
	allocations = _consolidate_allocations_by_item_and_plan(allocations)

	if not allocations:
		return {"sales_plan": sales_plan, "material_requests": [], "rows": [], "blockers": blockers}

	if not department_mode and not store_warehouse:
		blockers.append(
			{
				"type": "store_warehouse_not_configured",
				"message": _(
					"URY Production Settings: Store Warehouse is not configured. "
					"The Purchase requirement is known but the Material Request cannot be created."
				),
			}
		)
		return {"sales_plan": sales_plan, "material_requests": [], "rows": [], "blockers": blockers}

	_append_mr_items_and_assign_names(allocations)

	material_requests = []
	for plan_name, plan_allocations in _group_allocations_by_plan(allocations).items():
		mr_name = _create_and_submit_purchase_material_request(company=company, allocations=plan_allocations)
		material_requests.append(
			{
				"department": plan_allocations[0]["department"],
				"production_plan": plan_name,
				"material_request": mr_name,
			}
		)

	rows = [
		{
			"item_code": allocation["item_code"],
			"department": allocation["department"],
			"production_plan": allocation["production_plan"],
			"qty": allocation["qty"],
		}
		for allocation in allocations
	]
	return {
		"sales_plan": sales_plan,
		"material_requests": material_requests,
		"rows": rows,
		"blockers": blockers,
	}


# --- department plan resolution ----------------------------------------------


def _live_plan_by_department(sales_plan):
	"""The newest non-cancelled Production Plan per department for
	``sales_plan``, keyed by department. ``get_live_production_plans`` is
	already newest-first, so the first row seen per department is kept.
	"""
	plan_by_department = {}
	for row in get_live_production_plans(sales_plan):
		department = row.get(PP_DEPARTMENT_FIELD)
		if department not in plan_by_department:
			plan_by_department[department] = row
	return plan_by_department


def _apply_department_plan_quantities(departments, plan_by_department):
	"""Scale each department's targets to its Production Plan's own quantities
	and leave out departments whose plan is still Draft.

	A Draft plan's quantities may still be edited (Chef UI), so purchasing
	for it waits until it is submitted; the ``Production Plan`` ``on_submit``
	hook regenerates requests then, and the netting below creates only the
	delta.
	"""
	scaled = {}
	for department, bucket in departments.items():
		plan_row = plan_by_department.get(department)
		if plan_row and plan_row.get("docstatus") == 0:
			continue
		if plan_row:
			bucket = apply_production_plan_quantities(bucket, plan_row["name"])
		scaled[department] = bucket
	return scaled


# --- requirement grouping and allocation --------------------------------------


def _group_rows_by_item(rows):
	by_item = {}
	for row in rows:
		by_item.setdefault(row["item_code"], []).append(row)
	return by_item


def _group_allocations_by_plan(allocations):
	by_plan = {}
	for allocation in allocations:
		by_plan.setdefault(allocation["production_plan"], []).append(allocation)
	return by_plan


def _consolidate_allocations_by_item_and_plan(allocations):
	"""Merge allocations that share ``(item_code, production_plan)`` by summing qty.

	Defensive: readiness already aggregates within a department, but a
	Purchase Material Request must never show two rows for the same raw
	material on the same department plan (e.g. lemon 0.1 + 0.1 → one 0.2).
	"""
	merged = {}
	order = []
	for allocation in allocations:
		key = (allocation["item_code"], allocation["production_plan"])
		existing = merged.get(key)
		if existing:
			existing["qty"] = flt(existing["qty"]) + flt(allocation["qty"])
			continue
		merged[key] = dict(allocation)
		order.append(key)
	return [merged[key] for key in order]


def _bypass_allocations(readiness_rows, plan_by_department, outstanding_by_plan_item):
	"""Department-warehouse bypass mode (Store ignored).

	Per readiness row, the requirement is the department's own shortage minus
	the outstanding Purchase qty already on that department's Production Plan
	for that item. ``store_shortage`` is not read. A department without a live
	plan nets nothing here and is then reported by the caller's plan check.
	"""
	allocations = []
	for row in readiness_rows:
		if flt(row["department_shortage"]) <= 0:
			continue
		plan_row = plan_by_department.get(row["department"]) or {}
		outstanding = outstanding_by_plan_item.get((plan_row.get("name"), row["item_code"]), 0.0)
		qty = max(0.0, flt(row["department_shortage"]) - outstanding)
		if qty <= 0:
			continue
		allocations.append(
			{
				"item_code": row["item_code"],
				"department": row["department"],
				"department_warehouse": row["department_warehouse"],
				"stock_uom": row["stock_uom"],
				"qty": qty,
			}
		)
	return allocations


def _allocate_purchase_requirement(rows_for_item, outstanding_qty):
	"""Split one item's not-yet-requested Purchase requirement across the
	departments that contributed to it.

	``rows_for_item`` are ``ury_production_readiness`` rows for one
	``item_code`` (one per contributing department); every row carries the
	same ``store_shortage``. The requirement is

	    max(0, store_shortage - outstanding_qty)

	Otherwise the requirement is split proportional to each department's own
	``department_shortage``, with the last contributing department absorbing
	any float remainder so the allocations always sum to exactly the
	requirement. Each department's share lands on that plan's own Purchase MR.
	"""
	if not rows_for_item:
		return []

	store_shortage = rows_for_item[0]["store_shortage"]
	requirement = max(0.0, flt(store_shortage) - flt(outstanding_qty))
	if requirement <= 0:
		return []

	contributing = [row for row in rows_for_item if row["department_shortage"] > 0]
	total_department_shortage = sum(row["department_shortage"] for row in contributing)
	if total_department_shortage <= 0:
		return []

	allocations = []
	remaining = requirement
	for index, row in enumerate(contributing):
		is_last = index == len(contributing) - 1
		if is_last:
			qty = remaining
		else:
			share = row["department_shortage"] / total_department_shortage
			qty = flt(requirement * share)
			remaining -= qty
		if qty <= 0:
			continue
		allocations.append(
			{
				"item_code": row["item_code"],
				"department": row["department"],
				"department_warehouse": row["department_warehouse"],
				"stock_uom": row["stock_uom"],
				"qty": qty,
			}
		)
	return allocations


# --- outstanding incoming supply (D15 netting) --------------------------------


def _request_qty_rows(mr_type, plan_names, group_by_plan, warehouse=None):
	"""Requested and fulfilled stock qty of submitted Material Request rows of
	``mr_type`` linked (via ``production_plan``) to ``plan_names``.

	``fulfilled`` is what has arrived: ``received_qty`` for Purchase,
	``ordered_qty`` (moved by Stock Entry) for Material Transfer. A Stopped
	request brings nothing more, so only its fulfilled part is counted.
	"""
	MaterialRequest = frappe.qb.DocType(MATERIAL_REQUEST_DOCTYPE)
	MaterialRequestItem = frappe.qb.DocType("Material Request Item")
	fulfilled = (
		MaterialRequestItem.received_qty
		if mr_type == MATERIAL_REQUEST_TYPE_PURCHASE
		else MaterialRequestItem.ordered_qty
	)
	group_fields = (
		[MaterialRequestItem.production_plan, MaterialRequestItem.item_code]
		if group_by_plan
		else [MaterialRequestItem.item_code]
	)
	query = (
		frappe.qb.from_(MaterialRequestItem)
		.inner_join(MaterialRequest)
		.on(
			(MaterialRequest.name == MaterialRequestItem.parent)
			& (MaterialRequestItem.parenttype == MATERIAL_REQUEST_DOCTYPE)
		)
		.select(
			*group_fields,
			MaterialRequest.status,
			Sum(MaterialRequestItem.stock_qty).as_("requested"),
			Sum(fulfilled).as_("fulfilled"),
		)
		.where(MaterialRequestItem.production_plan.isin(plan_names))
		.where(MaterialRequest.material_request_type == mr_type)
		.where(MaterialRequest.docstatus == 1)
		.groupby(*group_fields, MaterialRequest.status)
	)
	if warehouse:
		query = query.where(MaterialRequestItem.warehouse == warehouse)
	return query.run(as_dict=True)


def _consumed_qty_rows(plan_names):
	"""Raw material already consumed by Work Orders of ``plan_names``, per
	``(production_plan, item_code)``."""
	WorkOrder = frappe.qb.DocType("Work Order")
	WorkOrderItem = frappe.qb.DocType("Work Order Item")
	return (
		frappe.qb.from_(WorkOrderItem)
		.inner_join(WorkOrder)
		.on(WorkOrder.name == WorkOrderItem.parent)
		.select(WorkOrder.production_plan, WorkOrderItem.item_code, Sum(WorkOrderItem.consumed_qty).as_("qty"))
		.where(WorkOrder.production_plan.isin(plan_names))
		.where(WorkOrder.docstatus == 1)
		.groupby(WorkOrder.production_plan, WorkOrderItem.item_code)
	).run(as_dict=True)


def request_totals(mr_type, plan_names, group_by_plan=False, warehouse=None):
	"""``{key: (requested, pending, fulfilled)}`` for ``_request_qty_rows``; the
	key is ``item_code``, or ``(production_plan, item_code)``."""
	if not plan_names:
		return {}
	totals = {}
	for row in _request_qty_rows(mr_type, plan_names, group_by_plan, warehouse):
		key = (row["production_plan"], row["item_code"]) if group_by_plan else row["item_code"]
		requested, pending, fulfilled = totals.get(key, (0.0, 0.0, 0.0))
		arrived = flt(row["fulfilled"])
		if row.get("status") != "Stopped":
			pending += max(0.0, flt(row["requested"]) - arrived)
		totals[key] = (requested + flt(row["requested"]), pending, fulfilled + arrived)
	return totals


def consumed_totals(plan_names, group_by_plan=False):
	"""``{key: qty}`` of ``_consumed_qty_rows``, keyed like ``request_totals``."""
	if not plan_names:
		return {}
	totals = {}
	for row in _consumed_qty_rows(plan_names):
		key = (row["production_plan"], row["item_code"]) if group_by_plan else row["item_code"]
		totals[key] = totals.get(key, 0.0) + flt(row["qty"])
	return totals


def counted_supply(pending, fulfilled, consumed, stock):
	"""Qty of the requirement that requests already answer for.

	The requirement is the plan's whole demand and the shortage already nets
	``stock``. So count what is still to arrive, plus the larger of what the
	plan has consumed and what arrived but is no longer in stock. Counting the
	full requested qty would net arrived goods twice (under-request); counting
	only what is still to arrive would request consumed material again.
	"""
	return flt(pending) + max(flt(consumed), flt(fulfilled) - flt(stock), 0.0)


def _existing_purchase_qty_by_item(department_plan_names, stock_by_item=None):
	"""Purchase supply already answered for, per ``item_code``, across the
	Purchase Material Request rows of ``department_plan_names`` (see
	``counted_supply``). ``stock_by_item`` is the item's stock in the
	warehouses the requirement nets.

	Restricted to ``material_request_type = 'Purchase'`` -- Transfer MR rows
	on the same plans must not net off Purchase quantity.
	"""
	stock_by_item = stock_by_item or {}
	totals = request_totals(MATERIAL_REQUEST_TYPE_PURCHASE, department_plan_names)
	if not totals:
		return {}
	consumed = consumed_totals(department_plan_names)
	return {
		item_code: counted_supply(pending, fulfilled, consumed.get(item_code), stock_by_item.get(item_code))
		for item_code, (_requested, pending, fulfilled) in totals.items()
	}


def _existing_purchase_qty_by_plan_item(plan_names, stock_by_key=None):
	"""Same as ``_existing_purchase_qty_by_item`` but keyed by
	``(production_plan, item_code)``. Used by bypass mode, which nets each
	department plan against its own Purchase rows only.
	"""
	stock_by_key = stock_by_key or {}
	totals = request_totals(MATERIAL_REQUEST_TYPE_PURCHASE, plan_names, group_by_plan=True)
	if not totals:
		return {}
	consumed = consumed_totals(plan_names, group_by_plan=True)
	return {
		key: counted_supply(pending, fulfilled, consumed.get(key), stock_by_key.get(key))
		for key, (_requested, pending, fulfilled) in totals.items()
	}


def _stock_by_item(readiness_rows, store_warehouse):
	"""Stock of each required item across the Store and the departments needing it."""
	warehouses = {}
	for row in readiness_rows:
		warehouses.setdefault(row["item_code"], {store_warehouse}).add(row.get("department_warehouse"))
	return {
		item_code: sum(_bin_actual_qty(item_code, warehouse) for warehouse in names if warehouse)
		for item_code, names in warehouses.items()
	}


def _stock_by_plan_item(readiness_rows, plan_by_department):
	"""Department stock of each required item, keyed like bypass netting."""
	return {
		((plan_by_department.get(row["department"]) or {}).get("name"), row["item_code"]):
			flt(row.get("department_available"))
		for row in readiness_rows
	}


# --- writes: mr_items + one Purchase MR per plan ------------------------------


def _append_mr_items_and_assign_names(allocations):
	"""Append one ``Material Request Plan Item`` row per allocation onto its
	department Production Plan's ``mr_items``, and write the assigned child
	row name back onto the allocation as ``material_request_plan_item``.

	``mr_items.warehouse`` is ``allocation["warehouse"]``: the Store Warehouse
	in Store mode, the department warehouse in Department modes.
	One save per Production Plan touched.
	"""
	for plan_name, plan_allocations in _group_allocations_by_plan(allocations).items():
		plan_doc = frappe.get_doc(PRODUCTION_PLAN_DOCTYPE, plan_name)
		child_rows = [
			plan_doc.append(
				"mr_items",
				{
					"item_code": allocation["item_code"],
					"warehouse": allocation["warehouse"],
					"material_request_type": MATERIAL_REQUEST_TYPE_PURCHASE,
					"quantity": allocation["qty"],
					"uom": allocation["stock_uom"],
					"schedule_date": nowdate(),
				},
			)
			for allocation in plan_allocations
		]
		# D14: a department plan may already be submitted.
		plan_doc.flags.ignore_validate_update_after_submit = True
		plan_doc.save(ignore_permissions=True)
		for allocation, child_row in zip(plan_allocations, child_rows):
			allocation["material_request_plan_item"] = child_row.name


def _create_and_submit_purchase_material_request(company, allocations):
	"""Create+submit one Purchase MR for a single Production Plan's allocations.
	Each row's ``warehouse`` is ``allocation["warehouse"]``."""
	items = [
		{
			"item_code": allocation["item_code"],
			"qty": allocation["qty"],
			"uom": allocation["stock_uom"],
			"warehouse": allocation["warehouse"],
			"schedule_date": nowdate(),
			"production_plan": allocation["production_plan"],
			"material_request_plan_item": allocation["material_request_plan_item"],
		}
		for allocation in allocations
	]
	doc = frappe.get_doc(
		{
			"doctype": MATERIAL_REQUEST_DOCTYPE,
			"material_request_type": MATERIAL_REQUEST_TYPE_PURCHASE,
			"company": company,
			"transaction_date": nowdate(),
			"items": items,
		}
	)
	doc.insert(ignore_permissions=True)
	# D15: submitted, never left as a draft.
	doc.submit()
	return doc.name


# --- blockers -----------------------------------------------------------------


def _missing_department_plan_blocker(allocation):
	return {
		"type": "department_plan_missing_for_purchase_request",
		"item_code": allocation["item_code"],
		"department": allocation["department"],
		"message": _(
			"{0} has Purchase requirement for {1} but no live Production Plan for that "
			"department; create the department Production Plans before Purchase Material "
			"Requests can be generated."
		).format(allocation["department"], allocation["item_code"]),
	}


def _department_warehouse_missing_blocker(allocation):
	return {
		"type": "department_warehouse_missing",
		"item_code": allocation["item_code"],
		"department": allocation["department"],
		"message": _(
			"{0} has Purchase requirement for {1} but no Department Warehouse is set for it; "
			"set the department warehouse before Purchase Material Requests can receive goods there."
		).format(allocation["department"], allocation["item_code"]),
	}
