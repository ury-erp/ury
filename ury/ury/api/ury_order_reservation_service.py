"""Server-authoritative reservation reconciliation for POS order acceptance.

This module IS wired into ``sync_order`` (see ``ury/ury/doctype/ury_order/
ury_order.py::sync_order``, which calls ``reconcile_order_reservations``
directly). It provides the reservation reconciliation primitive, keeps line/
context isolation in the reservation layer, and (as of D1) re-checks each
line against ``ury_availability.get_item_availability`` before committing an
increased reservation, so order acceptance cannot reserve stock for an item
the display-layer availability engine would refuse to sell.
"""

from collections import defaultdict
import json

import frappe
from frappe import _
from frappe.utils import flt

from ury.ury.api.ury_availability import _resolve_production_config, get_item_availability
from ury.ury.api.ury_kot_notification import create_system_notification, get_users_with_role
from ury.ury.api.ury_reservation_service import (
	ALWAYS_AVAILABLE,
	FULFILLED,
	POLICY_BUNDLE,
	POLICY_MADE_TO_ORDER,
	RESERVED,
	create_reservation,
	release_reservation,
	reservation_batch,
	resolve_components_for_reservation,
)
from ury.ury.api.ury_production_context import production_context_memo
from ury.ury.api.ury_recipe_cache import get_bom_vectors
from ury.ury.api.ury_sales_plan_commit import resolve_plan_enforcement_mode


RESERVATION_DOCTYPE = "URY Stock Reservation"

# Reason code that PLAN_EXHAUSTED enforcement-mode branching applies to.
# NO_ACTIVE_PLAN and every other rejection reason is unaffected -- enforcement
# mode only changes behaviour for an item whose plan exists but is exhausted.
PLAN_EXHAUSTED_REASON = "PLAN_EXHAUSTED"

# Branch-scoped roles notified in Alert enforcement mode, mirroring the
# manager-role handling used elsewhere for branch alerts (see
# `ury_kot_item_execution_service.py`, `test_ury_fulfilment_posting_service.py`).
PLAN_ALERT_ROLES = ("Production Manager", "URY Manager")

LINE_REF_FIELDS = (
	"reservation_line_key",
	"reservation_line_ref",
	"line_ref",
	"pos_line_ref",
	"pos_line_id",
	"unique_id",
	"uniqueId",
	"name",
)
CONTEXT_FIELDS = (
	"comment",
	"comments",
	"custom_course",
	"course",
	"rate",
	"price_list_rate",
	"warehouse",
	"production_unit",
	"department",
	"production_configuration",
	"production_policy",
)


def _item_code(row):
	return row.get("item_code") or row.get("item")


def _line_ref(row):
	for fieldname in LINE_REF_FIELDS:
		value = row.get(fieldname)
		if value:
			return str(value)
	return None


def _line_context(row):
	context = {}
	for fieldname in CONTEXT_FIELDS:
		value = row.get(fieldname)
		if value not in (None, ""):
			context[fieldname] = value
	return context


def _line_key(item_code, row, occurrence):
	explicit_ref = _line_ref(row)
	if explicit_ref:
		return "ref:{0}:{1}".format(item_code, explicit_ref)

	context = _line_context(row)
	if context:
		context_token = json.dumps(context, sort_keys=True, default=str)
		return "ctx:{0}:{1}:{2}".format(item_code, context_token, occurrence)

	return "pos:{0}:{1}".format(item_code, occurrence)


def _line_quantities(rows):
	"""Return line-keyed quantities without collapsing distinct same-item rows."""
	seen = defaultdict(int)
	result = {}
	for row in rows or []:
		item_code = _item_code(row)
		if not item_code:
			continue
		base_context = _line_ref(row) or json.dumps(_line_context(row), sort_keys=True, default=str)
		occurrence_base = "{0}:{1}".format(item_code, base_context)
		seen[occurrence_base] += 1
		key = _line_key(item_code, row, seen[occurrence_base])
		result[key] = {
			"item_code": item_code,
			"qty": result.get(key, {}).get("qty", 0) + flt(row.get("qty")),
			"source_context": _line_context(row),
			"source_line_ref": _line_ref(row),
		}
	return result


def _warehouse_for_context(context):
	"""Reservation warehouse for `context` (as returned by
	`resolve_production_context` below).

	The department-warehouse fallback here used to be the only place a
	PRE_PRODUCED context reliably resolved to the department warehouse --
	before D13, the canonical resolver
	(`ury_production_context.resolve_production_context`) put PRE_PRODUCED's
	`warehouse` on `direct_retail_warehouse`, which was blank on every
	active PRE_PRODUCED configuration measured, so this fallback (silently)
	carried the real weight of pointing reservation at the department
	warehouse while `ury_availability`'s stock projection still read the
	(blank) `direct_retail_warehouse` and reported `NOT_PRODUCED` -- the two
	paths already disagreed. D13 fixes the canonical resolver itself, so
	`context.get("warehouse")` is now already the department warehouse for
	PRE_PRODUCED (and already the production-unit/department fallback for
	MADE_TO_ORDER); the department lookup below is therefore redundant in
	the common case and kept only as a defensive fallback for a context
	whose `warehouse` came back empty (e.g. a DIRECT_RETAIL configuration
	with no `direct_retail_warehouse` set) -- one rule (the canonical
	resolver), reasserted here rather than re-implemented.
	"""
	warehouse = context.get("warehouse")
	if not warehouse and context.get("department"):
		warehouse = frappe.db.get_value(
			"URY Production Department", context.get("department"), "department_warehouse"
		)
	return warehouse


def resolve_production_context(item_code, branch, company):
	"""Resolve the existing production configuration shape for reservation use.

	Not a second resolution implementation: it delegates straight to
	`ury_availability._resolve_production_config`, which itself wraps the
	single canonical resolver, `ury_production_context.resolve_production_context`.
	This name is kept (rather than importing the canonical resolver directly
	under its own name) only because `ury_order.py` imports it from this
	module by this name; the resolution rule itself lives in exactly one
	place.
	"""
	context = _resolve_production_config(item_code, branch, company)
	if not context:
		return None
	return context


def _audit_frozen_context(row):
	audit_log = row.get("audit_log")
	if not audit_log:
		return {}
	try:
		entries = json.loads(audit_log)
	except (TypeError, ValueError):
		return {}

	for entry in reversed(entries or []):
		frozen_context = entry.get("frozen_context")
		if frozen_context:
			return frozen_context
	return {}


def _active_groups(order_ref, item_code, reservation_line_key=None):
	rows = frappe.get_all(
		RESERVATION_DOCTYPE,
		filters={
			"order_ref": order_ref,
			"top_level_item": item_code,
			"status": RESERVED,
		},
		fields=["name", "reservation_group", "audit_log"],
		order_by="creation desc",
	)

	groups = []
	for row in rows:
		group = row.get("reservation_group")
		if not group:
			continue
		if reservation_line_key:
			frozen_context = _audit_frozen_context(row)
			if frozen_context.get("reservation_line_key") != reservation_line_key:
				continue
		groups.append(group)
	return list(dict.fromkeys(groups))


def _notify_plan_exceeded(item_code, branch, company, department):
	"""Fire an Alert-mode desk notification when a plan-exceeded order is allowed through.

	Reuses `ury_kot_notification.create_system_notification`'s existing
	5-minute per-(user, subject) dedupe, so a burst of orders against an
	already-exhausted plan does not spam recipients -- a single subject
	string per item/branch keeps the dedupe key stable across calls.
	"""
	subject = _("Sales Plan exceeded: {0} at {1}").format(item_code, branch)
	message = _(
		"Item {0} has exceeded its Sales Plan committed quantity at branch {1} "
		"(department {2}). The order was still accepted because the plan's "
		"enforcement mode is Alert."
	).format(item_code, branch, department or "-")

	seen_users = set()
	for role in PLAN_ALERT_ROLES:
		for user in get_users_with_role(role, branch=branch):
			if user.name in seen_users:
				continue
			seen_users.add(user.name)
			create_system_notification(message, user.name, subject)


def _check_line_availability(item_code, branch, company, context):
	"""Return an availability-rejection dict for `item_code`, or None if sellable.

	Pure read-only check -- callers use this to pre-flight a whole batch of
	lines before any reservation side effect (release/create) begins, so a
	single unavailable line does not leave earlier lines partially reconciled
	when the overall sync is aborted (B-4).

	A `PLAN_EXHAUSTED` rejection is branched on the owning Sales Plan's
	`enforcement_mode` (Hard/Soft/Alert -- see `URY Sales Plan.enforcement_mode`):
	Hard keeps today's behaviour (rejection, causing the caller to
	`frappe.throw`); Soft and Alert both let the line through (over-plan
	status is then simply computable from `committed_qty + fulfilled_qty > qty`
	on the plan-item row -- no separate flag is written), with Alert
	additionally firing a branch-scoped notification. Every other rejection
	reason (NO_ACTIVE_PLAN, CONFIGURATION_ERROR, etc.) is unaffected.
	"""
	availability = get_item_availability(
		item_code=item_code,
		branch=branch,
		company=company,
		department=context.get("department"),
	)
	if availability.get("sellable"):
		return None

	reason_code = availability.get("reason_code")
	if reason_code == PLAN_EXHAUSTED_REASON:
		department = context.get("department")
		mode = resolve_plan_enforcement_mode(item_code, branch, company, department=department)
		if mode == "Soft":
			return None
		if mode == "Alert":
			_notify_plan_exceeded(item_code, branch, company, department)
			return None
		# mode == "Hard" (or unresolved -- defaults to Hard): fall through to
		# the rejection below, matching today's behaviour exactly.

	return {
		"item_code": item_code,
		"reason_code": reason_code,
	}


def _reconcile_line(
	order_ref, line_key, line, previous_qty, branch, company, actor, context=None, preflighted=False
):
	"""Release and re-create the reservation for one changed order line.

	`context` and `preflighted=True` come from `reconcile_order_reservations`,
	which already resolved the line's production context and ran the
	availability check for every increased line; the check is not repeated
	here. Other callers leave both unset and get the full check.
	"""
	item_code = line["item_code"]
	requested_qty = flt(line["qty"])
	previous_qty = flt(previous_qty)
	if context is None:
		context = resolve_production_context(item_code, branch, company=company)
	if not context:
		frappe.throw(
			_("Active production context is required for Item {0} in Branch {1}").format(item_code, branch),
			frappe.ValidationError,
		)

	warehouse = _warehouse_for_context(context)
	if not warehouse:
		frappe.throw(
			_("A reservation warehouse is required for Item {0}").format(item_code),
			frappe.ValidationError,
		)

	# Order acceptance is the authoritative transaction boundary for real
	# stock reservations -- it must not reserve stock for a line the
	# display-layer availability engine (`get_item_availability`) would
	# refuse to sell. Only gate a NET INCREASE in reserved qty (requested_qty
	# > previous_qty), never merely `requested_qty > 0` -- `requested_qty` is
	# the line's new ABSOLUTE quantity, not a delta, so gating on ">0" would
	# also block ordinary decreases (e.g. 5 -> 2 because the kitchen ran
	# out), which must never be blocked by availability or a user could
	# never remove/reduce a now-unsellable item from an order (B-3). A
	# same-or-decreasing edit (including all the way to 0) only releases
	# existing reservation groups. This folds DEPARTMENT_DISABLED and
	# NO_ACTIVE_PLAN/PLAN_EXHAUSTED gating -- which this reconciliation
	# path previously skipped entirely -- into order acceptance itself.
	if requested_qty > previous_qty and not preflighted:
		rejection = _check_line_availability(item_code, branch, company, context)
		if rejection:
			frappe.throw(
				_("{0} is not available for order (reason: {1}). Please refresh the menu.").format(
					item_code, rejection.get("reason_code")
				),
				frappe.ValidationError,
			)

	for group in _active_groups(order_ref, item_code, reservation_line_key=line_key):
		release_reservation(group, reason="Order acceptance line quantity reconciliation")

	# An "Always Available" item is never stock-gated, so it holds no
	# reservation (and therefore no Sales Plan commit): reserving it would
	# fail on component shortfalls the availability layer deliberately
	# waives, or consume capacity that strictly-gated items sharing the same
	# components depend on. Any group left over from before the item was
	# switched to this mode was released just above. A BUNDLE is exempt: its
	# children each follow their own mode inside `create_reservation`.
	if (
		context.get("availability_mode") == ALWAYS_AVAILABLE
		and context.production_policy != POLICY_BUNDLE
	):
		return None

	frozen_context = {
		"item_code": item_code,
		"branch": branch,
		"company": company,
		"warehouse": warehouse,
		"production_policy": context.production_policy,
		"production_unit": context.get("production_unit"),
		"department": context.get("department"),
		"availability_mode": context.get("availability_mode"),
		"production_configuration": context.get("name"),
		# The configuration's BOM: reservation explodes the same recipe the
		# availability check and the Work Order use.
		"bom": context.get("bom"),
		"reservation_line_key": line_key,
		"source_line_ref": line.get("source_line_ref"),
		"source_context": line.get("source_context") or {},
	}

	if requested_qty > 0:
		return create_reservation(
			item_code=item_code,
			qty=requested_qty,
			warehouse=warehouse,
			branch=branch,
			company=company,
			order_ref=order_ref,
			policy=context.production_policy,
			actor=actor,
			frozen_context=frozen_context,
		)
	return None


def release_order_reservations(order_ref, reason=None):
	"""Release every still-Reserved reservation group belonging to an order.

	Used when an order is cancelled outright (as opposed to reconciled line
	by line via `reconcile_order_reservations`), so a cancellation does not
	leak reserved capacity that was never explicitly released. Idempotent:
	an order with no active reservations (or one already fully released)
	is a no-op. Returns the list of reservation_group names released.

	Already-fulfilled groups are skipped, not released and not raised over
	(G-09). Under POS Stock Authority V2 a made-to-order item's reservation
	is transitioned to Fulfilled at production time, so cancelling an order
	whose items already produced reaches groups that are no longer Reserved.
	`release_reservation` delegates to `_transition_group`, which refuses a
	partial transition with a `frappe.throw` -- correct for a caller that
	believes the group is still Reserved, but here it would abort the entire
	cancellation of a partly-served order over a reservation row's state.
	A cancellation must always be able to complete.

	Skipping is also the right answer on the merits, not just a way to avoid
	the throw: a Fulfilled reservation's ingredients have really been
	consumed, and releasing it would hand that capacity back as if the food
	had never been made. The raw materials are gone, and cancelling the sale
	does not bring them back. What that consumption should be charged to --
	waste, staff meal, or a re-plate -- is an explicit business decision this
	codebase does not model yet; see `ury_kot_cancellation_service`.
	"""
	if not order_ref:
		return []

	rows = frappe.get_all(
		RESERVATION_DOCTYPE,
		filters={"order_ref": order_ref},
		fields=["reservation_group", "status"],
	)

	statuses_by_group = {}
	for row in rows:
		if row.reservation_group:
			statuses_by_group.setdefault(row.reservation_group, set()).add(row.status)

	released = []
	for group, statuses in statuses_by_group.items():
		if statuses != {RESERVED}:
			if FULFILLED in statuses:
				frappe.logger("ury_order_reservation_service").info(
					"Not releasing reservation group %s for cancelled order %s: "
					"rows are in %s. Its stock was already consumed by production; "
					"disposition of the finished good is a separate decision.",
					group,
					order_ref,
					", ".join(sorted(statuses)),
				)
			continue
		release_reservation(group, reason=reason or "Order cancelled")
		released.append(group)
	return released


def reconcile_order_reservations(order_ref, previous_items, accepted_items, branch, company, actor=None):
	"""Reconcile reservations to the accepted POS item delta.

	Reservation groups are released and rebuilt only for the changed POS line
	context. Same item codes on other POS lines keep their unrelated groups.

	Availability is pre-flighted for ALL changed lines before any reservation
	side effect (release/create) begins for ANY line (B-4). This codebase's
	dominant convention for a rejected transaction is a single hard
	`frappe.throw` that aborts the whole request (see the other validation
	failures throughout `ury_order.py`), so we keep that hard-abort shape
	here rather than inventing a partial-acceptance protocol -- but doing the
	full pre-flight first (instead of throwing mid-loop, as before) means a
	rejected line can no longer leave earlier lines in this same sync
	partially released/re-reserved: either the whole batch passes and is
	applied, or nothing in this call is mutated.
	"""
	if not order_ref or not branch or not company:
		frappe.throw(_("Order reservation scope is incomplete"), frappe.ValidationError)

	actor = actor or frappe.session.user
	previous = _line_quantities(previous_items)
	accepted = _line_quantities(accepted_items)

	changed_lines = []
	for line_key in sorted(set(previous) | set(accepted)):
		previous_qty = flt(previous.get(line_key, {}).get("qty"))
		accepted_qty = flt(accepted.get(line_key, {}).get("qty"))
		if previous_qty == accepted_qty:
			continue

		line = accepted.get(line_key) or previous[line_key]
		line = dict(line)
		line["qty"] = accepted_qty
		changed_lines.append((line_key, line, previous_qty))

	with production_context_memo():
		_reconcile_changed_lines(order_ref, changed_lines, branch, company, actor)


def _reconcile_changed_lines(order_ref, changed_lines, branch, company, actor):
	contexts = {
		line_key: resolve_production_context(line["item_code"], branch, company=company)
		for line_key, line, _previous_qty in changed_lines
	}

	# Load every made-to-order line's recipe in one batch (Redis, then one set
	# of BOM queries for misses) before the per-line checks read them.
	_warm_recipe_cache(contexts.values())

	# Pre-flight: only a net INCREASE in a line's qty needs an availability
	# check (see _reconcile_line for why absolute qty is not the right
	# gate). Collect every rejection before mutating any reservation state.
	rejections = []
	for line_key, line, previous_qty in changed_lines:
		accepted_qty = flt(line["qty"])
		if accepted_qty <= previous_qty:
			continue
		item_code = line["item_code"]
		context = contexts.get(line_key)
		if not context:
			# Let _reconcile_line raise the proper "context required" error
			# below, in original line order, rather than duplicating it here.
			continue
		rejection = _check_line_availability(item_code, branch, company, context)
		if rejection:
			rejections.append(rejection)

	if rejections:
		if len(rejections) == 1:
			message = _("{0} is not available for order (reason: {1}). Please refresh the menu.").format(
				rejections[0]["item_code"], rejections[0]["reason_code"]
			)
		else:
			detail = ", ".join(f"{r['item_code']} ({r['reason_code']})" for r in rejections)
			message = _("The following items are not available for order: {0}. Please refresh the menu.").format(
				detail
			)
		frappe.throw(message, frappe.ValidationError)

	with reservation_batch(lambda: _reservation_targets(changed_lines, contexts, branch, company)):
		for line_key, line, previous_qty in changed_lines:
			_reconcile_line(
				order_ref,
				line_key,
				line,
				previous_qty,
				branch,
				company,
				actor,
				context=contexts.get(line_key),
				preflighted=True,
			)


def _reservation_targets(changed_lines, contexts, branch, company):
	"""(component_item, warehouse) of every line `_reconcile_line` will reserve.

	Mirrors `_reconcile_line` and `create_reservation`: lines with a positive
	qty, a context and a warehouse, except ALWAYS_AVAILABLE non-bundle lines.
	Runs inside the batch, so `create_reservation` reuses the components
	resolved here (same arguments). A line whose components cannot be
	resolved here is left out; it then reserves unbatched and raises its own
	error there, so any message queued here is dropped.
	"""
	targets = []
	for line_key, line, _previous_qty in changed_lines:
		context = contexts.get(line_key)
		if not context or flt(line["qty"]) <= 0:
			continue
		if (
			context.get("availability_mode") == ALWAYS_AVAILABLE
			and context.production_policy != POLICY_BUNDLE
		):
			continue
		warehouse = _warehouse_for_context(context)
		if not warehouse:
			continue
		message_count = len(frappe.local.message_log or [])
		try:
			components = resolve_components_for_reservation(
				line["item_code"],
				flt(line["qty"]),
				company,
				production_policy=context.production_policy,
				branch=branch,
				warehouse=warehouse,
				bom=context.get("bom"),
			)
		except Exception:
			del frappe.local.message_log[message_count:]
			continue
		targets.extend(
			(component["component_item"], component.get("warehouse") or warehouse)
			for component in components or []
		)
	return targets


def _warm_recipe_cache(contexts):
	boms = [
		context.get("bom")
		for context in contexts
		if context and context.get("production_policy") == POLICY_MADE_TO_ORDER and context.get("bom")
	]
	if not boms:
		return
	try:
		get_bom_vectors(boms)
	except Exception:
		# Warming is an optimisation; each line still reads its own recipe.
		frappe.logger("ury_order_reservation_service").exception("Failed to warm the recipe cache")
