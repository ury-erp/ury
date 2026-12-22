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

## Item Buffer Stock %

Items with ``custom_ury_buffer_stock_percent`` add ``buffer_qty = demand * pct / 100``
(per department row) on top of the readiness numbers, in this module only
(``ury_buffer_stock``). Per row ``buffered_shortage = max(0, demand + buffer -
department_stock)``. Store mode: ``max(0, sum(buffered_shortage) - store_stock) -
outstanding``; Department bypass, per row: ``buffered_shortage - outstanding``.
It is applied before packet-UOM rounding. Items with no percent behave exactly as
before, and readiness itself is unchanged.

In the Store modes each department's (buffered) shortage is first rounded up to
the Item's ``custom_ury_issue_multiple``, as the Transfer request is.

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

from fractions import Fraction
from math import ceil

import frappe
from erpnext.stock.doctype.item.item import get_uom_conv_factor

from ury.ury.api.ury_production_stock_offset import frozen_offsets
from frappe import _
from frappe.query_builder.functions import Sum
from frappe.utils import cint, flt, nowdate

from ury.ury.api.ury_buffer_stock import (
	buffered_department_shortage,
	buffered_store_shortage,
	get_item_buffer_percents,
)
from ury.ury.api.ury_production_readiness import _bin_actual_qty, compute_readiness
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
	buffer_pcts = get_item_buffer_percents({row["item_code"] for row in readiness["rows"]})
	# Caps each department's consumption credit at its own shortage.
	shortage_by_plan_item = _shortage_by_plan_item(readiness["rows"], plan_by_department, buffer_pcts)
	if bypass:
		outstanding_by_plan_item = _existing_purchase_qty_by_plan_item(
			department_plan_names,
			_stock_by_plan_item(readiness["rows"], plan_by_department),
			block_plans,
			shortage_by_plan_item,
		)
		candidates = _bypass_allocations(
			readiness["rows"], plan_by_department, outstanding_by_plan_item, buffer_pcts
		)
	else:
		outstanding_by_item = _existing_purchase_qty_by_item(
			department_plan_names,
			_stock_by_item(readiness["rows"], store_warehouse),
			shortage_by_plan_item,
			block_plans,
		)
		candidates = []
		for item_code, rows_for_item in _group_rows_by_item(readiness["rows"]).items():
			outstanding = outstanding_by_item.get(item_code, 0.0)
			candidates.extend(
				_allocate_purchase_requirement(
					rows_for_item, outstanding, buffer_pcts.get(item_code, 0.0)
				)
			)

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
	# Round per item and warehouse, not per department row (see the helper).
	allocations = _net_and_share_by_warehouse(allocations)
	# Same raw material on one department plan must be one Purchase row
	# (lemon 0.1 + 0.1 → 0.2).
	allocations = _consolidate_allocations_by_item_and_plan(allocations)
	# The recorded buffer is the part included in the row, so netting caps it
	# (docs/features/buffer_stock.md), as the Transfer request does.
	for allocation in allocations:
		if "buffer_qty" in allocation:
			allocation["buffer_qty"] = min(flt(allocation["buffer_qty"]), flt(allocation["qty"]))
	blockers.extend(_apply_purchase_uom(allocations))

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
			"purchase_qty": allocation["purchase_qty"],
			"purchase_uom": allocation["purchase_uom"],
			"conversion_factor": allocation["conversion_factor"],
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
	at lock, so waiting for submit would leave part of the day uncovered. Each
	block counts only what it keeps: a shortfall carried into a later block is
	already in that block's quantity (``_kept_bucket``).
	"""
	# Imported here: the Transfer module imports this one inside functions.
	from ury.ury.api.ury_production_transfer import _carry_taken_by_plan, _kept_bucket

	names = [row["name"] for row in plan_rows]
	taken_by_plan = _carry_taken_by_plan(names, sales_plan_doc.get("plan_date"))
	buckets = [
		_kept_bucket(
			compile_plan_bucket(sales_plan_doc, department, name)[0], name, taken_by_plan.get(name, {})
		)
		for name in names
	]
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


def _net_and_share_by_warehouse(allocations):
	"""Net each ``(item_code, warehouse)`` group once and hand out whole packets.

	Rows for one item into one warehouse from different department plans (a
	shared department warehouse in bypass mode) would each round up to a whole
	packet on their own: two rows of 1 Nos with Box = 3 Nos would buy 2 Box.
	The rows stay separate so each keeps its plan link. The group's requirement
	is its gross qty minus the outstanding qty of its own plans, rounded once,
	and whole packets are split by ``_distribute_packets``. A plan that gets no
	packet is dropped; the next run's netting sees the group's stock qty.

	Each allocation's ``qty`` is the netted stock qty on return. Groups with no
	packet rounding are netted per row.
	"""
	groups = {}
	for allocation in allocations:
		groups.setdefault((allocation["item_code"], allocation["warehouse"]), []).append(allocation)

	shared = []
	for (item_code, _warehouse), group in groups.items():
		config = _purchase_uom_config(item_code)
		outstanding_by_plan = {}
		for allocation in group:
			outstanding_by_plan[allocation["production_plan"]] = flt(allocation.get("outstanding"))

		if config["missing"] or not (config["whole"] or config.get("stock_whole")):
			for allocation in group:
				qty = max(0.0, flt(allocation["qty"]) - flt(allocation.get("outstanding")))
				if qty > 0:
					allocation["qty"] = qty
					shared.append(allocation)
			continue

		requirement = max(
			0.0,
			sum(flt(allocation["qty"]) for allocation in group) - sum(outstanding_by_plan.values()),
		)
		unit = _packet_unit(config["conversion_factor"]) if config.get("stock_whole") else 1
		packets = _to_purchase_qty(requirement, config) / unit
		counts = _distribute_packets(packets, [flt(allocation["qty"]) for allocation in group])
		for allocation, count in zip(group, counts):
			if count <= 0:
				continue
			allocation["qty"] = _stock_qty_of(count * unit, config)
			shared.append(allocation)
	return shared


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
			for field in ("base_demand_qty", "buffer_qty"):
				existing[field] = flt(existing.get(field)) + flt(allocation.get(field))
			continue
		merged[key] = dict(allocation)
		order.append(key)
	return [merged[key] for key in order]


def _bypass_allocations(readiness_rows, plan_by_department, outstanding_by_plan_item, buffer_pcts=None):
	"""Department-warehouse bypass mode (Store ignored).

	Per readiness row, the gross requirement is the department's own shortage
	plus its Buffer Stock % (see below); the outstanding Purchase qty already on
	that department's Production Plan for that item is returned alongside and
	netted by ``_net_and_share_by_warehouse``. ``store_shortage`` is not read. A
	department without a live plan carries no outstanding and is then reported
	by the caller's plan check.

	With a buffer: ``max(0, required_qty + buffer - department_available)``;
	without one this is exactly ``department_shortage``.
	"""
	buffer_pcts = buffer_pcts or {}
	allocations = []
	for row in readiness_rows:
		shortage, buffer_qty = buffered_department_shortage(row, buffer_pcts.get(row["item_code"]))
		if shortage <= 0:
			continue
		plan_row = plan_by_department.get(row["department"]) or {}
		outstanding = outstanding_by_plan_item.get((plan_row.get("name"), row["item_code"]), 0.0)
		allocations.append(
			{
				"item_code": row["item_code"],
				"department": row["department"],
				"department_warehouse": row["department_warehouse"],
				"stock_uom": row["stock_uom"],
				"qty": shortage,
				"outstanding": flt(outstanding),
				"base_demand_qty": flt(row.get("required_qty")),
				"buffer_qty": buffer_qty,
			}
		)
	return allocations


def _allocate_purchase_requirement(rows_for_item, outstanding_qty, buffer_pct=0.0):
	"""Split one item's not-yet-requested Purchase requirement across the
	departments that contributed to it.

	``rows_for_item`` are ``ury_production_readiness`` rows for one
	``item_code`` (one per contributing department); every row carries the
	same ``store_shortage``. The requirement is

	    max(0, store_shortage - outstanding_qty)

	With ``buffer_pct`` (Item Buffer Stock %), ``store_shortage`` becomes
	``max(0, sum(buffered_shortage) - store_available)`` with
	``buffered_shortage = max(0, required_qty + buffer - department_available)``
	per department (see ``ury_buffer_stock``).

	The requirement is split proportional to each department's buffered
	shortage, with the last contributing department absorbing
	any float remainder so the allocations always sum to exactly the
	requirement. Each department's share lands on that plan's own Purchase MR.
	"""
	if not rows_for_item:
		return []

	# Imported here: the Transfer module imports this one inside functions.
	from ury.ury.api.ury_production_transfer import apply_issue_multiples

	results = [buffered_department_shortage(row, buffer_pct) for row in rows_for_item]
	store_shortage = buffered_store_shortage(rows_for_item, buffer_pct)
	# The Transfer to each department is rounded up to the Item's issue multiple,
	# so Store needs that much: buy for the rounded shortages.
	issued = apply_issue_multiples(
		[{"item_code": row["item_code"], "qty": shortage} for row, (shortage, _buffer) in zip(rows_for_item, results)]
	)
	if any(entry["qty"] != shortage for entry, (shortage, _buffer) in zip(issued, results)):
		results = [(entry["qty"], buffer) for entry, (_shortage, buffer) in zip(issued, results)]
		store_shortage = max(
			0.0, sum(entry["qty"] for entry in issued) - flt(rows_for_item[0].get("store_available"))
		)
	requirement = max(0.0, flt(store_shortage) - flt(outstanding_qty))
	if requirement <= 0:
		return []

	# Weight = buffered department shortage (== department_shortage with no buffer).
	weighted = [(row, buffer, shortage) for row, (shortage, buffer) in zip(rows_for_item, results)]
	weighted = [entry for entry in weighted if entry[2] > 0]
	contributing = [entry[0] for entry in weighted]
	weights = [entry[2] for entry in weighted]
	total_department_shortage = sum(weights)
	if total_department_shortage <= 0:
		return []

	config = _purchase_uom_config(rows_for_item[0]["item_code"])
	if config["whole"] or config.get("stock_whole"):
		# Round once for the whole Store requirement, then hand out whole
		# packets: rounding each department's share would over-buy. Packets
		# are handed out in groups of ``unit`` so every share is a whole stock qty.
		unit = _packet_unit(config["conversion_factor"]) if config.get("stock_whole") else 1
		groups = _distribute_packets(
			_to_purchase_qty(requirement, config) / unit, weights
		)
		shares = [_stock_qty_of(count * unit, config) for count in groups]
	else:
		shares = []
		remaining = requirement
		for index, weight in enumerate(weights):
			if index == len(contributing) - 1:
				qty = remaining
			else:
				qty = flt(requirement * weight / total_department_shortage)
				remaining -= qty
			shares.append(qty)

	allocations = []
	for (row, buffer_qty, _weight), qty in zip(weighted, shares):
		if qty <= 0:
			continue
		allocations.append(
			{
				"item_code": row["item_code"],
				"department": row["department"],
				"department_warehouse": row["department_warehouse"],
				"stock_uom": row["stock_uom"],
				"qty": qty,
				"base_demand_qty": flt(row.get("required_qty")),
				"buffer_qty": buffer_qty,
			}
		)
	return allocations


# --- purchase UOM (packet) rounding -------------------------------------------


def _purchase_uom_config(item_code):
	"""Purchase UOM settings for ``item_code``, from standard Item fields only.

	Packet purchasing applies when ``Item.purchase_uom`` is set, differs from
	``stock_uom`` and has a conversion (Item UOM row, template row, or global
	UOM Conversion Factor). ``whole`` is ``UOM.must_be_whole_number`` of the
	purchase UOM: only then is the quantity rounded up (ERPNext Production
	Plan parity). ERPNext's ``get_conversion_factor`` silently returns 1.0 when
	no conversion exists, so existence is checked here; ``missing`` flags it
	and the config falls back to stock UOM.
	"""
	try:
		item = frappe.get_cached_value("Item", item_code, ["stock_uom", "purchase_uom", "variant_of"], as_dict=True)
	except frappe.DoesNotExistError:
		item = None
	config = {
		"uom": item.stock_uom if item else None,
		"conversion_factor": 1.0,
		"whole": False,
		"stock_whole": bool(item and frappe.get_cached_value("UOM", item.stock_uom, "must_be_whole_number")),
		"missing": False,
		"purchase_uom": None,
	}
	if not item or not item.purchase_uom or item.purchase_uom == item.stock_uom:
		return config

	conversion_factor = _purchase_conversion_factor(item_code, item.variant_of, item.purchase_uom, item.stock_uom)
	if not conversion_factor:
		config.update(missing=True, purchase_uom=item.purchase_uom)
		return config

	config.update(
		uom=item.purchase_uom,
		conversion_factor=conversion_factor,
		whole=bool(frappe.get_cached_value("UOM", item.purchase_uom, "must_be_whole_number")),
		stock_whole=bool(frappe.get_cached_value("UOM", item.stock_uom, "must_be_whole_number")),
	)
	return config


def _purchase_conversion_factor(item_code, variant_of, purchase_uom, stock_uom):
	for parent in (item_code, variant_of):
		if not parent:
			continue
		factor = frappe.db.get_value(
			"UOM Conversion Detail",
			{"parent": parent, "parenttype": "Item", "uom": purchase_uom},
			"conversion_factor",
		)
		if flt(factor) > 0:
			return flt(factor)
	return flt(get_uom_conv_factor(purchase_uom, stock_uom))


def _packet_unit(conversion_factor):
	"""Smallest whole number of purchase packets whose stock qty is whole.

	``n / d`` reduced: ``P * n / d`` is whole only when ``d`` divides ``P``.
	``limit_denominator`` keeps float factors such as 1/3 from producing a
	huge unit.
	"""
	return Fraction(str(conversion_factor)).limit_denominator(1000).denominator


def _stock_qty_of(purchase_qty, config):
	"""Stock qty of ``purchase_qty`` packets; exactly whole for a whole-number stock UOM.

	A float factor such as 0.333333333 would otherwise leave 0.999999999.
	"""
	qty = flt(purchase_qty * config["conversion_factor"])
	return float(round(qty)) if config.get("stock_whole") else qty


def _to_purchase_qty(stock_qty, config):
	"""``stock_qty`` in the purchase UOM, rounded up for whole-number UOMs.

	Whole-number stock UOM (``stock_whole``): the stock requirement is rounded
	up to whole stock units first, then the packet count is rounded up so that
	``packets * conversion_factor`` is a whole stock quantity. A non-whole
	purchase UOM (Box = 3 Nos) therefore buys whole boxes: 10 Nos -> 4 Box.

	Otherwise rounded to the plan-row precision before ``ceil`` so float noise
	(0.3 / 0.1 = 2.9999999999999996) never buys an extra packet.
	"""
	precision = frappe.get_precision("Material Request Plan Item", "quantity")
	conversion_factor = config["conversion_factor"]
	if config.get("stock_whole"):
		stock_units = ceil(flt(stock_qty, precision))
		packets = ceil(flt(stock_units / conversion_factor, precision))
		unit = _packet_unit(conversion_factor)
		return float(ceil(packets / unit) * unit)
	qty = flt(flt(stock_qty) / conversion_factor, precision)
	return float(ceil(qty)) if config["whole"] else qty


def _distribute_packets(total_packets, weights):
	"""Split ``total_packets`` (whole) across ``weights`` into whole packets that
	sum exactly to the total: floor of each exact share, remainder to the
	largest fractional parts (ties by position)."""
	total = int(round(total_packets))
	weight_sum = sum(weights)
	if total <= 0 or weight_sum <= 0:
		return [0] * len(weights)
	exact = [total * weight / weight_sum for weight in weights]
	counts = [int(share + 1e-9) for share in exact]
	by_fraction = sorted(range(len(weights)), key=lambda i: (-(exact[i] - counts[i]), i))
	for index in by_fraction[: total - sum(counts)]:
		counts[index] += 1
	return [float(count) for count in counts]


def _apply_purchase_uom(allocations):
	"""Set ``purchase_uom``, ``conversion_factor`` and ``purchase_qty`` on every
	allocation (``qty`` stays the stock-UOM quantity). A whole-number purchase
	UOM, or a whole-number stock UOM, rounds up and ``qty`` becomes
	``purchase_qty * conversion_factor`` (always whole for a whole stock UOM).

	Returns ``purchase_uom_conversion_missing`` blockers; such items stay in
	stock UOM.
	"""
	blockers = []
	reported = set()
	for allocation in allocations:
		config = _purchase_uom_config(allocation["item_code"])
		if config["missing"] and allocation["item_code"] not in reported:
			reported.add(allocation["item_code"])
			blockers.append(_purchase_uom_conversion_missing_blocker(allocation, config))
		conversion_factor = config["conversion_factor"]
		if config["whole"] or config.get("stock_whole"):
			allocation["purchase_qty"] = _to_purchase_qty(allocation["qty"], config)
			allocation["qty"] = _stock_qty_of(allocation["purchase_qty"], config)
		elif conversion_factor != 1.0:
			allocation["purchase_qty"] = _to_purchase_qty(allocation["qty"], config)
		else:
			allocation["purchase_qty"] = allocation["qty"]
		allocation["purchase_uom"] = config["uom"] if conversion_factor != 1.0 else allocation["stock_uom"]
		allocation["conversion_factor"] = conversion_factor
	return blockers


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
	"""Qty of the requirement that requests and consumption already answer for.

	The requirement is the plan's whole demand and the shortage already nets
	``stock``. So count what is still to arrive, plus the larger of what the
	plan has consumed and what arrived but is no longer in stock. Counting the
	full requested qty would net arrived goods twice (under-request); counting
	only what is still to arrive would request consumed material again.
	``consumed`` is capped at the department's shortage by the callers, so one
	department's use never covers another's need.
	"""
	return flt(pending) + max(flt(consumed), flt(fulfilled) - flt(stock), 0.0)


def _credited_consumption(plan_names, shortage_by_plan_item=None, block_plans=None):
	"""``{(production_plan, item_code): qty}`` consumed by ``plan_names``, block
	plans folded onto their department's first plan and each capped at that
	department's own shortage (``None`` leaves it uncapped)."""
	# Block plans are folded before counting: requests sit on the first block
	# plan while Work Orders consume against each block's own plan.
	consumed = _fold_block_values(
		consumed_totals(plan_names, group_by_plan=True), block_plans, lambda x, y: x + y
	)
	if shortage_by_plan_item is None:
		return consumed
	return {key: min(qty, flt(shortage_by_plan_item.get(key))) for key, qty in consumed.items()}


def _existing_purchase_qty_by_item(
	department_plan_names, stock_by_item=None, shortage_by_plan_item=None, block_plans=None
):
	"""Purchase supply already answered for, per ``item_code``, across the
	Purchase Material Request rows of ``department_plan_names`` and what their
	Work Orders consumed (see ``counted_supply``), with or without a request.
	``stock_by_item`` is the item's stock in the warehouses the requirement nets.

	Restricted to ``material_request_type = 'Purchase'`` -- Transfer MR rows
	on the same plans must not net off Purchase quantity.
	"""
	stock_by_item = stock_by_item or {}
	totals = request_totals(MATERIAL_REQUEST_TYPE_PURCHASE, department_plan_names)
	consumed = {}
	credited = _credited_consumption(department_plan_names, shortage_by_plan_item, block_plans)
	for (_plan_name, item_code), qty in credited.items():
		consumed[item_code] = consumed.get(item_code, 0.0) + qty
	supply = {}
	for item_code in set(totals) | set(consumed):
		_requested, pending, fulfilled = totals.get(item_code, (0.0, 0.0, 0.0))
		supply[item_code] = counted_supply(
			pending, fulfilled, consumed.get(item_code), stock_by_item.get(item_code)
		)
	return supply


def _existing_purchase_qty_by_plan_item(plan_names, stock_by_key=None, block_plans=None, shortage_by_plan_item=None):
	"""Same as ``_existing_purchase_qty_by_item`` but keyed by
	``(production_plan, item_code)``. Used by bypass mode, which nets each
	department plan against its own Purchase rows only.
	"""
	stock_by_key = stock_by_key or {}
	totals = request_totals(MATERIAL_REQUEST_TYPE_PURCHASE, plan_names, group_by_plan=True)
	totals = _fold_block_values(totals, block_plans, lambda x, y: tuple(map(sum, zip(x, y))))
	consumed = _credited_consumption(plan_names, shortage_by_plan_item, block_plans)
	supply = {}
	for key in set(totals) | set(consumed):
		_requested, pending, fulfilled = totals.get(key, (0.0, 0.0, 0.0))
		supply[key] = counted_supply(pending, fulfilled, consumed.get(key), stock_by_key.get(key))
	return supply


def _stock_by_item(readiness_rows, store_warehouse):
	"""Stock of each required item across the Store and the departments needing it."""
	warehouses = {}
	for row in readiness_rows:
		warehouses.setdefault(row["item_code"], {store_warehouse}).add(row.get("department_warehouse"))
	return {
		item_code: sum(_bin_actual_qty(item_code, warehouse) for warehouse in names if warehouse)
		for item_code, names in warehouses.items()
	}


def _fold_block_values(by_plan_item, block_plans_by_department, add):
	"""Bypass mode: move each block plan's values onto its department's first
	block plan, the plan ``_live_plan_by_department`` maps to.
	"""
	first_plan_of = {
		row["name"]: rows[0]["name"]
		for rows in (block_plans_by_department or {}).values()
		for row in rows
	}
	folded = {}
	for (plan_name, item_code), value in by_plan_item.items():
		key = (first_plan_of.get(plan_name, plan_name), item_code)
		folded[key] = add(folded[key], value) if key in folded else value
	return folded


def _shortage_by_plan_item(readiness_rows, plan_by_department, buffer_pcts):
	"""Buffered department shortage of each item, keyed like bypass netting."""
	shortages = {}
	for row in readiness_rows:
		key = ((plan_by_department.get(row["department"]) or {}).get("name"), row["item_code"])
		shortage, _buffer_qty = buffered_department_shortage(row, buffer_pcts.get(row["item_code"]))
		shortages[key] = shortages.get(key, 0.0) + shortage
	return shortages


def _stock_by_plan_item(readiness_rows, plan_by_department):
	"""Department stock of each required item, keyed like bypass netting."""
	return {
		((plan_by_department.get(row["department"]) or {}).get("name"), row["item_code"]):
			flt(row.get("department_available"))
		for row in readiness_rows
	}


def department_purchase_qty_by_item_for_plans(plan_names, department_warehouse, pending_only=False):
	"""``{item_code: qty}`` of submitted Purchase Material Request rows of
	``plan_names`` into ``department_warehouse``: the requested qty, or with
	``pending_only`` what is still to arrive.
	"""
	if not plan_names or not department_warehouse:
		return {}
	totals = request_totals(MATERIAL_REQUEST_TYPE_PURCHASE, plan_names, warehouse=department_warehouse)
	return {item_code: values[1 if pending_only else 0] for item_code, values in totals.items()}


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
					"quantity": allocation["purchase_qty"],
					"uom": allocation["purchase_uom"],
					"conversion_factor": allocation["conversion_factor"],
					"schedule_date": nowdate(),
					"custom_ury_base_demand_qty": flt(allocation.get("base_demand_qty")),
					"custom_ury_buffer_qty": flt(allocation.get("buffer_qty")),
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
			"qty": allocation["purchase_qty"],
			"uom": allocation["purchase_uom"],
			"conversion_factor": allocation["conversion_factor"],
			"warehouse": allocation["warehouse"],
			"schedule_date": nowdate(),
			"production_plan": allocation["production_plan"],
			"material_request_plan_item": allocation["material_request_plan_item"],
			"custom_ury_buffer_qty": flt(allocation.get("buffer_qty")),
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


def _purchase_uom_conversion_missing_blocker(allocation, config):
	return {
		"type": "purchase_uom_conversion_missing",
		"item_code": allocation["item_code"],
		"message": _(
			"{0} has Purchase UOM {1} but no conversion to its stock UOM {2}; the Purchase "
			"Material Request uses the stock UOM."
		).format(allocation["item_code"], config["purchase_uom"], allocation["stock_uom"]),
	}
