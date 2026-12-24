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

## Block departments (URY Production Blocks)

A department with URY Production Blocks has one Production Plan per block.
Its Purchase requirement is the whole day: its bucket is the merge of every
live current-snapshot block plan (``_merge_buckets``), Drafts included.
Purchase rows link to the department's first block plan (lowest ``sequence``),
and netting counts outstanding Purchase rows on all of its block plans. Block
plans exist only from Sales Plan lock, so this Purchase runs at lock although
nothing is submitted yet.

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

from ury.ury.api.ury_production_stock_offset import frozen_offsets
from frappe import _
from frappe.query_builder.functions import Sum
from frappe.utils import cint, flt, nowdate

from ury.ury.api.ury_production_readiness import compute_readiness
from ury.ury.api.ury_production_settings import (
	PURCHASE_WAREHOUSE_DEPARTMENT,
	get_store_warehouse,
	purchase_request_warehouse_mode,
	use_store_stock_before_purchase,
)
from ury.ury.api.ury_production_blocks import compile_plan_bucket
from ury.ury.api.ury_production_plan_quantities import apply_production_plan_quantities
from ury.ury.api.ury_production_target_compiler import compile_production_targets
from ury.ury.api.ury_sales_plan_production_plan import (
	PP_BLOCK_FIELD,
	PP_DEPARTMENT_FIELD,
	PP_HASH_FIELD,
	get_live_production_plans,
)

SALES_PLAN_DOCTYPE = "URY Sales Plan"
PRODUCTION_PLAN_DOCTYPE = "Production Plan"
MATERIAL_REQUEST_DOCTYPE = "Material Request"
MATERIAL_REQUEST_TYPE_PURCHASE = "Purchase"
BLOCK_DOCTYPE = "URY Production Block"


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
	departments, blockers = compile_production_targets(
		snapshot, branch, company,
		stock_offsets=frozen_offsets(sales_plan, sales_plan_doc.get("approval_snapshot_hash")),
	)
	blockers = list(blockers)

	block_plans = _block_department_plans(sales_plan, sales_plan_doc.get("approval_snapshot_hash"))
	plan_by_department = _live_plan_by_department(sales_plan, block_plans)
	departments = _apply_department_plan_quantities(
		departments, plan_by_department, block_plans, sales_plan_doc
	)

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

	department_plan_names = _netting_plan_names(plan_by_department, block_plans)
	if bypass:
		outstanding_by_plan_item = _fold_block_outstanding(
			_existing_purchase_qty_by_plan_item(department_plan_names), block_plans
		)
		candidates = _bypass_allocations(readiness["rows"], plan_by_department, outstanding_by_plan_item)
	else:
		outstanding_by_item = _existing_purchase_qty_by_item(department_plan_names)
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


def _block_department_plans(sales_plan, snapshot_hash):
	"""Live block plans of the current snapshot, grouped per block department.

	Returns ``{department: [plan row, ...]}``, each list ordered by the block's
	``sequence`` (first block first). Plans of an older snapshot generation are
	left out: their quantities are superseded.
	"""
	rows = [
		row
		for row in get_live_production_plans(sales_plan)
		if row.get(PP_BLOCK_FIELD) and row.get(PP_HASH_FIELD) == snapshot_hash
	]
	sequences = _block_sequences({row[PP_BLOCK_FIELD] for row in rows})
	by_department = {}
	for row in rows:
		by_department.setdefault(row.get(PP_DEPARTMENT_FIELD), []).append(row)
	for department_rows in by_department.values():
		# Stable sort: blocks with equal sequence keep the newest-first order.
		department_rows.sort(key=lambda row: sequences.get(row[PP_BLOCK_FIELD], float("inf")))
	return by_department


def _live_plan_by_department(sales_plan, block_plans_by_department):
	"""The newest non-cancelled Production Plan per non-block department.

	A block department maps to its first block's plan instead, because its
	Purchase rows are linked there. ``get_live_production_plans`` is
	newest-first, so the first non-block row seen per department is kept.
	"""
	plan_by_department = {}
	for row in get_live_production_plans(sales_plan):
		department = row.get(PP_DEPARTMENT_FIELD)
		if row.get(PP_BLOCK_FIELD) or department in plan_by_department:
			continue
		plan_by_department[department] = row
	for department, department_rows in block_plans_by_department.items():
		plan_by_department[department] = department_rows[0]
	return plan_by_department


def _apply_department_plan_quantities(departments, plan_by_department, block_plans_by_department, sales_plan_doc):
	"""Scale each non-block department's targets to its Production Plan's own
	quantities and leave out departments whose plan is still Draft.

	A Draft plan's quantities may still be edited (Chef UI), so purchasing
	for it waits until it is submitted; the ``Production Plan`` ``on_submit``
	hook regenerates requests then, and the netting below creates only the
	delta. Block departments are never skipped: see ``_block_department_bucket``.
	"""
	scaled = {}
	for department, bucket in departments.items():
		if department in block_plans_by_department:
			continue
		plan_row = plan_by_department.get(department)
		if plan_row and plan_row.get("docstatus") == 0:
			continue
		if plan_row:
			bucket = apply_production_plan_quantities(bucket, plan_row["name"])
		scaled[department] = bucket
	for department, department_rows in block_plans_by_department.items():
		scaled[department] = _block_department_bucket(sales_plan_doc, department, department_rows)
	return scaled


def _block_department_bucket(sales_plan_doc, department, plan_rows):
	"""Merge of every block plan's own bucket for one block department.

	Draft and submitted block plans both count: a block's quantities are fixed
	at lock, so waiting for submit would leave part of the day uncovered.
	"""
	buckets = [compile_plan_bucket(sales_plan_doc, department, row["name"])[0] for row in plan_rows]
	return _merge_buckets(buckets)


def _netting_plan_names(plan_by_department, block_plans_by_department):
	"""Plans whose submitted Purchase rows count as outstanding supply: each
	department's mapped plan plus every block plan of a block department."""
	names = [row["name"] for row in plan_by_department.values()]
	names.extend(row["name"] for rows in block_plans_by_department.values() for row in rows)
	return list(dict.fromkeys(names))


def _block_sequences(block_names):
	"""``{block name: sequence}`` for URY Production Blocks in ``block_names``."""
	if not block_names:
		return {}
	rows = frappe.get_all(
		BLOCK_DOCTYPE,
		filters={"name": ["in", list(block_names)]},
		fields=["name", "sequence"],
	)
	return {row["name"]: cint(row["sequence"]) for row in rows}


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


# --- block bucket merge -------------------------------------------------------


def _merge_buckets(buckets):
	"""Merge one department's bucket per block plan into a single bucket.

	Targets merge by ``(item_code, bom_no)``: ``required_qty`` sums, and the
	``component_vector`` / ``raw_material_vector`` rows merge by ``item_code``
	with ``required_qty`` summed. Other fields come from the first row. External
	receipt targets merge the same way. The warehouse is the first one set.
	Inputs are never mutated.
	"""
	return {
		"warehouse": next((bucket.get("warehouse") for bucket in buckets if bucket.get("warehouse")), None),
		"targets": _merge_target_rows([row for bucket in buckets for row in bucket.get("targets") or []]),
		"external_receipt_targets": _merge_target_rows(
			[row for bucket in buckets for row in bucket.get("external_receipt_targets") or []]
		),
	}


def _merge_target_rows(rows):
	groups = {}
	for row in rows:
		groups.setdefault((row.get("item_code"), row.get("bom_no")), []).append(row)
	return [_merge_target_group(group) for group in groups.values()]


def _merge_target_group(rows):
	merged = dict(rows[0], required_qty=sum(flt(row.get("required_qty")) for row in rows))
	for field in ("component_vector", "raw_material_vector"):
		if any(field in row for row in rows):
			merged[field] = _merge_vector_rows(
				[vector_row for row in rows for vector_row in row.get(field) or []]
			)
	return merged


def _merge_vector_rows(rows):
	"""Sum ``required_qty`` per ``item_code``; the first row's other fields are kept."""
	by_item = {}
	for row in rows:
		item_code = row.get("item_code")
		if item_code in by_item:
			by_item[item_code]["required_qty"] = flt(by_item[item_code].get("required_qty")) + flt(row.get("required_qty"))
		else:
			by_item[item_code] = dict(row, required_qty=flt(row.get("required_qty")))
	return list(by_item.values())


# --- outstanding incoming supply (D15 netting) --------------------------------


def _purchase_qty_rows(plan_names, group_by_plan, warehouse=None):
	"""Summed ``qty`` of submitted Purchase Material Request rows linked (via
	``production_plan``) to ``plan_names``, grouped by ``item_code`` or by
	``(production_plan, item_code)``. ``warehouse`` further restricts the rows
	to one MR Item ``warehouse``. Callers guard empty ``plan_names``.
	"""
	MaterialRequest = frappe.qb.DocType(MATERIAL_REQUEST_DOCTYPE)
	MaterialRequestItem = frappe.qb.DocType("Material Request Item")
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
		.select(*group_fields, Sum(MaterialRequestItem.qty).as_("qty"))
		.where(MaterialRequestItem.production_plan.isin(plan_names))
		.where(MaterialRequest.material_request_type == MATERIAL_REQUEST_TYPE_PURCHASE)
		.where(MaterialRequest.docstatus == 1)
		.groupby(*group_fields)
	)
	if warehouse:
		query = query.where(MaterialRequestItem.warehouse == warehouse)
	return query.run(as_dict=True)


def _existing_purchase_qty_by_item(department_plan_names):
	"""Sum of ``qty`` already sitting on submitted Purchase Material Request
	rows linked (via ``production_plan``) to any of ``department_plan_names``,
	grouped by ``item_code``.

	Restricted to ``material_request_type = 'Purchase'`` -- Transfer MR rows
	on the same plans must not net off Purchase quantity.
	"""
	if not department_plan_names:
		return {}
	rows = _purchase_qty_rows(department_plan_names, group_by_plan=False)
	return {row["item_code"]: flt(row["qty"]) for row in rows}


def _existing_purchase_qty_by_plan_item(plan_names):
	"""Same as ``_existing_purchase_qty_by_item`` but keyed by
	``(production_plan, item_code)``. Used by bypass mode, which nets each
	department plan against its own Purchase rows only.
	"""
	if not plan_names:
		return {}
	rows = _purchase_qty_rows(plan_names, group_by_plan=True)
	return {(row["production_plan"], row["item_code"]): flt(row["qty"]) for row in rows}


def _fold_block_outstanding(outstanding_by_plan_item, block_plans_by_department):
	"""Bypass mode: move each block plan's outstanding Purchase qty onto its
	department's first block plan, the plan ``_live_plan_by_department`` maps to.
	"""
	first_plan_of = {
		row["name"]: rows[0]["name"]
		for rows in block_plans_by_department.values()
		for row in rows
	}
	folded = {}
	for (plan_name, item_code), qty in outstanding_by_plan_item.items():
		key = (first_plan_of.get(plan_name, plan_name), item_code)
		folded[key] = folded.get(key, 0.0) + qty
	return folded


def department_purchase_qty_by_item(production_plan, department_warehouse):
	"""``{item_code: qty}`` of submitted Purchase Material Request rows for
	``production_plan`` whose MR Item ``warehouse`` is ``department_warehouse``.

	Used by the Transfer MR module in Department modes so that Store only
	transfers what is not being purchased into the department.
	"""
	if not production_plan or not department_warehouse:
		return {}
	rows = _purchase_qty_rows([production_plan], group_by_plan=False, warehouse=department_warehouse)
	return {row["item_code"]: flt(row["qty"]) for row in rows}


def department_purchase_qty_by_item_for_plans(plan_names, department_warehouse):
	"""``{item_code: qty}`` of submitted Purchase Material Request rows linked
	(via ``production_plan``) to any of ``plan_names`` whose MR Item ``warehouse``
	is ``department_warehouse``. Used by a block's Transfer, whose day purchase
	may hang on an earlier block's plan (see ``department_purchase_qty_by_item``).
	"""
	if not plan_names or not department_warehouse:
		return {}
	rows = _purchase_qty_rows(list(plan_names), group_by_plan=False, warehouse=department_warehouse)
	return {row["item_code"]: flt(row["qty"]) for row in rows}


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
