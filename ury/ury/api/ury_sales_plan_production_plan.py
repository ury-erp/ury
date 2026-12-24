# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Create and read the per-department Production Plans for a Sales Plan.

Revision: PLAN.md "One Production Plan per department" replaces the earlier
one-Production-Plan-per-Sales-Plan design. A Sales Plan now owns zero or more
Production Plans, one per non-empty Production Department, each carrying its
own department, department warehouse and execution state.

Single locked entry point, shared by:

- the manual "Create Production Plans" action (Desk and React Sales Plan UI),
  used when ``enable_auto_production_plan`` is off;
- the automatic creation on the ``Locked for Production`` transition
  (``ury_sales_plan_auto_production_plan.create_production_plans_on_lock``),
  used when the toggle is on.

Source of truth for "which Production Plans belong to this Sales Plan" is the
reverse link ``Production Plan.custom_ury_sales_plan`` (one Sales Plan to many
Production Plans). ``URY Sales Plan.custom_ury_production_plan`` is deprecated
(D11): it held a single pointer, which cannot represent "one of several", and
this module never reads or writes it any more.

Idempotency identity (see PLAN.md "Idempotency identity"):

    Sales Plan + Department + Approval Snapshot Hash

``create_or_get_department_production_plans`` locks the Sales Plan row for
the whole creation loop, so two concurrent callers (a double click, or a
manual click racing the Lock transition) cannot create two Production Plans
for the same department: the second caller blocks on the row lock until the
first's transaction commits, then sees the first's plans through the reverse
link and creates nothing new for any department the first already covered.
"""

import frappe

from ury.ury.api.ury_production_stock_offset import FIELD as STOCK_OFFSET_FIELD
from ury.ury.api.ury_production_stock_offset import encode as encode_offsets
from ury.ury.api.ury_production_stock_offset import frozen_offsets, measure_offsets
from frappe import _
from frappe.utils import flt, now_datetime, nowdate

from ury.ury.api.ury_production_blocks import (
	decode_snapshot,
	expand_bundle_rows,
	get_block_shares_for_items,
	get_department_blocks,
)
from ury.ury.api.ury_production_plan_quantities import (
	derive_plan_quantities,
	get_warehouse_stock,
	is_pure_sub_assembly,
	target_key,
)
from ury.ury.api.ury_production_target_compiler import compile_production_targets

SALES_PLAN = "URY Sales Plan"
PRODUCTION_PLAN = "Production Plan"

PP_SALES_PLAN_FIELD = "custom_ury_sales_plan"
PP_HASH_FIELD = "custom_ury_snapshot_hash"
PP_DEPARTMENT_FIELD = "custom_ury_department"
PP_DEPARTMENT_WAREHOUSE_FIELD = "custom_ury_department_warehouse"
PP_STATE_FIELD = "custom_ury_production_state"
#: Production Plan Item (child) field, not Production Plan (parent) --
#: advisory marker only, written for a MADE_TO_ORDER row's own target.
#: ury_work_order_hooks is the actual server-side guard; see its module
#: docstring.
PP_ITEM_NO_WORK_ORDER_FIELD = "custom_ury_no_work_order"
#: Production Plan Item (child) batch sizing breakdown, written only for a
#: target sized by Pre-Produced batch rules (see compiler ``sizing``).
PP_SUGGESTED_QTY_FIELD = "custom_ury_suggested_qty"
PP_BLOCK_DEMAND_FIELD = "custom_ury_block_demand"
PP_CARRIED_SHORTFALL_FIELD = "custom_ury_carried_shortfall"
PP_USABLE_STOCK_FIELD = "custom_ury_usable_stock"
PP_NET_QTY_FIELD = "custom_ury_net_qty"
PP_ROUNDED_QTY_FIELD = "custom_ury_rounded_qty"
PP_MINIMUM_APPLIED_FIELD = "custom_ury_minimum_applied"
#: Set on a block department's plan only: the URY Production Block it covers.
PP_BLOCK_FIELD = "custom_ury_production_block"
#: Set on the first block's plan only (WP8 refreshes the later blocks at release).
PP_BLOCK_REFRESHED_FIELD = "custom_ury_block_refreshed_at"

#: Only "Locked for Production" carries live department Production Plans
#: (D14) -- creation moved off the "Approved" transition, so an Approved plan
#: never has any.
ELIGIBLE_STATUSES = ("Locked for Production",)

#: Initial state for every freshly-created department plan. The readiness
#: engine (a later agent) is what actually decides "Awaiting Materials" vs
#: "Ready for Production" once stock is checked; this is just the safe,
#: not-yet-evaluated starting point.
STATE_AWAITING_MATERIALS = "Awaiting Materials"

#: Fields copied from a compiled target (see
#: ury_production_target_compiler.compile_production_targets) onto a
#: Production Plan Item row. ``include_exploded_items`` is set to 0
#: unconditionally below, never copied from a target -- D2.
_PRODUCTION_PLAN_ITEM_FIELDS = ("item_code", "bom_no", "stock_uom", "warehouse")


def get_live_production_plans(sales_plan):
	"""Every non-cancelled Production Plan created from ``sales_plan``.

	One row per department without blocks, one per (department, block) for a
	block department. This can legitimately return more than one row for the
	same key if the Sales Plan was returned to Draft and re-approved/re-locked
	with a changed snapshot -- each (department, block, snapshot hash) is its
	own identity (see module docstring), so an older generation's plan is not
	implicitly superseded. Newest first.
	"""
	return frappe.get_all(
		PRODUCTION_PLAN,
		filters={PP_SALES_PLAN_FIELD: sales_plan, "docstatus": ["<", 2]},
		fields=[
			"name", "docstatus", "status", PP_DEPARTMENT_FIELD, PP_HASH_FIELD, PP_STATE_FIELD, PP_BLOCK_FIELD,
		],
		order_by="creation desc",
	)


def get_department_production_plan(sales_plan, department):
	"""The newest non-cancelled Production Plan for ``(sales_plan, department)``,
	or ``None``."""
	rows = frappe.get_all(
		PRODUCTION_PLAN,
		filters={
			PP_SALES_PLAN_FIELD: sales_plan,
			PP_DEPARTMENT_FIELD: department,
			"docstatus": ["<", 2],
		},
		fields=["name", "docstatus", "status", PP_DEPARTMENT_FIELD, PP_HASH_FIELD, PP_STATE_FIELD],
		order_by="creation desc",
		limit=1,
	)
	return rows[0] if rows else None


def _target_to_production_plan_item(target, plan_date, planned_qty=None):
	row = {field: target.get(field) for field in _PRODUCTION_PLAN_ITEM_FIELDS}
	row["planned_qty"] = target.get("required_qty") if planned_qty is None else planned_qty
	row["planned_start_date"] = plan_date
	row["description"] = None
	row[PP_DEPARTMENT_FIELD] = target.get("department")
	# D2 / the wiring point Agent 2 flagged: without this, ERPNext explodes
	# every pre-produced sub-assembly in the vector into raw materials, and
	# the whole selective-explosion design (component_vector already IS the
	# exploded, selective vector -- see the compiler's docstring) fails
	# silently.
	row["include_exploded_items"] = 0
	# A MADE_TO_ORDER row's own target (see the target compiler's
	# "MADE_TO_ORDER items" section): a real po_items row exists so ERPNext's
	# mandatory po_items constraint is satisfied, but this row must never get
	# a Work Order. Setting the flag here is advisory only, matching the
	# executor's own skip -- ury_work_order_hooks is what actually refuses a
	# Work Order for it, server side, regardless of who tries to create one.
	row[PP_ITEM_NO_WORK_ORDER_FIELD] = 1 if target.get("skip_work_order") else 0
	sizing = target.get("sizing")
	if sizing:
		row[PP_SUGGESTED_QTY_FIELD] = sizing["final_qty"]
		row[PP_BLOCK_DEMAND_FIELD] = sizing["demand"]
		row[PP_CARRIED_SHORTFALL_FIELD] = sizing["carried_shortfall"]
		row[PP_USABLE_STOCK_FIELD] = sizing["usable_stock"]
		row[PP_NET_QTY_FIELD] = sizing["net_qty"]
		row[PP_ROUNDED_QTY_FIELD] = sizing["rounded_qty"]
		row[PP_MINIMUM_APPLIED_FIELD] = 1 if sizing["minimum_applied"] else 0
	return row


def _creation_quantities(targets, warehouse):
	"""Planned quantity per target at creation: direct targets keep their
	compiled ``required_qty``; a pure sub-assembly is its parents' demand minus
	the stock already in the department warehouse."""
	stock = {}
	if any(is_pure_sub_assembly(target) for target in targets):
		stock = get_warehouse_stock(warehouse, [target.get("item_code") for target in targets])
	return derive_plan_quantities(targets, {}, stock)


def _build_department_plan_dict(sales_plan_doc, department, bucket, snapshot_hash):
	warehouse = bucket.get("warehouse")
	plan_date = sales_plan_doc.get("plan_date")
	targets = bucket.get("targets") or []
	quantities = _creation_quantities(targets, warehouse)
	# A pure sub-assembly that stock already covers gets no row: ERPNext needs
	# planned_qty > 0 (see ury_production_plan_quantities).
	po_items = [
		_target_to_production_plan_item(target, plan_date, quantities[target_key(target)])
		for target in targets
		if quantities[target_key(target)] > 0
	]
	return {
		"doctype": PRODUCTION_PLAN,
		"company": sales_plan_doc.get("company"),
		"posting_date": nowdate(),
		PP_DEPARTMENT_FIELD: department,
		PP_DEPARTMENT_WAREHOUSE_FIELD: warehouse,
		PP_SALES_PLAN_FIELD: sales_plan_doc.name,
		PP_HASH_FIELD: snapshot_hash,
		PP_STATE_FIELD: STATE_AWAITING_MATERIALS,
		"po_items": po_items,
	}


def create_or_get_department_production_plans(sales_plan_doc, submit=False):
	"""Create (or return) one Production Plan per non-empty department.

	Returns:

		{
		    "sales_plan": "SP-2026-00001",
		    "production_plans": [
		        {
		            "department": "Main Kitchen",
		            "production_plan": "MFG-PP-2026-00001",
		            "state": "Awaiting Materials",
		            "created": True,
		        },
		        ...
		    ],
		    "blockers": [...],   # see compile_production_targets; never blocks
		                          # OTHER departments, reported for visibility only
		}

	Takes a row lock on the Sales Plan (``FOR UPDATE``, not ``get_doc`` which
	is cached) for the whole loop below, so concurrent callers serialise: the
	second sees every department the first created, through the reverse
	link, once the first's transaction commits. Never commits itself -- the
	caller's own request transaction holds the lock and persists the insert.

	A department with URY Production Blocks gets one Draft plan per block (see
	``_create_block_plans``), never submitted here: the block's release gate
	decides when it runs. Its plan sizes only the block's share of each
	Pre-Produced item; the other items live in the first block's plan. Such a
	result row also carries ``production_block``. Its Purchase requests are
	raised at lock, Drafts included, so the whole day is covered (see
	``_generate_material_requests``).

	Idempotent per department on ``(sales_plan, department, snapshot hash)``
	(per ``(department, block)`` for a block department): a live plan that
	already carries the Sales Plan's current ``approval_snapshot_hash`` is left
	alone and reported with ``created: False``. A department with no compiled targets and no
	EXTERNAL_RECEIPT demand at all (nothing to produce, receive or buy for
	it) gets no plan. A MADE_TO_ORDER item is itself a target now (see the
	target compiler's "MADE_TO_ORDER items" section), so a department whose
	only content is MADE_TO_ORDER rows still gets a plan, with a real
	po_items row for each -- never left empty, which ERPNext's own
	Production Plan doctype would refuse to insert at all (``po_items`` is a
	mandatory child table).
	"""
	# Read a real column with FOR UPDATE (not get_doc, which is cached).
	frappe.db.get_value(SALES_PLAN, sales_plan_doc.name, "name", for_update=True)

	snapshot = sales_plan_doc.get("approval_snapshot")
	if not snapshot:
		frappe.throw(
			_("{0} has no frozen approval snapshot; it must be Approved before Production Plans can be created.").format(
				sales_plan_doc.name
			),
			frappe.ValidationError,
		)

	branch = sales_plan_doc.get("branch")
	company = sales_plan_doc.get("company")
	snapshot_hash = sales_plan_doc.get("approval_snapshot_hash")

	# Pre-Produced: usable prepared stock is measured now, at Production Plan
	# creation, subtracted before Minimum Production Qty rounding, and frozen
	# on each plan so later compiles reuse it (track
	# sa-batch-production-release-1). Plans already created for this snapshot
	# keep the quantities they froze.
	discovered, _discovery_blockers = compile_production_targets(snapshot, branch, company)
	stock_offsets = measure_offsets(discovered, company)
	stock_offsets.update(frozen_offsets(sales_plan_doc.name, snapshot_hash))
	departments, blockers = compile_production_targets(snapshot, branch, company, stock_offsets=stock_offsets)
	existing_by_key = {
		(row[PP_DEPARTMENT_FIELD], row.get(PP_BLOCK_FIELD) or None): row
		for row in get_live_production_plans(sales_plan_doc.name)
	}

	results = []
	for department, bucket in departments.items():
		blocks = get_department_blocks(department)
		if blocks:
			results.extend(
				_create_block_plans(
					sales_plan_doc,
					department,
					blocks,
					expand_bundle_rows(snapshot, branch, company),
					snapshot_hash,
					existing_by_key,
				)
			)
			continue

		if not (bucket.get("targets") or bucket.get("external_receipt_targets")):
			# Genuinely empty -- nothing to produce, receive or buy for this
			# department.
			continue

		existing = existing_by_key.get((department, None))
		if existing and existing.get(PP_HASH_FIELD) == snapshot_hash:
			results.append({
				"department": department,
				"production_plan": existing["name"],
				"state": existing.get(PP_STATE_FIELD),
				"created": False,
				"docstatus": existing.get("docstatus"),
			})
			continue

		plan_dict = _build_department_plan_dict(sales_plan_doc, department, bucket, snapshot_hash)
		plan_dict[STOCK_OFFSET_FIELD] = encode_offsets(stock_offsets, warehouse=bucket.get("warehouse"))
		doc = frappe.get_doc(plan_dict)
		doc.insert()
		if submit:
			# Requests are generated once for the whole batch below, not per
			# plan by the on_submit hook.
			doc.flags.ury_defer_material_requests = True
			doc.submit()
		results.append({
			"department": department,
			"production_plan": doc.name,
			"state": doc.get(PP_STATE_FIELD),
			"created": True,
			"docstatus": 1 if submit else 0,
		})

	from ury.ury.api.ury_production_settings import transfer_whole_day

	# A Draft plan's quantities may still be edited (Chef UI), so its
	# requests are generated when it is submitted (on_submit_generate_material_requests).
	submitted_results = [row for row in results if int(row.get("docstatus") or 0) == 1]
	# Block plans are Drafts, yet their Purchase must cover the whole day now.
	# Only submitted rows get Transfers, unless the Production Stock Transfer
	# Rule raises the block Drafts' Transfer together with the Purchase.
	has_block_results = any(row.get("production_block") for row in results)
	if submitted_results or has_block_results:
		transfers_for = submitted_results
		if transfer_whole_day():
			transfers_for = submitted_results + [
				row for row in results if row.get("production_block") and not int(row.get("docstatus") or 0)
			]
		material_requests = _generate_material_requests(sales_plan_doc.name, transfers_for)
	else:
		material_requests = {"purchases": [], "transfers": [], "errors": []}

	return {
		"sales_plan": sales_plan_doc.name,
		"production_plans": results,
		"blockers": blockers,
		"material_requests": material_requests,
	}


def _create_block_plans(sales_plan_doc, department, blocks, snapshot, snapshot_hash, existing_by_key):
	"""Draft plans for one block department: one per block that has demand.

	Each block's plan is compiled from its own slice of the snapshot, so its
	quantities are that block's share only. Pre-Produced parts that belong to
	another department are not sized here; that department's own plan covers
	them. Block plans are never submitted: the release gate decides when a
	block runs.
	"""
	snapshot = decode_snapshot(snapshot)
	pre, other = _split_department_rows(snapshot, department)
	shares = get_block_shares_for_items(
		sales_plan_doc.get("branch"),
		department,
		[row.get("item_code") for row in pre],
		sales_plan_doc.get("plan_date"),
		sales_plan_doc.get("company"),
	)

	whole_qty = _whole_number_block_qty(pre, shares, [block["name"] for block in blocks])

	results = []
	for index, block in enumerate(blocks):
		# Non-batch rows live only in the first block's plan, so the MTO Work
		# Order link finds exactly one plan row.
		block_rows = _block_rows(pre, other if index == 0 else [], shares, block["name"], whole_qty)
		if not block_rows:
			continue

		# Checked before compiling: a live plan for this snapshot is reused as is,
		# and its frozen stock offsets must not be re-measured.
		existing = existing_by_key.get((department, block["name"]))
		if existing and existing.get(PP_HASH_FIELD) == snapshot_hash:
			results.append(_block_plan_result(
				department, block, existing["name"], existing.get(PP_STATE_FIELD), existing.get("docstatus"), False,
			))
			continue

		doc = _insert_block_plan(sales_plan_doc, department, block, block_rows, snapshot, snapshot_hash, index == 0)
		if doc:
			results.append(_block_plan_result(department, block, doc.name, doc.get(PP_STATE_FIELD), 0, True))
	return results


def _insert_block_plan(sales_plan_doc, department, block, block_rows, snapshot, snapshot_hash, first):
	"""Compile one block's slice and insert it as a Draft; None when nothing is left to produce."""
	branch = sales_plan_doc.get("branch")
	company = sales_plan_doc.get("company")
	block_snapshot = dict(snapshot, items=block_rows)

	# Only the first block measures usable stock now. Later blocks are indicative
	# until their release refresh (WP8) measures them.
	offsets = {}
	if first:
		discovered, _blockers = compile_production_targets(block_snapshot, branch, company)
		offsets = measure_offsets(discovered, company)
	departments, _blockers = compile_production_targets(
		block_snapshot, branch, company, stock_offsets=offsets
	)
	bucket = departments.get(department) or {}
	if not (bucket.get("targets") or bucket.get("external_receipt_targets")):
		return None

	plan_dict = _build_department_plan_dict(sales_plan_doc, department, bucket, snapshot_hash)
	plan_dict.update({
		PP_BLOCK_FIELD: block["name"],
		STOCK_OFFSET_FIELD: encode_offsets(offsets, warehouse=bucket.get("warehouse")),
		PP_BLOCK_REFRESHED_FIELD: now_datetime() if first else None,
	})
	doc = frappe.get_doc(plan_dict)
	doc.insert()
	return doc


def _block_plan_result(department, block, name, state, docstatus, created):
	return {
		"department": department,
		"production_block": block["name"],
		"production_plan": name,
		"state": state,
		"created": created,
		"docstatus": int(docstatus or 0),
	}


def _split_department_rows(snapshot, department):
	"""(Pre-Produced rows, other rows) of one department with a positive quantity."""
	rows = [
		row for row in snapshot.get("items") or []
		if row.get("department") == department and flt(row.get("qty")) > 0
	]
	pre = [row for row in rows if row.get("production_policy") == "PRE_PRODUCED"]
	other = [row for row in rows if row.get("production_policy") != "PRE_PRODUCED"]
	return pre, other


def _whole_number_block_qty(pre, shares, block_names):
	"""{(item_code, block): whole qty} for whole-number items split over blocks.

	This is the one point where every block's unrounded demand for an item is
	known (day qty x share), so the split keeps the day total: each block is
	ceiled, then the excess comes off the last block with qty. The compiler's
	own ceil then finds a whole number and changes nothing. Batch-size and
	minimum rules still run after this; if they raise a block, the batch rule
	wins. The result is stored as the block's demand, so a later refresh of one
	block reads the already-split quantity and needs no sibling blocks.
	"""
	from ury.ury.api.ury_batch_calc import split_whole_number_nets

	result = {}
	for row in pre:
		item_code = row.get("item_code")
		item_shares = shares.get(item_code) or []
		if len(item_shares) < 2 or not _is_whole_number_item(item_code):
			continue
		nets = [flt(row.get("qty")) * _share_of(item_shares, name) for name in block_names]
		for name, qty in zip(block_names, split_whole_number_nets(nets)):
			result[(item_code, name)] = qty
	return result


def _is_whole_number_item(item_code):
	stock_uom = frappe.db.get_value("Item", item_code, "stock_uom")
	return bool(stock_uom and frappe.db.get_value("UOM", stock_uom, "must_be_whole_number"))


def _block_rows(pre, other, shares, block_name, whole_qty=None):
	"""This block's share of each Pre-Produced row, then ``other`` unchanged.

	Shares come from get_block_shares_for_items. A whole-number item takes its
	quantity from ``whole_qty`` (day total kept). A slice of 1e-9 or less is
	dropped, so no zero-quantity row reaches the compiler.
	"""
	whole_qty = whole_qty or {}
	rows = []
	for row in pre:
		share = _share_of(shares.get(row.get("item_code")) or [], block_name)
		qty = whole_qty.get((row.get("item_code"), block_name), flt(row.get("qty")) * share)
		if qty > 1e-9:
			rows.append(dict(row, qty=qty))
	return rows + list(other)


def _share_of(item_shares, block_name):
	return next((flt(entry["share"]) for entry in item_shares if entry["block"] == block_name), 0.0)


def _generate_material_requests(sales_plan, transfers_for):
	"""Raise the Purchase and Transfer requests for the plans just created.

	``transfers_for`` lists the plan rows that get a Transfer request. Purchase
	always runs once for the Sales Plan, so an empty list means Purchase only.

	Without this the workflow has no procurement step at all: plans exist,
	nothing requests materials, and Prepare Production later finds no
	submitted Transfer request to map, so it transfers nothing and reports no
	blocker while doing it.

	Generation belongs here rather than inside Prepare Production because the
	manager is meant to review these requests and finish procurement *before*
	reaching for the production button, not after being turned away by it.

	Both generators are idempotent (D15): a repeat call nets the current
	picture against what is already requested and creates only the delta, so
	running this on every creation call cannot pile up duplicates.

	Failures here never abort plan creation. The plans are already correct and
	useful on their own, and a request can be regenerated; losing the lock
	transition over a procurement hiccup would be a worse trade. Anything that
	goes wrong is returned to the caller and logged.
	"""
	from ury.ury.api.ury_production_plan_material_request import (
		generate_purchase_material_request_for_sales_plan,
	)
	from ury.ury.api.ury_production_transfer import (
		generate_transfer_material_request_for_production_plan,
	)

	from ury.ury.api.ury_production_settings import (
		PURCHASE_WAREHOUSE_DEPARTMENT,
		auto_supplier_wise_purchase_order_enabled,
		purchase_request_warehouse_mode,
	)

	generated = {"purchases": [], "transfers": [], "errors": []}

	def run_transfers():
		for row in transfers_for:
			try:
				transfer = generate_transfer_material_request_for_production_plan(row["production_plan"])
			except Exception as exc:
				frappe.log_error(
					title="URY transfer Material Request generation failed",
					message=frappe.get_traceback(),
				)
				generated["errors"].append(
					{"department": row["department"], "type": "transfer", "message": str(exc)}
				)
				continue
			if transfer.get("material_request"):
				generated["transfers"].append(
					{"department": row["department"], "material_request": transfer["material_request"]}
				)

	def run_purchase():
		try:
			purchase = generate_purchase_material_request_for_sales_plan(sales_plan)
		except Exception as exc:
			frappe.log_error(
				title="URY purchase Material Request generation failed",
				message=frappe.get_traceback(),
			)
			generated["errors"].append({"type": "purchase", "message": str(exc)})
		else:
			generated["purchases"] = list(purchase.get("material_requests") or [])

	# Department-warehouse purchasing: Transfer nets against the Purchase rows
	# received straight into the department, so Purchase must run first.
	if purchase_request_warehouse_mode() == PURCHASE_WAREHOUSE_DEPARTMENT:
		run_purchase()
		run_transfers()
	else:
		run_transfers()
		run_purchase()

	# Supplier-wise draft Purchase Orders run in a background job; the job
	# rescans every Purchase MR of the Sales Plan, so it is safe to queue on
	# each call (deduplicated per Sales Plan).
	if auto_supplier_wise_purchase_order_enabled():
		from ury.ury.api.ury_supplier_purchase_order import enqueue_supplier_purchase_orders

		generated["purchase_orders_queued"] = bool(enqueue_supplier_purchase_orders(sales_plan))

	return generated


@frappe.whitelist()
def get_production_plan_states(sales_plan):
	"""Drive the Sales Plan UI's per-department Production Plan panel.

	Read-only. Response shape:

		{
		    "sales_plan": "SP-2026-00001",
		    "status": "Locked for Production",
		    "eligible": True,          # can plans exist/be created for this status
		    "can_create": True,        # current user's create permission
		    "production_plans": [
		        {
		            "department": "Main Kitchen",
		            "name": "MFG-PP-2026-00001",
		            "docstatus": 1,
		            "status": "Not Started",
		            "production_state": "Awaiting Materials",
		            "link_state": "live",   # "live" | "stale"
		            "can_open": True,
		        },
		        ...
		    ],
		}

	``link_state`` is "stale" when the plan's own ``custom_ury_snapshot_hash``
	no longer matches the Sales Plan's current ``approval_snapshot_hash`` --
	i.e. the Sales Plan changed (and was re-locked, or is pending re-lock)
	since that department's plan was created. This is D12's ``link_state``
	axis; ``production_state`` is D12's separate ``execution_state`` axis,
	read verbatim off each plan and never merged with ``link_state``.
	``status`` is ERPNext's own Production Plan status (auto-updated as
	Material Requests / Work Orders / Stock Entries progress).
	"""
	frappe.has_permission(SALES_PLAN, "read", sales_plan, throw=True)
	doc = frappe.get_doc(SALES_PLAN, sales_plan)
	can_create = frappe.has_permission(PRODUCTION_PLAN, "create")
	eligible = doc.get("status") in ELIGIBLE_STATUSES

	plans = []
	for row in get_live_production_plans(sales_plan):
		stale = bool(row.get(PP_HASH_FIELD)) and row.get(PP_HASH_FIELD) != doc.get("approval_snapshot_hash")
		plans.append({
			"department": row.get(PP_DEPARTMENT_FIELD),
			"name": row["name"],
			"docstatus": row["docstatus"],
			"status": row.get("status"),
			"production_state": row.get(PP_STATE_FIELD),
			"link_state": "stale" if stale else "live",
			"can_open": frappe.has_permission(PRODUCTION_PLAN, "read", row["name"]),
		})

	return {
		"sales_plan": sales_plan,
		"status": doc.get("status"),
		"eligible": eligible,
		"can_create": can_create,
		"production_plans": plans,
	}


@frappe.whitelist(methods=["POST"])
def create_department_production_plans(sales_plan):
	"""Manual "Create Production Plans" action for the Sales Plan UI.

	Only usable once the Sales Plan is ``Locked for Production`` (D14 -- the
	same transition that drives the automatic path when
	``enable_auto_production_plan`` is on). Calls the same locked, idempotent
	``create_or_get_department_production_plans`` the automatic path calls,
	with ``submit=False``: each department plan is created as a Draft so its
	quantities can be reviewed and edited (Chef UI) before it is submitted.
	Material Requests are generated on submit (``on_submit_generate_material_requests``).
	The automatic path on Lock still submits immediately. Idempotent: never
	double-creates for a department that already has a live current plan.

	Returns the same shape as ``create_or_get_department_production_plans``
	-- see its docstring.
	"""
	frappe.has_permission(SALES_PLAN, "read", sales_plan, throw=True)
	frappe.has_permission(PRODUCTION_PLAN, "create", throw=True)
	doc = frappe.get_doc(SALES_PLAN, sales_plan)
	if doc.get("status") not in ELIGIBLE_STATUSES:
		frappe.throw(_("{0} must be Locked for Production before Production Plans can be created.").format(sales_plan))
	return create_or_get_department_production_plans(doc, submit=False)


def on_submit_generate_material_requests(doc, method=None):
	"""``Production Plan`` ``on_submit`` hook.

	A department plan created as a Draft gets its Transfer and Purchase
	Material Requests here, from its (possibly edited) quantities, whether it
	is submitted from the Chef UI, the Sales Plan page or Desk. Plans
	submitted by ``create_or_get_department_production_plans`` itself set
	``flags.ury_defer_material_requests`` because that function generates the
	requests for the whole batch. Both generators are idempotent, so a repeat
	never duplicates.
	"""
	if not doc.get(PP_SALES_PLAN_FIELD) or doc.flags.get("ury_defer_material_requests"):
		return
	_generate_material_requests(
		doc.get(PP_SALES_PLAN_FIELD),
		[{"department": doc.get(PP_DEPARTMENT_FIELD), "production_plan": doc.name}],
	)


@frappe.whitelist()
def open_department_production_plan(sales_plan, department):
	"""Look up the live Production Plan for one department, for the UI's
	per-department "Open" link. Never creates -- use
	``create_department_production_plans`` first.

	Returns ``{"name": ..., "docstatus": ..., "department": ...}``. Throws if
	no live plan exists for that department.
	"""
	frappe.has_permission(SALES_PLAN, "read", sales_plan, throw=True)
	plan = get_department_production_plan(sales_plan, department)
	if not plan:
		frappe.throw(_("No Production Plan found for {0} / {1}.").format(sales_plan, department))
	frappe.has_permission(PRODUCTION_PLAN, "read", plan["name"], throw=True)
	return {"name": plan["name"], "docstatus": plan["docstatus"], "department": department}
