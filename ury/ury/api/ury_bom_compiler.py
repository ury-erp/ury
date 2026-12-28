"""Compile flat BOM component vectors and a reverse (component -> consumers) index.

This module is a pure, read-only reader over ERPNext's BOM data model (`BOM`,
`BOM Item`, `BOM Explosion Item`). It performs no writes, no Stock Entry
creation, no reservation, and no order-acceptance logic. It must never be
called from, or call into, the live order path (POS Invoice / order
acceptance).

Three entry points:

- `compile_bom_vector(item_code, qty, company)`: explode one top-level item's
  active BOM into a flat per-component quantity vector for a planned qty,
  recursing through nested sub-assemblies until only non-sub-assembly
  ("raw"/stock) components remain, or until a sub-assembly is itself
  independently stocked (see "Pre-produced sub-assemblies" below), in which
  case that sub-assembly is a leaf and is not exploded further.
- `compile_shared_component_index(item_codes, company)`: for a set of
  top-level items, build the reverse dependency index component_item ->
  [{top_level_item, qty_per_unit}], so shortage-propagation logic (V3-42/
  V3-44) can find which menu items a shortage of one component blocks.
- `build_demand_vector(sales_plan_approval_snapshot)`: given a V3-23 approved
  plan snapshot, call `compile_bom_vector` per line and assemble rows in the
  exact shape V3-31's `ury_issue_authorization.py` expects inside a Sales
  Plan's `approval_snapshot["demand_vector"]`:
  component_item, department, production_unit, required_qty, stock_uom,
  control_mode.

## BOM data source

ERPNext maintains `BOM Explosion Item` as a precomputed, flat explosion of a
BOM's leaf (non-sub-assembly) components, with `qty_consumed_per_unit`
already expressed per one unit of the BOM's own output quantity. This module
reads `BOM Explosion Item` first, because ERPNext keeps that table in sync
on every BOM save/submit and it already resolves nested sub-assemblies
without this module re-implementing that traversal (and its phantom-item /
process-loss rules) by hand. Only when a BOM has no `BOM Explosion Item` rows
(e.g. an environment where the table has not been populated, or a BOM saved
without submission in a way that skipped explosion), or when the BOM tree
contains a pre-produced stop point (see below), does this module fall back
to manual recursive traversal of `BOM Item`, exploding any line flagged
`is_sub_assembly_item` by looking up that sub-assembly's own default/active
BOM and recursing, until only non-sub-assembly stock lines (or pre-produced
stop points) remain.

## Pre-produced sub-assemblies (stop-and-check, not explode)

`BOM Explosion Item` always flattens every sub-assembly down to raw/leaf
components -- it has no notion of a sub-assembly that is itself produced
ahead of time and held in its own stock (e.g. a Masala made in batches and
kept on hand, used inside a made-to-order Masala Dosa BOM). Exploding such a
sub-assembly into its own raw ingredients on every order would check and
consume the wrong inventory: the Masala's own stock should be checked
directly, not re-derived from its ingredients each time.

A `BOM Item` line with `is_sub_assembly_item=1` is therefore a stop point,
not a pass-through, whenever its `item_code` has its own active `URY Item
Production Configuration` row with `production_policy="PRE_PRODUCED"` --
this is the same production-policy value `ury_availability.py` already uses
to mean "produced ahead of time and tracked as finished-good stock", so a
sub-assembly's own configuration is the single source of truth for whether
it is independently stocked. At a stop point, the sub-assembly's item_code
becomes a component row of its parent's vector (its own qty consumed, not
its ingredients' quantities); it is not recursed into. A sub-assembly line
with no such configuration (a pure "grouping" sub-assembly, e.g. a plating
or combo BOM with no independent stock of its own) is unaffected and
continues to explode fully to its leaf components, matching prior behavior.

Because `BOM Explosion Item` cannot express this stop point, whenever a
BOM's tree contains at least one such pre-produced sub-assembly, this module
skips the `BOM Explosion Item` fast path for that BOM entirely and always
uses manual recursion, so the stop point is actually honored.

## control_mode sourcing

V3-30 defines `control_mode` (`UNCONSTRAINED` / `SOFT` / `HARD`) as a
per-component-demand field but the concrete plan-line schema that would
carry it (V3-23's frozen snapshot line, or a V3-15 production-config record)
has not been implemented yet as of this task. `build_demand_vector` therefore
resolves control_mode, per plan line, in this order: (1) a `control_mode` key
on the plan line itself, (2) a `control_mode` key inside a `component_control_modes`
map on the line keyed by component_item, (3) a `default_control_mode` on the
snapshot, (4) the contract's stated default posture -- "warning-first" -- i.e.
`SOFT`. This keeps the function usable today and requires no change once an
upstream task starts populating an explicit control_mode source.
"""

import frappe
from frappe import _
from ury.ury.api.realtime import publish_to_branch


BOM_DOCTYPE = "BOM"
BOM_EXPLOSION_ITEM_DOCTYPE = "BOM Explosion Item"
BOM_ITEM_DOCTYPE = "BOM Item"
IPC_DOCTYPE = "URY Item Production Configuration"

DEFAULT_CONTROL_MODE = "SOFT"
POLICY_DIRECT_RETAIL = "DIRECT_RETAIL"
POLICY_BUNDLE = "BUNDLE"


def compile_bom_vector(item_code, qty, company, bom=None):
	"""Explode `item_code`'s active BOM for `company` into a flat component vector.

	`bom` selects the BOM explicitly (the order path passes
	`URY Item Production Configuration.bom`); it must be submitted, active and
	belong to `item_code` (and `company` when given), else ValidationError.
	Without `bom`, the item's active default BOM is looked up as before. The
	per-unit vector is read from the Redis recipe cache (`ury_recipe_cache`)
	and scaled to `qty`.

	Returns a dict:
		{
			"item_code": item_code,
			"bom": bom_name,
			"qty": qty,
			"company": company,
			"source": "bom_explosion_item" | "manual_recursion",
			"components": [
				{"component_item": ..., "qty": ..., "stock_uom": ..., "qty_per_unit": ...},
				...
			],
		}

	Components for the same component_item across multiple explosion rows (or
	multiple recursion paths) are aggregated into a single row. Fails closed
	(raises frappe.ValidationError) if `item_code` has no active/default BOM
	for `company`, or if the resolved BOM has no exploded components.
	"""
	if qty is None or qty <= 0:
		frappe.throw(_("Quantity must be greater than zero"), frappe.ValidationError)

	from ury.ury.api.ury_recipe_cache import get_bom_vector, is_usable

	if bom:
		bom_name = bom
		entry = get_bom_vector(bom_name)
		if not entry or entry.get("docstatus") != 1 or not entry.get("is_active"):
			frappe.throw(
				_("BOM {0} for item {1} is not submitted and active").format(bom_name, item_code),
				frappe.ValidationError,
			)
		if entry.get("item") != item_code:
			frappe.throw(
				_("BOM {0} does not belong to item {1}").format(bom_name, item_code),
				frappe.ValidationError,
			)
		if company and entry.get("company") != company:
			frappe.throw(
				_("BOM {0} does not belong to company {1}").format(bom_name, company),
				frappe.ValidationError,
			)
	else:
		bom_name = _resolve_active_bom(item_code, company)
		entry = get_bom_vector(bom_name)

	if not is_usable(entry):
		frappe.throw(
			(entry or {}).get("error")
			or _("BOM {0} for item {1} has no exploded components").format(bom_name, item_code),
			frappe.ValidationError,
		)

	components = [
		{
			"component_item": row["component_item"],
			"qty": row["qty_per_unit"] * qty,
			"stock_uom": row["stock_uom"],
			"qty_per_unit": row["qty_per_unit"],
		}
		for row in entry["components"]
	]

	return {
		"item_code": item_code,
		"bom": bom_name,
		"qty": qty,
		"company": company,
		"source": entry.get("source"),
		"components": components,
	}


def compile_shared_component_index(item_codes, company, skip_invalid_items=False):
	"""Build the reverse dependency index component_item -> consuming top-level items.

	`item_codes` is an iterable of top-level (finished/menu) item codes. Returns:
		{
			component_item: [
				{"top_level_item": item_code, "qty_per_unit": ..., "stock_uom": ...},
				...
			],
			...
		}

	Each top-level item is compiled at qty=1 (i.e. only the per-unit rate is
	indexed here; callers scale by their own planned/order qty). A component
	shared by two or more top-level items has one entry per consumer, so a
	caller can answer "which menu items does a shortage of component X
	block" by reading `index[X]`.

	`skip_invalid_items` selects the failure mode when `compile_bom_vector`
	raises for one of `item_codes` (most commonly a MADE_TO_ORDER item with no
	active BOM -- an entirely normal, reachable state for a menu item added
	before its recipe is finalised):

	  - False (default): the exception propagates and no index is returned.
	    This is the correct, fail-closed behaviour for any caller that plans
	    production or authorises stock issue, where silently omitting an item's
	    demand would understate what must be produced or issued.
	  - True: that one item is logged and skipped, and the index is still built
	    from every other item. Use this only for advisory/best-effort consumers
	    -- see `get_items_affected_by_component`, where one misconfigured item
	    must not blind the realtime availability channel for the whole branch.

	Returns the index either way; with `skip_invalid_items=True` the skipped
	items are simply absent from it.
	"""
	item_codes = list(dict.fromkeys(item_codes))  # de-dupe, preserve order
	index = {}
	skipped = []

	for item_code in item_codes:
		try:
			vector = compile_bom_vector(item_code, 1, company)
		except Exception:
			if not skip_invalid_items:
				raise
			# Per-item isolation: one unbuildable item must not abort the
			# whole reverse-index build for every other item.
			skipped.append(item_code)
			frappe.logger("ury_bom_compiler").exception(
				"compile_shared_component_index: skipping item {0} (company {1}); "
				"its BOM vector could not be compiled. The index is still built "
				"from the remaining items, so this item's availability changes "
				"will not propagate via the rich realtime channel until its "
				"configuration is fixed.".format(item_code, company)
			)
			continue

		for component in vector["components"]:
			index.setdefault(component["component_item"], []).append(
				{
					"top_level_item": item_code,
					"qty_per_unit": component["qty_per_unit"],
					"stock_uom": component["stock_uom"],
				}
			)

	if skipped:
		frappe.logger("ury_bom_compiler").warning(
			"compile_shared_component_index (company {0}): built index from {1} of {2} "
			"items; skipped {3} with uncompilable BOMs: {4}".format(
				company, len(item_codes) - len(skipped), len(item_codes), len(skipped), ", ".join(skipped)
			)
		)

	return index


def build_demand_vector(sales_plan_approval_snapshot):
	"""Compile the V3-31-shaped demand_vector rows for an approved plan snapshot.

	`sales_plan_approval_snapshot` is a dict with an `items` list of plan
	lines, each carrying at least: item_code, qty, department,
	production_unit, production_policy, bom, bom_revision -- the exact key
	names `ury_sales_plan.snapshot_item()` freezes onto each row (`bom` and
	`bom_revision` are accepted but not required by this function, since
	`compile_bom_vector` resolves the active BOM directly). A line's
	`company` falls back to the snapshot's top-level `company`.

	Lines whose `production_policy` is `DIRECT_RETAIL` are excluded (V3-30:
	direct-retail lines are excluded from manufacturing demand).

	Returns a list of rows shaped exactly as V3-31's `ury_issue_authorization.py`
	expects inside `approval_snapshot["demand_vector"]`:
		{"component_item", "department", "production_unit", "required_qty",
		 "stock_uom", "control_mode"}

	Rows for the same (component_item, department, production_unit) across
	multiple plan lines (e.g. a shared component used by two menu items in
	the same department) are aggregated by summing required_qty. This is a
	pure function: no doc is read via frappe.get_doc for mutation, and no
	Sales Plan, BOM, or Issue Authorization document is written.
	"""
	snapshot_company = sales_plan_approval_snapshot.get("company")
	snapshot_branch = sales_plan_approval_snapshot.get("branch")
	default_control_mode = sales_plan_approval_snapshot.get("default_control_mode") or DEFAULT_CONTROL_MODE

	lines = sales_plan_approval_snapshot.get("items") or []
	rows_by_key = {}

	for line in lines:
		policy = (line.get("production_policy") or "").upper()

		if policy == POLICY_DIRECT_RETAIL:
			continue

		if policy == POLICY_BUNDLE:
			# BUNDLE items carry no BOM — expand to Product Bundle children and
			# compile each manufactured child individually.
			for child_line in _expand_bundle_lines(line, snapshot_branch, snapshot_company):
				_accumulate_line(child_line, snapshot_company, default_control_mode, rows_by_key)
			continue

		_accumulate_line(line, snapshot_company, default_control_mode, rows_by_key)

	return [rows_by_key[key] for key in sorted(rows_by_key.keys())]


def _accumulate_line(line, snapshot_company, default_control_mode, rows_by_key):
	"""BOM-compile one non-BUNDLE manufactured plan line and merge into rows_by_key."""
	item_code = line.get("item_code")
	qty = line.get("qty")
	department = line.get("department")
	production_unit = line.get("production_unit")

	if not item_code or qty is None:
		frappe.throw(
			_("Plan line missing item_code or qty: {0}").format(line), frappe.ValidationError
		)
	if not department:
		frappe.throw(
			_("Plan line for {0} missing department").format(item_code), frappe.ValidationError
		)

	company = line.get("company") or snapshot_company
	vector = compile_bom_vector(item_code, qty, company)

	line_control_mode = line.get("control_mode")
	component_control_modes = line.get("component_control_modes") or {}

	for component in vector["components"]:
		component_item = component["component_item"]
		control_mode = (
			component_control_modes.get(component_item)
			or line_control_mode
			or default_control_mode
		)

		key = (component_item, department, production_unit)
		if key not in rows_by_key:
			rows_by_key[key] = {
				"component_item": component_item,
				"department": department,
				"production_unit": production_unit,
				"required_qty": 0.0,
				"stock_uom": component["stock_uom"],
				"control_mode": control_mode,
			}
		rows_by_key[key]["required_qty"] += component["qty"]


def _expand_bundle_lines(bundle_line, branch, company):
	"""Yield synthetic plan lines for each manufactured child of a BUNDLE item.

	Fetches the ``Product Bundle Item`` rows linked to the parent item's active
	``URY Item Production Configuration`` at ``branch``, resolves each child's
	own IPC to obtain its department/production_unit/policy/BOM, scales qty by
	``parent_qty × child.qty``, and yields a dict shaped like a regular snapshot
	plan line.  DIRECT_RETAIL children are skipped; nested BUNDLE children are
	not supported and are also skipped with a log warning.
	"""
	item_code = bundle_line.get("item_code")
	parent_qty = bundle_line.get("qty") or 0

	if not branch:
		frappe.throw(
			_("Branch is required to expand bundle item {0} in demand vector").format(item_code),
			frappe.ValidationError,
		)

	# Resolve the Product Bundle name from the parent IPC.
	product_bundle = frappe.db.get_value(
		IPC_DOCTYPE,
		{"item": item_code, "branch": branch, "active": 1},
		"product_bundle",
	)
	if not product_bundle:
		frappe.throw(
			_("Bundle item {0} has no Product Bundle linked in its active production configuration at branch {1}").format(
				item_code, branch
			),
			frappe.ValidationError,
		)

	children = frappe.get_all(
		"Product Bundle Item",
		filters={"parent": product_bundle},
		fields=["item_code", "qty"],
		order_by="idx asc",
	)
	if not children:
		frappe.throw(
			_("Product Bundle {0} for item {1} has no child items").format(product_bundle, item_code),
			frappe.ValidationError,
		)

	for child in children:
		child_item = child["item_code"]
		child_qty = (child["qty"] or 0) * parent_qty

		if child_qty <= 0:
			continue

		# Resolve child IPC to get department / production_unit / policy / BOM.
		child_ipc = frappe.db.get_value(
			IPC_DOCTYPE,
			{"item": child_item, "branch": branch, "active": 1},
			["production_policy", "department", "production_unit", "bom"],
			as_dict=True,
		)
		if not child_ipc:
			frappe.throw(
				_("Bundle child item {0} (component of bundle {1}) has no active production configuration at branch {2}").format(
					child_item, item_code, branch
				),
				frappe.ValidationError,
			)

		child_policy = (child_ipc.get("production_policy") or "").upper()

		if child_policy == POLICY_DIRECT_RETAIL:
			# Direct-retail children are excluded from manufacturing demand.
			continue

		if child_policy == POLICY_BUNDLE:
			# Nested bundles are not supported; skip with a warning.
			frappe.log_error(
				title="Nested BUNDLE skipped in build_demand_vector",
				message="Nested BUNDLE item {0} (child of bundle {1}) is not supported in demand vector compilation and was skipped.".format(
					child_item, item_code
				),
			)
			continue

		yield {
			"item_code": child_item,
			"qty": child_qty,
			"company": company,
			"department": child_ipc.get("department"),
			"production_unit": child_ipc.get("production_unit"),
			"production_policy": child_policy,
			"bom": child_ipc.get("bom"),
			"control_mode": bundle_line.get("control_mode"),
			"component_control_modes": bundle_line.get("component_control_modes") or {},
		}


# --- internal helpers -------------------------------------------------------


def _resolve_active_bom(item_code, company):
	filters = {"item": item_code, "is_active": 1, "docstatus": 1}
	if company:
		filters["company"] = company

	bom_name = frappe.db.get_value(
		BOM_DOCTYPE, {**filters, "is_default": 1}, "name", order_by="modified desc"
	)
	if not bom_name:
		bom_name = frappe.db.get_value(BOM_DOCTYPE, filters, "name", order_by="modified desc")

	if not bom_name:
		frappe.throw(
			_("No active BOM found for item {0}{1}").format(
				item_code, _(" in company {0}").format(company) if company else ""
			),
			frappe.ValidationError,
		)

	return bom_name


PRODUCTION_CONFIG_DOCTYPE = "URY Item Production Configuration"
POLICY_PRE_PRODUCED = "PRE_PRODUCED"


def _is_independently_stocked_subassembly(item_code):
	"""True if `item_code` is itself pre-produced/independently stocked.

	A sub-assembly line whose item has its own active `URY Item Production
	Configuration` marked `PRE_PRODUCED` (in any branch/department -- this
	module has no branch context) is stocked and checked at its own level
	elsewhere (see `_fill_pre_produced` in `ury_availability.py`); exploding
	it further into its own raw ingredients would double-count/misattribute
	demand that a pre-produced item already absorbs by being produced and
	held in stock ahead of time (e.g. Masala inside a Masala Dosa BOM). Such
	a line is therefore a stop point for BOM explosion, not a pass-through.
	"""
	return bool(
		frappe.db.exists(
			PRODUCTION_CONFIG_DOCTYPE,
			{"item": item_code, "active": 1, "production_policy": POLICY_PRE_PRODUCED},
		)
	)


def _bom_tree_has_independently_stocked_subassembly(bom_name, visited=None):
	"""True if any sub-assembly line anywhere in `bom_name`'s tree is a stop point.

	Used to decide whether the fast `BOM Explosion Item` path (which ERPNext
	pre-flattens all the way to raw components, with no notion of a
	pre-produced stop point) is safe to use, or whether explosion must fall
	back to manual recursion so `_explode_bom_recursive` can actually stop at
	such a sub-assembly instead of exploding through it.
	"""
	visited = visited or set()
	if bom_name in visited:
		return False
	visited = visited | {bom_name}

	lines = frappe.get_all(
		BOM_ITEM_DOCTYPE,
		filters={"parent": bom_name, "parenttype": BOM_DOCTYPE, "docstatus": ("<", 2)},
		fields=["item_code", "bom_no"],
	)

	for line in lines:
		if not line.bom_no:
			continue
		if _is_independently_stocked_subassembly(line.item_code):
			return True
		sub_bom = line.bom_no or _resolve_active_bom(line.item_code, None)
		if _bom_tree_has_independently_stocked_subassembly(sub_bom, visited):
			return True

	return False


def _explode_bom_components(bom_name, qty):
	"""Return ({component_item: {"qty", "stock_uom"}}, source_label)."""
	if not _bom_tree_has_independently_stocked_subassembly(bom_name):
		explosion_rows = frappe.get_all(
			BOM_EXPLOSION_ITEM_DOCTYPE,
			filters={"parent": bom_name, "parenttype": BOM_DOCTYPE, "docstatus": ("<", 2)},
			fields=["item_code", "qty_consumed_per_unit", "stock_uom"],
		)

		if explosion_rows:
			components = {}
			for row in explosion_rows:
				entry = components.setdefault(row.item_code, {"qty": 0.0, "stock_uom": row.stock_uom})
				entry["qty"] += (row.qty_consumed_per_unit or 0) * qty
			return components, "bom_explosion_item"

	components = {}
	_explode_bom_recursive(bom_name, qty, components, visited=set())
	return components, "manual_recursion"


def _explode_bom_recursive(bom_name, parent_qty, components, visited):
	if bom_name in visited:
		frappe.throw(
			_("Circular BOM reference detected at {0}").format(bom_name), frappe.ValidationError
		)
	visited = visited | {bom_name}

	bom_quantity = frappe.db.get_value(BOM_DOCTYPE, bom_name, "quantity") or 1

	lines = frappe.get_all(
		BOM_ITEM_DOCTYPE,
		filters={"parent": bom_name, "parenttype": BOM_DOCTYPE, "docstatus": ("<", 2)},
		fields=["item_code", "stock_qty", "stock_uom", "bom_no"],
	)

	for line in lines:
		line_qty = ((line.stock_qty or 0) / bom_quantity) * parent_qty

		if line.bom_no and not _is_independently_stocked_subassembly(line.item_code):
			sub_bom = line.bom_no or _resolve_active_bom(line.item_code, None)
			_explode_bom_recursive(sub_bom, line_qty, components, visited)
			continue

		entry = components.setdefault(line.item_code, {"qty": 0.0, "stock_uom": line.stock_uom})
		entry["qty"] += line_qty


@frappe.whitelist(allow_guest=False)
def get_items_affected_by_component(component_item, branch, company):
	"""Return top-level menu/finished items affected by a component shortage.

	Given a single raw material (`component_item`) and a `branch`/`company`,
	returns a list of MADE_TO_ORDER items that use this component in their BOM.
	This is the inverse direction of `compile_shared_component_index`: instead
	of "which components does this finished item use", it answers "which
	finished items depend on this component".

	Args:
		component_item (str): The item code of the raw material/component.
		branch (str): The branch code (scopes the MADE_TO_ORDER item universe).
		company (str): The company code (verified against branch-derived company).

	Returns:
		list: A list of dicts, each with:
			- top_level_item (str): The finished/menu item code.
			- qty_per_unit (float): Qty of component per unit of finished item.
			- stock_uom (str): Stock unit of measure for the component.

		Returns an empty list if the component is not used by any MADE_TO_ORDER
		items, or if no MADE_TO_ORDER items are configured for the branch.

		A configured MADE_TO_ORDER item whose BOM vector cannot be compiled
		(typically: no active BOM yet) is logged and skipped; it simply never
		appears in the results. Every other item in the branch still resolves
		normally. See the `skip_invalid_items=True` rationale at the call site
		below.

	Raises:
		frappe.ValidationError: If `component_item`, `branch`, or `company`
			is missing/empty.
	"""
	if not component_item:
		frappe.throw(_("Component item is required"), frappe.ValidationError)
	if not branch:
		frappe.throw(_("Branch is required"), frappe.ValidationError)
	if not company:
		frappe.throw(_("Company is required"), frappe.ValidationError)

	# Return affected items for this specific component (or empty list if unused).
	return _branch_made_to_order_component_index(branch, company).get(component_item, [])


def _branch_made_to_order_component_index(branch, company):
	"""Reverse index component_item -> consuming MADE_TO_ORDER items for a branch.

	Built with a fixed number of batched queries (see
	`_build_component_index_batched`), not one BOM explosion per item.
	Callers resolving several components for one branch build it once and
	read it per component, as `publish_pending_menu_availability_updates` does.
	"""
	# Query all active MADE_TO_ORDER items configured for this branch.
	# Each item uses the BOM on its production configuration, the same BOM the
	# order path checks and reserves against (Plan v3). An item without one is
	# skipped, as an item without an active BOM was before.
	bom_by_item = {}
	for row in frappe.get_all(
		"URY Item Production Configuration",
		filters={"branch": branch, "production_policy": "MADE_TO_ORDER", "active": 1},
		fields=["item", "bom"],
	):
		bom_by_item.setdefault(row.item, row.bom)

	if not bom_by_item:
		return {}

	# Compile the reverse dependency index across all MADE_TO_ORDER items.
	#
	# `skip_invalid_items=True` is deliberate. This lookup feeds H1's
	# best-effort menu availability update (`publish_component_stock_change`), whose
	# outer try/except correctly swallows any failure here so a reservation
	# write is never broken by it. The consequence, before this flag existed,
	# was that a SINGLE active MADE_TO_ORDER item with no active BOM -- a menu
	# item added before its recipe is finalised, entirely routine -- made
	# `compile_bom_vector` raise, aborted the whole reverse-index build, and so
	# silently stopped the rich `menu_availability_update_*` event from firing
	# for EVERY item in the branch, for every component change, with no signal
	# beyond one error-log line. (Live-reproduced on bench sa-prodctrl-unif-live
	# via the LMNT fixture.) Degrading to "that one item's changes don't
	# propagate" is both correct and already the accepted behaviour for it;
	# blinding the entire branch is not.
	return _build_component_index(list(bom_by_item), {item: bom for item, bom in bom_by_item.items() if bom}, company)


def publish_component_stock_change(
	component_item,
	warehouse,
	company,
	branch,
	department=None,
	logger_name="ury_bom_compiler",
	after_commit=False,
	top_level_item=None,
):
	"""Publish G1's cheap component-level event, then best-effort publish a
	richer, item-resolved event to a branch-scoped channel frontend clients
	can subscribe to (task H1).

	This is the single seam every write-side mutation site (reservation
	create/release, fulfilment posting) should call INSTEAD of calling
	`frappe.publish_realtime("ury_component_stock_changed", ...)` directly,
	so the dual-publish behaviour and its failure isolation live in exactly
	one place.

	Two publishes happen here, each independently failure-isolated:

	1. The cheap, unchanged `ury_component_stock_changed` event (component,
	   warehouse, company only -- no BOM explosion). This is G1's original
	   event; other consumers may still want just this. Its own publish
	   failure is logged and swallowed.
	2. A richer `menu_availability_update_{branch}` event carrying which
	   MADE_TO_ORDER top-level items are affected by this component's stock
	   change (resolved via F2's `get_items_affected_by_component`), plus
	   `component_item`/`branch`/`department`. The channel name mirrors the
	   `"{event}_{branch}_{scope}"` convention used by
	   `ury_order.change_table_in_kot`'s `kot_update_{branch}_{production}`
	   channel (branch-scoped channel per event family).

	Both steps are independently wrapped: a failure resolving/publishing the
	rich event is logged and skipped, and never suppresses or is suppressed
	by the cheap event -- neither publish can become a single point of
	failure for the caller's stock mutation. Callers should not call this
	from anywhere but a best-effort, already-committed context, mirroring
	how G1's original call sites wrapped `publish_realtime` directly.

	A caller that is still INSIDE its transaction must pass
	`after_commit=True`, which defers both publishes to the transaction's
	commit hook instead of emitting them immediately. Without it a
	transaction that later rolls back has already told every connected POS
	and self-order client that these components changed -- phantom
	availability events for a mutation that never happened. The default
	stays False so genuinely post-commit callers keep firing immediately;
	`after_commit=True` on an already-committed connection would queue a
	callback that nothing is left to flush.

	With `after_commit=True` the rich event is also resolved outside the
	transaction: the component is queued for this transaction and one priority
	background job publishes every queued component after commit (see
	`_queue_menu_availability_update`). When `department` is not given, the job resolves it
	from `top_level_item` (one query for all items). See
	tracks/sa-sync-order-performance (Plan v2).
	"""
	logger = frappe.logger(logger_name)

	try:
		publish_to_branch(
			branch,
			"ury_component_stock_changed",
			{
				"component_item": component_item,
				"warehouse": warehouse,
				"company": company,
			},
			after_commit=after_commit,
		)
	except Exception:
		# Failure to publish is best-effort, fire-and-forget.
		logger.exception(
			"Failed to publish ury_component_stock_changed for component {0}".format(component_item)
		)

	if after_commit:
		try:
			_queue_menu_availability_update(component_item, branch, company, department, top_level_item)
		except Exception:
			logger.exception(
				"Failed to queue menu_availability_update for component {0}".format(component_item)
			)
		return

	try:
		affected = get_items_affected_by_component(component_item, branch, company) or []
		affected_items = [row["top_level_item"] for row in affected if row.get("top_level_item")]
		if not affected_items:
			return
		publish_to_branch(
			branch,
			"menu_availability_update_{0}".format(branch),
			{
				"affected_items": affected_items,
				"component_item": component_item,
				"branch": branch,
				"department": department,
			},
			after_commit=after_commit,
		)
	except Exception:
		# The menu availability update lookup/publish is best-effort: log and move on.
		# The cheap event above has already fired independently and this
		# failure must never suppress it or propagate to the caller.
		logger.exception(
			"Failed to resolve/publish menu_availability_update for component {0}".format(
				component_item
			)
		)


# ---------------------------------------------------------------------------
# Batched reverse index (tracks/sa-sync-order-performance, Plan v2)
# ---------------------------------------------------------------------------


def _build_component_index_batched(item_codes, company):
	"""Same result as `compile_shared_component_index(item_codes, company, skip_invalid_items=True)`
	with one BOM query plus one Redis read per BOM (BOM queries only on a miss).

	Each item's BOM is its active default BOM (`_resolve_active_bom` rules).
	Items with no active BOM or no components are skipped and logged, as in the
	per-item path.
	"""
	item_codes = list(dict.fromkeys(item_codes))
	if not item_codes:
		return {}
	return _build_component_index(item_codes, _active_boms_by_item(item_codes, company), company)


def _build_component_index(item_codes, bom_by_item, company):
	"""Reverse index component_item -> consumers for `item_codes`, each read from `bom_by_item[item]`."""
	from ury.ury.api.ury_recipe_cache import get_bom_vectors, is_usable

	entries = get_bom_vectors(list(bom_by_item.values()))

	index = {}
	skipped = []
	for item_code in item_codes:
		entry = entries.get(bom_by_item.get(item_code))
		if not is_usable(entry):
			skipped.append(item_code)
			continue
		for component in entry["components"]:
			index.setdefault(component["component_item"], []).append(
				{
					"top_level_item": item_code,
					"qty_per_unit": component["qty_per_unit"],
					"stock_uom": component["stock_uom"],
				}
			)

	if skipped:
		frappe.logger("ury_bom_compiler").warning(
			"_build_component_index (company {0}): built index from {1} of {2} "
			"items; skipped {3} with no usable BOM: {4}".format(
				company, len(item_codes) - len(skipped), len(item_codes), len(skipped), ", ".join(skipped)
			)
		)
	return index


def build_bom_entries(bom_names):
	"""{bom: entry} built from the database (entry shape: `ury_recipe_cache.get_bom_vectors`).

	One query for the BOM headers, then each BOM is exploded at qty 1 by
	`_explode_bom_components` (BOM Explosion Item, or manual recursion when the
	tree has a PRE_PRODUCED stop point). Runs only on a Redis miss, so per-BOM
	queries here are paid once per BOM, not once per order line.
	"""
	bom_names = list(dict.fromkeys(bom_names))
	if not bom_names:
		return {}

	headers = _bom_headers(bom_names)
	entries = {}
	for bom_name in bom_names:
		header = headers.get(bom_name)
		if not header:
			entries[bom_name] = {
				"bom": bom_name,
				"item": None,
				"company": None,
				"is_active": 0,
				"docstatus": None,
				"source": None,
				"components": [],
				"error": _("BOM {0} not found").format(bom_name),
			}
			continue

		entry = {
			"bom": bom_name,
			"item": header.get("item"),
			"company": header.get("company"),
			"is_active": header.get("is_active"),
			"docstatus": header.get("docstatus"),
			"source": None,
			"components": [],
		}
		components = {}
		try:
			components, entry["source"] = _explode_bom_components(bom_name, 1)
		except frappe.ValidationError as exc:
			entry["error"] = str(exc)
			# Raised again by the caller that reads this entry; drop the
			# duplicate from the response's message log.
			message_log = getattr(frappe.local, "message_log", None)
			if message_log:
				message_log.pop()

		if not components and not entry.get("error"):
			entry["error"] = _("BOM {0} for item {1} has no exploded components").format(
				bom_name, entry["item"]
			)

		entry["components"] = [
			{"component_item": code, "qty_per_unit": part["qty"], "stock_uom": part["stock_uom"]}
			for code, part in sorted(components.items())
		]
		entries[bom_name] = entry
	return entries


def _bom_headers(bom_names):
	"""{bom: {name, item, company, is_active, docstatus}} in one query."""
	return {
		row.name: row
		for row in frappe.get_all(
			BOM_DOCTYPE,
			filters={"name": ["in", list(bom_names)]},
			fields=["name", "item", "company", "is_active", "docstatus"],
		)
	}


def _active_boms_by_item(item_codes, company):
	"""{item_code: bom} using `_resolve_active_bom` rules, in one query.

	Default BOM first, then any active BOM; most recently modified first in
	each group. Items with no active submitted BOM are absent.
	"""
	filters = {"item": ["in", item_codes], "is_active": 1, "docstatus": 1}
	if company:
		filters["company"] = company
	bom_by_item = {}
	for row in frappe.get_all(
		BOM_DOCTYPE,
		filters=filters,
		fields=["name", "item"],
		order_by="is_default desc, modified desc",
	):
		bom_by_item.setdefault(row.item, row.name)
	return bom_by_item


# ---------------------------------------------------------------------------
# Menu availability updates deferred to one priority job per transaction
# ---------------------------------------------------------------------------
#
# `publish_component_stock_change(..., after_commit=True)` runs once per
# component on every reservation create and release inside order acceptance.
# Components are collected per transaction instead, and one job builds each
# branch index once after commit. A rollback discards the queue, so no event
# is sent for a mutation that never happened.
#
# The job is enqueued on `short` with `at_front=True`. The KOT print job
# (ury.ury.printing.kot_print_jobs) is also `at_front`; its flush is
# registered later in the order transaction (KOT submit comes after
# reservation), so it is enqueued after this one and runs first.

MENU_AVAILABILITY_QUEUE = "short"
_PENDING_MENU_AVAILABILITY = "ury_pending_menu_availability_updates"


def _queue_menu_availability_update(component_item, branch, company, department=None, top_level_item=None):
	pending = getattr(frappe.local, _PENDING_MENU_AVAILABILITY, None)
	if pending is None:
		pending = {}
		setattr(frappe.local, _PENDING_MENU_AVAILABILITY, pending)
		frappe.db.after_commit.add(_flush_pending_menu_availability_updates)
		frappe.db.after_rollback.add(_discard_pending_menu_availability_updates)
	pending.setdefault((branch, company), set()).add((component_item, department, top_level_item))


def _take_pending_menu_availability_updates():
	pending = getattr(frappe.local, _PENDING_MENU_AVAILABILITY, None)
	setattr(frappe.local, _PENDING_MENU_AVAILABILITY, None)
	return pending or {}


def _discard_pending_menu_availability_updates():
	_take_pending_menu_availability_updates()


def _flush_pending_menu_availability_updates():
	pending = _take_pending_menu_availability_updates()
	if not pending:
		return
	groups = [
		{
			"branch": branch,
			"company": company,
			"components": [
				list(entry) for entry in sorted(entries, key=lambda e: tuple(v or "" for v in e))
			],
		}
		for (branch, company), entries in pending.items()
	]
	try:
		frappe.enqueue(
			"ury.ury.api.ury_bom_compiler.publish_pending_menu_availability_updates",
			queue=MENU_AVAILABILITY_QUEUE,
			at_front=True,
			groups=groups,
		)
	except Exception:
		frappe.logger("ury_bom_compiler").exception("Failed to enqueue menu_availability_update")


def publish_pending_menu_availability_updates(groups):
	"""Background job: publish `menu_availability_update_{branch}` for queued components.

	Per branch: builds the MADE_TO_ORDER component index once, resolves missing
	departments with one query, then publishes one event per (component,
	department) that affects at least one item. Payload is unchanged.
	Best-effort: a failure for one branch or component is logged and the rest
	still publish.
	"""
	logger = frappe.logger("ury_bom_compiler")
	for group in groups or []:
		branch, company = group.get("branch"), group.get("company")
		if not branch or not company:
			continue
		try:
			index = _branch_made_to_order_component_index(branch, company)
			entries = [tuple(entry) + (None,) * (3 - len(entry)) for entry in group.get("components") or []]
			departments = _departments_by_item(
				branch, [item for _, department, item in entries if not department and item]
			)
		except Exception:
			logger.exception("Failed to build component index for menu availability updates in branch {0}".format(branch))
			continue

		published = set()
		for component_item, department, top_level_item in entries:
			department = department or departments.get(top_level_item)
			if (component_item, department) in published:
				continue
			published.add((component_item, department))
			try:
				affected_items = [
					row["top_level_item"] for row in index.get(component_item, []) if row.get("top_level_item")
				]
				if not affected_items:
					continue
				publish_to_branch(
					branch,
					"menu_availability_update_{0}".format(branch),
					{
						"affected_items": affected_items,
						"component_item": component_item,
						"branch": branch,
						"department": department,
					},
				)
			except Exception:
				logger.exception(
					"Failed to publish menu_availability_update for component {0}".format(component_item)
				)


def _departments_by_item(branch, item_codes):
	"""{item: department} from active production configurations, in one query.

	Replaces the per-line department lookup the reservation service used to
	run in-request: first row per item wins, missing items map to None.
	"""
	item_codes = list(dict.fromkeys(item_codes))
	if not item_codes:
		return {}
	departments = {}
	for row in frappe.get_all(
		PRODUCTION_CONFIG_DOCTYPE,
		filters={"item": ["in", item_codes], "branch": branch, "active": 1},
		fields=["item", "department"],
	):
		departments.setdefault(row.item, row.department)
	return departments
