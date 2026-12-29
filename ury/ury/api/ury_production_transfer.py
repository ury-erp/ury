# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Department Transfer Material Request and Store-to-Department stock
transfer execution for the URY Production Plan Automation feature.

Two responsibilities, both scoped to **one department Production Plan** (per
``ongoing/production-plan-automation/PLAN.md``, "Material Requests" --
"Transfer MR, at department Production Plan level", and the "Agent 5"
task section):

1. ``generate_transfer_material_request_for_production_plan`` -- create and
   submit a Material Transfer Material Request, Store Warehouse to the
   plan's Department Warehouse, for that department's not-yet-requested
   shortage.
2. ``execute_store_to_department_transfer`` -- under Store Bin locks (D9),
   revalidate (D17) and map the plan's already-submitted Transfer MR(s) to
   Material Transfer Stock Entries using ERPNext's own
   ``material_request.make_stock_entry`` (never a hand-built entry).

Neither function re-derives a BOM or a stock quantity of its own. Both read
``ury_production_target_compiler.compile_production_targets`` (structural
requirement) and ``ury_production_readiness.compute_readiness`` (stock
picture) exactly the way Agent 4's Purchase MR module does, restricted here
to a single department's bucket -- the shape
``ury_production_readiness`` documents itself as what "Agent 5/8 need when
revalidating one department under Bin locks" (D17).

## Quantity (task spec, not independently re-derived)

The Transfer MR quantity for an item is that department's
``department_shortage`` (demand after netting the department's own stock),
never ``store_shortage`` -- unlike Purchase MRs (which net against shared
Store shortfall), a Transfer MR is a request to move stock that Store is
assumed to have; whether Store actually has it is a question for
*execution* time (Bin locks + revalidation below), not creation time.

## D8 -- native per-row traceability

Every Transfer MR row sets ``Material Request Item.production_plan`` and
``material_request_plan_item``, and a ``Material Request Plan Item`` row is
appended onto the department plan's own ``mr_items`` *before* the Material
Request is created -- identical mechanism to Agent 4's Purchase MR, mirrored
here rather than reinvented. The ``mr_items`` row's ``warehouse`` is the
**Department** Warehouse here (a Transfer's destination), not the Store
Warehouse Agent 4 uses for a Purchase row's destination -- each
``material_request_type`` gets its own correct "for" warehouse on that
native field.

## D15 -- submitted, never a draft; supplementary on growth

Inserted and submitted immediately. ``_transfer_supply_by_item`` nets
off qty already sitting on non-cancelled linked Transfer MR rows for this
plan (restricted to ``material_request_type = 'Material Transfer'`` -- the
same plan also carries Purchase MR rows via ``production_plan``, and netting
those off here would silently under-request Transfer quantity). A repeated
call with an unchanged picture computes a zero delta and creates nothing; a
call after the requirement grew creates a supplementary MR for the delta
only. Over-coverage is left alone.

## D9 / D17 -- Bin locks and revalidation under them

``execute_store_to_department_transfer`` preflights (advisory, no lock), then
-- if the department's own items still need Store stock -- locks exactly
those Store Bin rows, sorted ascending by ``item_code`` (only one Store
Warehouse exists, so ``(item_code, warehouse)`` collapses to ``item_code``;
``_lock_store_bins`` still carries the warehouse in the tuple it returns, for
a future multi-store-warehouse world and so a test can assert both parts of
the key), in one pass, before any write. A Bin row that does not exist is
never created just to lock it -- absence is read straight through as
zero-stock, the same as the readiness engine's own ``_bin_actual_qty``. Once
every lock is held, the full readiness calculation is re-run for this
department; if the picture changed (a concurrent department consumed the
Store stock this one was counting on), the function aborts with blockers
having created nothing at all -- no Stock Entry, no write of any kind.

## Department Purchase warehouse modes (Part B)

In both Department modes (see ``ury_production_plan_material_request``), the
requirement nets off the qty already purchased into this plan's department
warehouse (``request_totals``) in addition to the existing
Transfer qty. Store therefore transfers only what is not being purchased into
the department. In bypass mode the Purchase rows cover the whole
``department_shortage``, so no Transfer MR is created. Store mode is unchanged.

## Item Buffer Stock %

An item's ``custom_ury_buffer_stock_percent`` adds ``buffer = required_qty * pct / 100``
to the department demand: transfer requirement is
``max(0, required_qty + buffer - department_stock)`` (unchanged
``department_shortage`` when no buffer), before netting outstanding qty.
Readiness itself is not changed.

## Reuse / skip already-transferred quantity

Deliberately **not** hand-tracked. ``erpnext...material_request.make_stock_entry``
maps a submitted Material Request to a Stock Entry through ``get_mapped_doc``,
whose own per-row ``condition`` (``ordered_qty < stock_qty``) and
``update_item`` postprocess (``qty = stock_qty - ordered_qty``) already skip
fully-transferred rows and compute exactly the remaining quantity for a
partially-transferred one. ``ordered_qty`` itself is kept current by
ERPNext's own ``Stock Entry`` ``on_submit``/``on_cancel`` hook
(``material_request.update_completed_and_requested_qty``), which fires
automatically because the mapped Stock Entry Detail rows carry
``material_request`` / ``material_request_item`` back to their source. A
retry that finds a Material Request already fully mapped gets an empty
``items`` table back from the mapper and creates no Stock Entry for it --
this module reads that as "nothing left to transfer", not as an error.

## Zero hand-built Stock Entries

``_execute_transfer_material_request`` only ever calls the imported
``make_stock_entry`` and then ``insert``/``submit`` on what it returns. This
satisfies ``ury_manufacture_enforcement``-adjacent expectations elsewhere in
the app that a Stock Entry linked to a Material Request came from the
native mapper, and it is what keeps Material Request progress
(``per_ordered``, status) updating for free.
"""

import json
from math import ceil

import frappe

from ury.ury.api.ury_production_stock_offset import frozen_offsets

from ury.ury.api.ury_batch_calc import round_up_to_multiple
from frappe import _
from frappe.utils import flt, nowdate

try:
	from erpnext.stock.doctype.material_request.mapper import make_stock_entry as erpnext_make_stock_entry
except ImportError:  # ERPNext 16
	from erpnext.stock.doctype.material_request.material_request import (
		make_stock_entry as erpnext_make_stock_entry,
	)

from ury.ury.api.ury_buffer_stock import (
	buffered_department_shortage,
	get_item_buffer_percents,
	with_buffered_rows,
)
from ury.ury.api.ury_production_readiness import compute_readiness, store_shortage_blocker
from ury.ury.api.ury_production_settings import (
	PURCHASE_WAREHOUSE_DEPARTMENT,
	get_store_warehouse,
	purchase_request_warehouse_mode,
	transfer_in_purchase_uom,
	transfer_whole_day,
)
from ury.ury.api.ury_production_blocks import BLOCK_DOCTYPE, carry_walk, compile_plan_bucket, is_block_plan
from ury.ury.api.ury_production_plan_quantities import (
	apply_production_plan_quantities,
	apply_quantities_to_bucket,
)
from ury.ury.api.ury_production_target_compiler import compile_production_targets
from ury.ury.api.ury_sales_plan_production_plan import (
	PP_BLOCK_FIELD,
	PP_DEPARTMENT_FIELD,
	PP_DEPARTMENT_WAREHOUSE_FIELD,
	PP_HASH_FIELD,
	PP_SALES_PLAN_FIELD,
	get_live_production_plans,
)

SALES_PLAN_DOCTYPE = "URY Sales Plan"
PP_PURCHASE_CONSUMED_FIELD = "custom_ury_purchase_consumed"
PRODUCTION_PLAN_DOCTYPE = "Production Plan"
PLAN_ITEM_DOCTYPE = "Production Plan Item"
MATERIAL_REQUEST_DOCTYPE = "Material Request"
STOCK_ENTRY_DOCTYPE = "Stock Entry"
BIN_DOCTYPE = "Bin"
MATERIAL_REQUEST_TYPE_TRANSFER = "Material Transfer"


# --- 1. Transfer Material Request, one per department plan -------------------


@frappe.whitelist(methods=["POST"])
def generate_transfer_material_request_for_production_plan(production_plan):
	"""Compute and, if anything is owed, create+submit one supplementary
	Material Transfer Material Request (Store -> this plan's Department
	Warehouse) covering the not-yet-requested portion of this department's
	shortage.

	Returns:

		{
		    "production_plan": "MFG-PP-2026-00001",
		    "material_request": "MAT-MR-2026-00002",   # or None if fully covered already
		    "rows": [{"item_code": ..., "qty": ...}, ...],
		    "blockers": [...],
		}

	Safe to call repeatedly (see module docstring, "D15"). In Department
	purchase modes, qty already purchased into this plan's department warehouse
	is netted off too, so no Transfer is requested for it.
	"""
	frappe.has_permission(PRODUCTION_PLAN_DOCTYPE, "read", production_plan, throw=True)
	frappe.has_permission(MATERIAL_REQUEST_DOCTYPE, "create", throw=True)

	result = _generate_transfer(production_plan)
	# The submit hook raises the top-up Purchase before this Transfer, so the
	# block's use of the day purchase is final here.
	if frappe.db.get_value(PRODUCTION_PLAN_DOCTYPE, production_plan, "docstatus") == 1:
		record_purchase_consumption(production_plan)
	return result


def _generate_transfer(production_plan):
	plan_doc = frappe.get_doc(PRODUCTION_PLAN_DOCTYPE, production_plan)
	sales_plan = plan_doc.get(PP_SALES_PLAN_FIELD)
	if not sales_plan:
		frappe.throw(
			_("{0} has no linked URY Sales Plan; it is not a department production plan.").format(production_plan),
			frappe.ValidationError,
		)
	department = plan_doc.get(PP_DEPARTMENT_FIELD)
	department_warehouse = plan_doc.get(PP_DEPARTMENT_WAREHOUSE_FIELD)

	sales_plan_doc = frappe.get_doc(SALES_PLAN_DOCTYPE, sales_plan)
	whole_day = is_block_plan(production_plan) and transfer_whole_day()
	if whole_day:
		# One request for all the department's blocks, kept on the first block plan.
		plan_names = _department_block_plan_names(production_plan, all_blocks=True)
		production_plan = plan_names[0]
		plan_doc = frappe.get_doc(PRODUCTION_PLAN_DOCTYPE, production_plan)
		bucket, blockers = _day_bucket(sales_plan_doc, department, plan_names)
	else:
		plan_names = [production_plan]
		bucket, blockers = _compile_department_bucket(sales_plan_doc, department, production_plan)
	blockers = list(blockers)

	store_warehouse = get_store_warehouse(plan_doc.get("company"))
	readiness = compute_readiness({department: bucket}, store_warehouse=store_warehouse)
	blockers.extend(readiness["blockers"])
	if not whole_day:
		_reserve_earlier_block_stock(sales_plan_doc, department, production_plan, store_warehouse, readiness["rows"])

	if (
		not whole_day
		and is_block_plan(production_plan)
		and purchase_request_warehouse_mode() == PURCHASE_WAREHOUSE_DEPARTMENT
	):
		outstanding_by_item = _block_supply_by_item(
			sales_plan_doc, department, production_plan, department_warehouse, store_warehouse, readiness["rows"]
		)
	else:
		outstanding_by_item = _transfer_supply_by_item(plan_names, department_warehouse, readiness["rows"])

	buffer_pcts = get_item_buffer_percents({row["item_code"] for row in readiness["rows"]})
	whole_uoms = _whole_number_uoms({row["stock_uom"] for row in readiness["rows"]})
	allocations = []
	for row in readiness["rows"]:
		shortage, buffer_qty = buffered_department_shortage(row, buffer_pcts.get(row["item_code"]))
		allocations.append({
			"item_code": row["item_code"],
			"stock_uom": row["stock_uom"],
			"qty": shortage,
			"base_demand_qty": flt(row.get("required_qty")),
			"buffer_qty": buffer_qty,
		})
	# Same raw material shared by multiple finished goods in this department
	# must become one Transfer MR row with summed qty (e.g. lemon 0.1 + 0.1 → 0.2).
	# Consolidate before netting and rounding: per-row rounding would turn two
	# 0.1 Nos rows into 2 Nos instead of 1, and per-row netting would
	# under-transfer when one row's shortage is below the outstanding qty.
	allocations = _consolidate_allocations_by_item_code(allocations)
	netted = []
	for allocation in allocations:
		remaining = max(0.0, flt(allocation["qty"]) - flt(outstanding_by_item.get(allocation["item_code"], 0.0)))
		if remaining <= 0:
			continue
		# Base demand stays the gross collected demand; only qty is netted, and
		# the buffer is capped by what is still owed (docs/features/buffer_stock.md).
		allocation["qty"] = remaining
		allocation["buffer_qty"] = min(flt(allocation["buffer_qty"]), remaining)
		netted.append(allocation)
	allocations = netted
	for allocation in allocations:
		if allocation["stock_uom"] in whole_uoms:
			_round_whole_stock_allocation(allocation)
	# Store issue multiple (Item.custom_ury_issue_multiple): the request is
	# rounded up so the store issues whole packs; the excess is carried in the
	# department and nets off the next request (track sa-batch-production-release-1).
	allocations = apply_issue_multiples(allocations)

	if not allocations:
		return {"production_plan": production_plan, "material_request": None, "rows": [], "blockers": blockers}

	if not store_warehouse:
		blockers.append(_store_warehouse_not_configured_blocker())
		return {"production_plan": production_plan, "material_request": None, "rows": [], "blockers": blockers}

	for allocation in allocations:
		_set_request_uom(allocation)
	_append_mr_items_and_assign_names(plan_doc, allocations, department_warehouse)
	mr_name = _create_and_submit_transfer_material_request(
		company=sales_plan_doc.get("company"),
		store_warehouse=store_warehouse,
		department_warehouse=department_warehouse,
		production_plan=production_plan,
		allocations=allocations,
	)

	rows = [{"item_code": allocation["item_code"], "qty": allocation["qty"]} for allocation in allocations]
	return {"production_plan": production_plan, "material_request": mr_name, "rows": rows, "blockers": blockers}


def _day_bucket(sales_plan_doc, department, block_plans):
	"""All of a department's blocks as one bucket; carried quantity counts once."""
	taken_by_plan = _carry_taken_by_plan(block_plans, sales_plan_doc.get("plan_date"))
	day = {"warehouse": None, "targets": [], "external_receipt_targets": []}
	blockers = []
	for plan_name in block_plans:
		bucket, found = _compile_department_bucket(sales_plan_doc, department, plan_name)
		kept = _kept_bucket(bucket, plan_name, taken_by_plan.get(plan_name, {}))
		blockers.extend(found)
		day["warehouse"] = day["warehouse"] or kept.get("warehouse")
		for key in ("targets", "external_receipt_targets"):
			day[key].extend(kept.get(key) or [])
	return day, blockers


def _reserve_earlier_block_stock(sales_plan_doc, department, production_plan, store_warehouse, rows):
	"""Take earlier blocks' unconsumed material out of a block plan's department stock, in place.

	The department's blocks share one warehouse. What an earlier submitted block
	keeps (``_kept_bucket``) and its Work Orders have not consumed yet is still
	that block's, so this block must not count it as its own stock.
	"""
	if not is_block_plan(production_plan):
		return
	from ury.ury.api.ury_production_plan_material_request import consumed_totals

	block_plans = _department_block_plan_names(production_plan)
	if not block_plans[:-1]:
		return
	submitted = set(
		frappe.get_all(
			PRODUCTION_PLAN_DOCTYPE, filters={"name": ["in", block_plans[:-1]], "docstatus": 1}, pluck="name"
		)
	)
	if not submitted:
		return
	taken_by_plan = _carry_taken_by_plan(block_plans, sales_plan_doc.get("plan_date"))
	consumed = consumed_totals(list(submitted), group_by_plan=True)
	reserved = {}
	for plan_name in submitted:
		bucket, _blockers = _compile_department_bucket(sales_plan_doc, department, plan_name)
		kept = _kept_bucket(bucket, plan_name, taken_by_plan.get(plan_name, {}))
		for row in compute_readiness({department: kept}, store_warehouse=store_warehouse)["rows"]:
			item_code = row["item_code"]
			unused = max(0.0, flt(row["required_qty"]) - consumed.get((plan_name, item_code), 0.0))
			reserved[item_code] = reserved.get(item_code, 0.0) + unused
	for row in rows:
		if not reserved.get(row["item_code"]):
			continue
		row["department_available"] = max(0.0, flt(row["department_available"]) - reserved[row["item_code"]])
		row["department_shortage"] = max(0.0, flt(row["required_qty"]) - row["department_available"])
		row["store_shortage"] = max(0.0, row["department_shortage"] - flt(row.get("store_available")))


def _block_supply_by_item(sales_plan_doc, department, production_plan, department_warehouse, store_warehouse, readiness_rows):
	"""``_transfer_supply_by_item`` for a block plan in Department Warehouse mode.

	The day's purchase is shared by the department's blocks: this block may net
	what earlier blocks left of it, and of that only what is still to arrive,
	since arrived goods are already in the department stock.
	"""
	from ury.ury.api.ury_production_plan_material_request import department_purchase_qty_by_item_for_plans

	supply = _transfer_supply_by_item([production_plan], department_warehouse, readiness_rows, with_purchase=False)
	free = _block_purchase_remaining_by_item(
		sales_plan_doc, department, production_plan, department_warehouse, store_warehouse
	)
	block_plans = _department_block_plan_names(production_plan)
	pending = department_purchase_qty_by_item_for_plans(
		block_plans[: block_plans.index(production_plan) + 1], department_warehouse, pending_only=True
	)
	for item_code, qty in free.items():
		usable = max(0.0, min(flt(qty), flt(pending.get(item_code))))
		if usable:
			supply[item_code] = flt(supply.get(item_code)) + usable
	return supply


def _block_purchase_remaining_by_item(sales_plan_doc, department, production_plan, department_warehouse, store_warehouse):
	"""Department Warehouse purchase still free for this block, ``{item_code: qty}``.

	Purchase of a block department hangs on the first block plan (bypass mode)
	or on the block that raised it, so a later block's own lookup misses the
	day's purchase and would request the same supply from Store twice. The free
	qty of block k is the purchase linked to blocks 1..k, minus what each earlier
	block j < k consumed: ``consumed_j = min(department_shortage_j, free_j)``.
	Purchase linked to a later block is never free for an earlier one. For the
	first block nothing is consumed, so this is its own linked purchase, as before.

	Carry: a block's unproduced quantity can be carried into a later block
	(``carry_walk``, which adds it to that block's requirement). Block j only
	consumes the quantity it keeps (``_kept_bucket``), so the carried share is
	not counted once here and again in block k's own shortage.

	Stored consumption: when a submitted block's Transfer is generated it records
	what it consumed of the day purchase (``record_purchase_consumption``), per
	raw item with the requirement it was measured against. Netting uses that
	figure, scaled down when later carry reduced what the block keeps, so stock
	that lands and is used since does not shrink it. A plan submitted before the
	field existed has no stored figure and falls back to the live
	``department_shortage``, which reads too small once earlier stock has landed
	and been consumed.
	"""
	from ury.ury.api.ury_production_plan_material_request import department_purchase_qty_by_item_for_plans

	block_plans = _department_block_plan_names(production_plan)
	taken_by_plan = _carry_taken_by_plan(block_plans, sales_plan_doc.get("plan_date"))
	consumed = {}
	for plan_name in block_plans:
		linked = department_purchase_qty_by_item_for_plans(
			block_plans[: block_plans.index(plan_name) + 1], department_warehouse
		)
		free = {item_code: flt(qty) - consumed.get(item_code, 0.0) for item_code, qty in linked.items()}
		if plan_name == production_plan:
			return free

		bucket, _blockers = _compile_department_bucket(sales_plan_doc, department, plan_name)
		kept = _kept_bucket(bucket, plan_name, taken_by_plan.get(plan_name, {}))
		readiness = compute_readiness({department: kept}, store_warehouse=store_warehouse)
		stored = _stored_consumption(plan_name)
		shortage_by_item, required_by_item = _buffered_shortage_by_item(readiness["rows"])
		if stored is None:
			takes = {
				item_code: min(shortage, max(0.0, free.get(item_code, 0.0)))
				for item_code, shortage in shortage_by_item.items()
			}
		else:
			takes = {}
			for item_code, (qty, required) in stored.items():
				kept_share = min(1.0, required_by_item.get(item_code, 0.0) / required) if required > 0 else 1.0
				takes[item_code] = min(qty * kept_share, max(0.0, free.get(item_code, 0.0)))
		for item_code, take in takes.items():
			consumed[item_code] = consumed.get(item_code, 0.0) + take
	return {}


def _buffered_shortage_by_item(rows, buffer_pcts=None):
	"""``(shortage, required)`` per raw item, the shortage with its Buffer Stock %.

	The day purchase and each block's Transfer both include the buffer, so what a
	block uses of the purchase must include it too; without it a later block
	reads more free purchase than there is and is under-supplied.
	"""
	if buffer_pcts is None:
		buffer_pcts = get_item_buffer_percents({row["item_code"] for row in rows})
	shortage_by_item, required_by_item = {}, {}
	for row in rows:
		item_code = row["item_code"]
		shortage, _buffer_qty = buffered_department_shortage(row, buffer_pcts.get(item_code))
		shortage_by_item[item_code] = shortage_by_item.get(item_code, 0.0) + shortage
		required_by_item[item_code] = required_by_item.get(item_code, 0.0) + flt(row.get("required_qty"))
	return shortage_by_item, required_by_item


def _carry_taken_by_plan(block_plans, plan_date):
	"""``{plan_name: {item_code: qty}}`` that later blocks took from each plan's shortfall."""
	rows = {
		row["name"]: row
		for row in frappe.get_all(
			PRODUCTION_PLAN_DOCTYPE, filters={"name": ["in", block_plans]}, fields=["name", "docstatus"]
		)
	}
	_pool, taken = carry_walk([rows[name] for name in block_plans if name in rows], None, plan_date)
	by_plan = {}
	for plan_name, by_key in taken.items():
		for (item_code, _warehouse), qty in by_key.items():
			items = by_plan.setdefault(plan_name, {})
			items[item_code] = flt(items.get(item_code)) + qty
	return by_plan


def _consumption_field_exists():
	return frappe.get_meta(PRODUCTION_PLAN_DOCTYPE).has_field(PP_PURCHASE_CONSUMED_FIELD)


def _stored_consumption(plan_name):
	"""``{item_code: (consumed, required)}`` recorded at submit, or None when absent."""
	if not _consumption_field_exists():
		return None
	raw = frappe.db.get_value(PRODUCTION_PLAN_DOCTYPE, plan_name, PP_PURCHASE_CONSUMED_FIELD)
	if not raw:
		return None
	return {item_code: (flt(pair[0]), flt(pair[1])) for item_code, pair in json.loads(raw).items()}


def record_purchase_consumption(production_plan):
	"""Store, once, how much of the day purchase a submitted block plan consumes.

	Per raw item: ``min(department_shortage, free purchase)`` and the requirement
	it was measured against, as JSON on the plan. Later blocks net against this
	instead of recomputing the shortage from stock that has moved on. Only block
	plans in Department Warehouse purchase mode record; others have no use for it.
	"""
	if (
		not is_block_plan(production_plan)
		or purchase_request_warehouse_mode() != PURCHASE_WAREHOUSE_DEPARTMENT
		or not _consumption_field_exists()
		or frappe.db.get_value(PRODUCTION_PLAN_DOCTYPE, production_plan, PP_PURCHASE_CONSUMED_FIELD)
	):
		return
	plan_doc = frappe.get_doc(PRODUCTION_PLAN_DOCTYPE, production_plan)
	department = plan_doc.get(PP_DEPARTMENT_FIELD)
	sales_plan_doc = frappe.get_doc(SALES_PLAN_DOCTYPE, plan_doc.get(PP_SALES_PLAN_FIELD))
	store_warehouse = get_store_warehouse(plan_doc.get("company"))
	free = _block_purchase_remaining_by_item(
		sales_plan_doc, department, production_plan, plan_doc.get(PP_DEPARTMENT_WAREHOUSE_FIELD), store_warehouse
	)
	bucket, _blockers = _compile_department_bucket(sales_plan_doc, department, production_plan)
	readiness = compute_readiness({department: bucket}, store_warehouse=store_warehouse)
	shortage_by_item, required_by_item = _buffered_shortage_by_item(readiness["rows"])
	stored = {
		item_code: [min(shortage, max(0.0, flt(free.get(item_code)))), required_by_item.get(item_code, 0.0)]
		for item_code, shortage in shortage_by_item.items()
	}
	frappe.db.set_value(
		PRODUCTION_PLAN_DOCTYPE, production_plan, PP_PURCHASE_CONSUMED_FIELD, json.dumps(stored),
		update_modified=False,
	)


def _kept_bucket(bucket, plan_name, taken):
	"""Block ``plan_name``'s bucket reduced to the quantity the block keeps.

	``taken`` is ``{item_code: qty}`` that later blocks carried out of this
	block's shortfall (``_carry_taken_by_plan``). Per finished Production Plan
	Item row, carried = min(unproduced, carry still unassigned for that item);
	kept = planned - carried. The kept planned qty per (item_code, bom_no) is
	applied with ``apply_quantities_to_bucket``, so each finished item's
	raw-material vector is scaled exactly, and only the raws that item consumes
	move. With no carry the kept quantities equal the planned ones and the
	bucket is unchanged.
	"""
	rows = frappe.get_all(
		PLAN_ITEM_DOCTYPE,
		filters={"parenttype": PRODUCTION_PLAN_DOCTYPE, "parent": plan_name},
		fields=["item_code", "bom_no", "planned_qty", "produced_qty"],
		order_by="idx",
	)
	carry_left = dict(taken)
	kept_by_target = {}
	for row in rows:
		planned = flt(row["planned_qty"])
		unproduced = max(0.0, planned - flt(row["produced_qty"]))
		carried = min(unproduced, carry_left.get(row["item_code"], 0.0))
		carry_left[row["item_code"]] = carry_left.get(row["item_code"], 0.0) - carried
		key = (row["item_code"], row["bom_no"])
		kept_by_target[key] = flt(kept_by_target.get(key)) + planned - carried
	return apply_quantities_to_bucket(bucket, kept_by_target)


def _department_block_plan_names(production_plan, all_blocks=False):
	"""Live block plans of ``production_plan``'s department for the same Sales Plan
	and snapshot generation, ordered by block sequence, ending with
	``production_plan`` itself (``all_blocks``: with the later ones too).
	One plan per block (newest wins)."""
	plan = frappe.db.get_value(
		PRODUCTION_PLAN_DOCTYPE,
		production_plan,
		[PP_SALES_PLAN_FIELD, PP_DEPARTMENT_FIELD, PP_HASH_FIELD],
		as_dict=True,
	)
	live = [
		row
		for row in get_live_production_plans(plan[PP_SALES_PLAN_FIELD])
		if row.get(PP_BLOCK_FIELD)
		and row.get(PP_DEPARTMENT_FIELD) == plan[PP_DEPARTMENT_FIELD]
		and row.get(PP_HASH_FIELD) == plan[PP_HASH_FIELD]
	]
	plan_by_block = {}
	for row in live:  # newest first: the first row per block wins
		plan_by_block.setdefault(row[PP_BLOCK_FIELD], row["name"])
	sequences = {
		row["name"]: row["sequence"]
		for row in frappe.get_all(
			BLOCK_DOCTYPE, filters={"name": ["in", list(plan_by_block)]}, fields=["name", "sequence"]
		)
	} if plan_by_block else {}
	ordered = sorted(plan_by_block, key=lambda block: sequences.get(block, float("inf")))
	names = [plan_by_block[block] for block in ordered]
	if production_plan not in names:
		names.append(production_plan)
	return names if all_blocks else names[: names.index(production_plan) + 1]


def _compile_department_bucket(sales_plan_doc, department, production_plan=None):
	"""One department's compiled bucket, in the one-entry-dict shape both
	``compute_readiness`` and this module's callers need (see that module's
	docstring). Recompiled fresh on every call -- cheap, read-only, and the
	only way ``execute_store_to_department_transfer`` can revalidate under
	Bin locks (D17) against the current snapshot rather than a stale one."""
	if production_plan and is_block_plan(production_plan):
		return compile_plan_bucket(sales_plan_doc, department, production_plan)
	snapshot = sales_plan_doc.get("approval_snapshot")
	if not snapshot:
		frappe.throw(
			_("{0} has no frozen approval snapshot; it must be Approved before Transfer Material Requests can be generated.").format(
				sales_plan_doc.name
			),
			frappe.ValidationError,
		)
	branch = sales_plan_doc.get("branch")
	company = sales_plan_doc.get("company")
	departments, blockers = compile_production_targets(
		snapshot, branch, company,
		stock_offsets=frozen_offsets(sales_plan_doc.name, sales_plan_doc.get("approval_snapshot_hash")),
	)
	bucket = departments.get(department) or {
		"warehouse": None,
		"targets": [],
		"external_receipt_targets": [],
	}
	if production_plan:
		# Act on the Production Plan's own quantities (a Draft plan may have
		# been edited), never the recompiled ones.
		bucket = apply_production_plan_quantities(bucket, production_plan)
	return bucket, blockers


def _transfer_supply_by_item(plan_names, department_warehouse, readiness_rows, with_purchase=True):
	"""Supply already answered for these plans' department, per ``item_code``:
	its Transfer requests and, in Department purchase modes, the purchases into
	the department warehouse, combined before ``counted_supply`` so arrived
	stock and consumption are each counted once. Consumption counts with or
	without a request, up to the department's (buffered) shortage.
	"""
	# Imported here, not at module top: the Purchase MR module imports
	# readiness/settings and must not form an import cycle with this one.
	from ury.ury.api.ury_production_plan_material_request import (
		consumed_totals,
		counted_supply,
		request_totals,
	)

	sources = [request_totals(MATERIAL_REQUEST_TYPE_TRANSFER, plan_names)]
	if with_purchase and purchase_request_warehouse_mode() == PURCHASE_WAREHOUSE_DEPARTMENT and department_warehouse:
		sources.append(request_totals("Purchase", plan_names, warehouse=department_warehouse))
	consumed = consumed_totals(plan_names)
	if not any(sources) and not consumed:
		return {}
	buffer_pcts = get_item_buffer_percents({row["item_code"] for row in readiness_rows})
	shortage, _required = _buffered_shortage_by_item(readiness_rows, buffer_pcts)
	stock = {row["item_code"]: flt(row.get("department_available")) for row in readiness_rows}
	supply = {}
	for item_code in set(consumed).union(*sources):
		pending = sum(source.get(item_code, (0.0, 0.0, 0.0))[1] for source in sources)
		fulfilled = sum(source.get(item_code, (0.0, 0.0, 0.0))[2] for source in sources)
		credit = min(flt(consumed.get(item_code)), shortage.get(item_code, 0.0))
		supply[item_code] = counted_supply(pending, fulfilled, credit, stock.get(item_code))
	return supply


def _whole_number_uoms(uoms):
	"""Subset of ``uoms`` whose UOM has ``must_be_whole_number`` set.

	One batched ORM read per call. Non-whole UOMs and unknown names are left out.
	"""
	uoms = {uom for uom in uoms if uom}
	if not uoms:
		return set()
	rows = frappe.get_all(
		"UOM",
		filters={"name": ["in", list(uoms)]},
		fields=["name", "must_be_whole_number"],
	)
	return {row["name"] for row in rows if row["must_be_whole_number"]}


def _round_whole_stock_allocation(allocation):
	"""Round one consolidated allocation up to a whole stock qty, in place.

	A whole-number stock UOM cannot take a fractional Material Request qty
	(ERPNext raises UOMMustBeIntegerError), with or without a buffer. The
	rounding goes to the buffer when the row carries one, so the buffer shows
	what the MR qty includes. Otherwise only qty changes and base demand stays
	the collected demand (docs/features/buffer_stock.md).
	"""
	requirement = flt(allocation["qty"])
	rounded = ceil(flt(requirement, 9))
	if flt(allocation.get("buffer_qty")) > 0:
		allocation["buffer_qty"] = flt(allocation["buffer_qty"]) + rounded - requirement
	allocation["qty"] = rounded


def _with_whole_stock_rounded_rows(rows, buffer_pcts):
	"""``with_buffered_rows`` plus the whole-number and issue-multiple rounding
	the Transfer MR generator applies, so the executor's store check sees the
	same qty the Material Request carries. Rows needing neither are left as
	``with_buffered_rows`` returns them.

	The store shortage is rounded once after summing the item's department
	rows, matching the consolidated Transfer MR row.
	"""
	rows = with_buffered_rows(rows, buffer_pcts)
	whole_uoms = _whole_number_uoms({row["stock_uom"] for row in rows})
	by_item = {}
	for row in rows:
		by_item.setdefault(row["item_code"], []).append(row)
	for item_code, item_rows in by_item.items():
		whole = item_rows[0]["stock_uom"] in whole_uoms
		shortage = sum(flt(row["department_shortage"]) for row in item_rows)
		if whole:
			shortage = ceil(flt(shortage, 9))
		total_demand = apply_issue_multiples([{"item_code": item_code, "qty": shortage}])[0]["qty"]
		if not whole and total_demand == shortage:
			continue
		store_shortage = max(0.0, total_demand - flt(item_rows[0].get("store_available")))
		for row in item_rows:
			row["store_shortage"] = store_shortage
	return rows


def apply_issue_multiples(allocations):
	"""Round each transfer request up to its Item.custom_ury_issue_multiple (0 = as is),
	or to whole purchase packs when "Transfer in Purchase UOM" is on."""
	in_packs = transfer_in_purchase_uom()
	for allocation in allocations:
		multiple = flt(frappe.get_cached_value("Item", allocation["item_code"], "custom_ury_issue_multiple"))
		if in_packs:
			factor = _pack(allocation["item_code"])[1]
			multiple = factor if factor != 1 else multiple
		allocation["qty"] = round_up_to_multiple(allocation["qty"], multiple)
	return allocations


def _pack(item_code):
	"""``(purchase UOM, stock units in it)`` of an item; factor 1 when it has none."""
	# Imported here: the Purchase MR module imports this one.
	from ury.ury.api.ury_production_plan_material_request import _purchase_uom_config

	config = _purchase_uom_config(item_code)
	return config["uom"], config["conversion_factor"]


def _set_request_uom(allocation):
	"""The UOM and quantity the request row is written in; ``qty`` stays in stock UOM."""
	uom, factor = _pack(allocation["item_code"]) if transfer_in_purchase_uom() else (None, 1.0)
	if factor == 1:
		uom = allocation["stock_uom"]
	allocation["uom"] = uom
	allocation["conversion_factor"] = factor
	allocation["uom_qty"] = flt(allocation["qty"] / factor, 9)


def _consolidate_allocations_by_item_code(allocations):
	"""Merge allocations that share ``item_code`` by summing ``qty``.

	Readiness already aggregates by ``(department, item_code)``; this is a
	defensive last step so a Transfer Material Request never carries two
	rows for the same raw material (e.g. lemon 0.1 kg from two finished
	goods) instead of one row at the combined quantity.
	"""
	merged = {}
	order = []
	for allocation in allocations:
		item_code = allocation["item_code"]
		existing = merged.get(item_code)
		if existing:
			existing["qty"] = flt(existing["qty"]) + flt(allocation["qty"])
			existing["base_demand_qty"] = flt(existing.get("base_demand_qty")) + flt(allocation.get("base_demand_qty"))
			existing["buffer_qty"] = flt(existing.get("buffer_qty")) + flt(allocation.get("buffer_qty"))
			continue
		merged[item_code] = dict(allocation)
		order.append(item_code)
	return [merged[item_code] for item_code in order]


def _append_mr_items_and_assign_names(plan_doc, allocations, department_warehouse):
	"""Append one ``Material Request Plan Item`` row per allocation onto
	``plan_doc.mr_items``, and write the assigned child row name back onto
	the allocation dict as ``material_request_plan_item``. One save, even
	for several allocations in one call."""
	child_rows = [
		plan_doc.append(
			"mr_items",
			{
				"item_code": allocation["item_code"],
				"warehouse": department_warehouse,
				"material_request_type": MATERIAL_REQUEST_TYPE_TRANSFER,
				"quantity": allocation["uom_qty"],
				"uom": allocation["uom"],
				"conversion_factor": allocation["conversion_factor"],
				"schedule_date": nowdate(),
				"custom_ury_base_demand_qty": flt(allocation.get("base_demand_qty")),
				"custom_ury_buffer_qty": flt(allocation.get("buffer_qty")),
			},
		)
		for allocation in allocations
	]
	# D14: a department plan may already be submitted (Agent 4's module docstring
	# explains why this flag is safe and precedented here).
	plan_doc.flags.ignore_validate_update_after_submit = True
	plan_doc.save(ignore_permissions=True)
	for allocation, child_row in zip(allocations, child_rows):
		allocation["material_request_plan_item"] = child_row.name


def _create_and_submit_transfer_material_request(company, store_warehouse, department_warehouse, production_plan, allocations):
	items = [
		{
			"item_code": allocation["item_code"],
			"qty": allocation["uom_qty"],
			"uom": allocation["uom"],
			"conversion_factor": allocation["conversion_factor"],
			"warehouse": department_warehouse,
			"from_warehouse": store_warehouse,
			"schedule_date": nowdate(),
			"production_plan": production_plan,
			"material_request_plan_item": allocation["material_request_plan_item"],
			"custom_ury_buffer_qty": flt(allocation.get("buffer_qty")),
		}
		for allocation in allocations
	]
	doc = frappe.get_doc(
		{
			"doctype": MATERIAL_REQUEST_DOCTYPE,
			"material_request_type": MATERIAL_REQUEST_TYPE_TRANSFER,
			"company": company,
			"transaction_date": nowdate(),
			"set_from_warehouse": store_warehouse,
			"set_warehouse": department_warehouse,
			"items": items,
		}
	)
	doc.insert(ignore_permissions=True)
	# D15: submitted, never left as a draft.
	doc.submit()
	return doc.name


# --- 2. Store -> Department stock transfer execution --------------------------


def _pending_store_shortages(transfer_mrs, store_warehouse, department):
	"""Shortage blockers for Transfer quantity still to move that Store does not hold."""
	pending = {}
	for row in frappe.get_all(
		"Material Request Item",
		filters={"parent": ["in", transfer_mrs or [""]]},
		fields=["item_code", "stock_uom", "stock_qty", "ordered_qty"],
	):
		item = pending.setdefault(row.item_code, {"qty": 0.0, "stock_uom": row.stock_uom})
		item["qty"] += max(flt(row.stock_qty) - flt(row.ordered_qty), 0.0)
	blockers = []
	for item_code, item in sorted(pending.items()):
		in_store = flt(frappe.db.get_value("Bin", {"item_code": item_code, "warehouse": store_warehouse}, "actual_qty"))
		short = flt(item["qty"] - in_store, 9)
		if short > 0:
			blockers.append(store_shortage_blocker({
				"item_code": item_code, "department": department,
				"store_shortage": short, "stock_uom": item["stock_uom"],
			}))
	return blockers


@frappe.whitelist(methods=["POST"])
def execute_store_to_department_transfer(production_plan):
	"""Move Store stock into ``production_plan``'s Department Warehouse by
	mapping its already-submitted Transfer Material Request(s) to Material
	Transfer Stock Entries.

	Order of operations (see module docstring for the reasoning behind each):

	1. Preflight this department's aggregate Store requirement -- no lock, no
	   write. A shortage here blocks everything below and nothing is created.
	2. Lock exactly the Store Bin rows this department still needs, sorted
	   ascending by ``item_code`` (D9), before any write.
	3. Re-run the full readiness calculation for this department under those
	   locks (D17). A picture that changed since step 1 aborts here, still
	   before any write.
	4. Only now: map every linked, submitted, non-cancelled Transfer Material
	   Request to a Stock Entry via ERPNext's own mapper, insert, submit.

	Returns:

		{
		    "production_plan": "MFG-PP-2026-00001",
		    "stock_entries": ["MAT-STE-2026-00003", ...],
		    "blockers": [...],
		    "locked_bins": [("RICE", "Store WH - U"), ...],   # empty if aborted before locking
		}
	"""
	frappe.has_permission(PRODUCTION_PLAN_DOCTYPE, "read", production_plan, throw=True)
	frappe.has_permission(STOCK_ENTRY_DOCTYPE, "create", throw=True)

	plan_doc = frappe.get_doc(PRODUCTION_PLAN_DOCTYPE, production_plan)
	if plan_doc.docstatus != 1:
		frappe.throw(
			_("{0} must be a submitted Production Plan before Store stock can be transferred into it.").format(production_plan),
			frappe.ValidationError,
		)
	sales_plan = plan_doc.get(PP_SALES_PLAN_FIELD)
	if not sales_plan:
		frappe.throw(
			_("{0} has no linked URY Sales Plan; it is not a department production plan.").format(production_plan),
			frappe.ValidationError,
		)
	department = plan_doc.get(PP_DEPARTMENT_FIELD)

	sales_plan_doc = frappe.get_doc(SALES_PLAN_DOCTYPE, sales_plan)

	store_warehouse = get_store_warehouse(plan_doc.get("company"))
	if not store_warehouse:
		return {
			"production_plan": production_plan,
			"stock_entries": [],
			"blockers": [_store_warehouse_not_configured_blocker()],
			"locked_bins": [],
		}

	# 1. Preflight -- advisory, no lock, no write (D17: never sufficient on
	# its own, but still worth doing first so an already-known shortage never
	# pays for a lock it will not use).
	blockers, rows = _run_readiness(sales_plan_doc, department, store_warehouse, production_plan)
	buffer_pcts = get_item_buffer_percents({row["item_code"] for row in rows})
	rows = _with_whole_stock_rounded_rows(rows, buffer_pcts)
	shortage_rows = [row for row in rows if row["store_shortage"] > 0]
	if shortage_rows:
		return {
			"production_plan": production_plan,
			"stock_entries": [],
			"blockers": blockers + [store_shortage_blocker(row) for row in shortage_rows],
			"locked_bins": [],
		}

	item_codes = sorted({row["item_code"] for row in rows if row["department_shortage"] > 0})
	if not item_codes:
		return {"production_plan": production_plan, "stock_entries": [], "blockers": blockers, "locked_bins": []}

	# 2. Lock, sorted ascending, before any write (D9).
	locked_bins = _lock_store_bins(store_warehouse, item_codes)

	# 3. Revalidate under the locks (D17). A picture that changed since step 1
	# aborts here, still before any write.
	blockers, rows = _run_readiness(sales_plan_doc, department, store_warehouse, production_plan)
	rows = _with_whole_stock_rounded_rows(rows, buffer_pcts)
	shortage_rows = [row for row in rows if row["store_shortage"] > 0]
	if shortage_rows:
		return {
			"production_plan": production_plan,
			"stock_entries": [],
			"blockers": blockers + [store_shortage_blocker(row) for row in shortage_rows],
			"locked_bins": locked_bins,
		}

	# 4. Only now: create anything.
	linked_plans = [production_plan]
	whole_day = is_block_plan(production_plan) and transfer_whole_day()
	if whole_day:
		linked_plans = _department_block_plan_names(production_plan, all_blocks=True)
	transfer_mrs = [mr for plan in linked_plans for mr in _linked_transfer_material_requests(plan)]
	# The day's Transfer moves more than this block needs, so check all of it.
	short = _pending_store_shortages(transfer_mrs, store_warehouse, department) if whole_day else []
	if short:
		return {
			"production_plan": production_plan,
			"stock_entries": [],
			"blockers": blockers + short,
			"locked_bins": locked_bins,
		}
	if not transfer_mrs:
		return {
			"production_plan": production_plan,
			"stock_entries": [],
			"blockers": blockers + [_transfer_material_request_missing_blocker(production_plan)],
			"locked_bins": locked_bins,
		}

	stock_entries = [
		name
		for name in (_execute_transfer_material_request(mr_name) for mr_name in transfer_mrs)
		if name
	]

	return {
		"production_plan": production_plan,
		"stock_entries": stock_entries,
		"blockers": blockers,
		"locked_bins": locked_bins,
	}


def _run_readiness(sales_plan_doc, department, store_warehouse, production_plan=None):
	"""Compile + compute readiness for one department, right now. Returns
	``(blockers, rows)`` -- ``blockers`` is everything the compiler and
	readiness layers reported; ``rows`` is the readiness engine's per-item
	rows for this department (see that module's docstring for their shape).

	Called twice by the executor -- once before locking, once under the
	locks (D17) -- so nothing about this helper may cache anything across
	calls; each call recompiles and re-reads Bin stock fresh."""
	bucket, blockers = _compile_department_bucket(sales_plan_doc, department, production_plan)
	blockers = list(blockers)
	readiness = compute_readiness({department: bucket}, store_warehouse=store_warehouse)
	blockers.extend(readiness["blockers"])
	if production_plan:
		_reserve_earlier_block_stock(sales_plan_doc, department, production_plan, store_warehouse, readiness["rows"])
	return blockers, readiness["rows"]


def _lock_store_bins(store_warehouse, item_codes, on_lock=None):
	"""Lock Store Bin rows for ``item_codes`` in ``(item_code, warehouse)``
	ascending order (D9), in one pass, before any write.

	A Bin row that does not exist is never created just to lock it -- its
	absence is read straight through by the readiness engine's own
	``_bin_actual_qty`` as zero stock, which is what turns it into a shortage
	blocker rather than a phantom row.

	``on_lock`` is an optional callback invoked with each ``(item_code,
	warehouse)`` key immediately before that row is locked -- the sanctioned
	way for a test to record and assert the exact locking sequence without
	reaching into ``frappe.db.sql`` call args.
	"""
	locked = []
	for item_code in sorted(set(item_codes)):
		key = (item_code, store_warehouse)
		if on_lock:
			on_lock(key)
		frappe.db.sql(
			"select name from `tabBin` where item_code=%s and warehouse=%s for update",
			(item_code, store_warehouse),
		)
		locked.append(key)
	return locked


def _linked_transfer_material_requests(production_plan):
	"""Every non-cancelled, submitted Material Transfer Material Request
	holding at least one row linked (via ``production_plan``) to
	``production_plan``, oldest first -- a department can accumulate more
	than one across supplementary requests (D15)."""
	rows = frappe.db.sql(
		"""
		select distinct mr.name as name, mr.creation as creation
		from `tabMaterial Request Item` mri
		inner join `tabMaterial Request` mr on mr.name = mri.parent
		where mri.production_plan = %(production_plan)s
		  and mr.material_request_type = %(material_request_type)s
		  and mr.docstatus = 1
		order by mr.creation asc
		""",
		{"production_plan": production_plan, "material_request_type": MATERIAL_REQUEST_TYPE_TRANSFER},
		as_dict=True,
	)
	return [row["name"] for row in rows]


def _execute_transfer_material_request(material_request):
	"""Map one submitted Transfer Material Request to a Material Transfer
	Stock Entry via ERPNext's own mapper, insert and submit it.

	Returns the new Stock Entry's name, or ``None`` when the mapper hands
	back no rows at all -- every row on this Material Request is already
	fully transferred (``ordered_qty == stock_qty``), so there is nothing
	left to move and nothing is created. This is the "reuse or skip" and
	"retrying never transfers twice" behaviour, entirely native (see module
	docstring)."""
	mapped = erpnext_make_stock_entry(material_request)
	if not mapped or not mapped.get("items"):
		return None
	mapped.insert(ignore_permissions=True)
	mapped.submit()
	return mapped.name


# --- blockers -----------------------------------------------------------------


def _store_warehouse_not_configured_blocker():
	return {
		"type": "store_warehouse_not_configured",
		"message": _(
			"URY Production Settings: Store Warehouse is not configured. Store stock cannot be "
			"read or transferred until it is."
		),
	}


def _transfer_material_request_missing_blocker(production_plan):
	return {
		"type": "transfer_material_request_missing",
		"production_plan": production_plan,
		"message": _(
			"{0} has no submitted Material Transfer Material Request; generate one before Store "
			"stock can be transferred into this department."
		).format(production_plan),
	}
