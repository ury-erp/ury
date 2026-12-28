"""Demand shares of an item across its URY Production Blocks.

A production department's day is cut into blocks (URY Production Block, ordered
by sequence, each with a due_time). A block's window runs from its own due_time
to the next block's due_time; the first block starts at midnight and the last
block runs to the end of the day.

An item is produced in the blocks selected on its URY Item Production
Configuration. With none selected it is produced in the department's first
block. Its planned quantity is split across those blocks by historical hourly
sales: each hour counts toward the window holding its midpoint, over the last
same-weekday sales. Without history the split follows demand_share_percent of
those blocks, and an equal split is used when those are all 0.

Windows are built over the item's own blocks, so an item in fewer blocks gets
wider windows.

Database access uses frappe.qb and the ORM only. block_windows,
split_by_windows and shares_from_quantities are pure.
"""

import datetime
import json

import frappe
from frappe import _
from frappe.utils import cint, flt, format_datetime, get_datetime, get_time, getdate, now_datetime

BLOCK_DOCTYPE = "URY Production Block"
IPC_DOCTYPE = "URY Item Production Configuration"
ITEM_BLOCK_DOCTYPE = "URY Item Production Block"
SALES_PLAN_DOCTYPE = "URY Sales Plan"
PLAN_DOCTYPE = "Production Plan"
PLAN_ITEM_DOCTYPE = "Production Plan Item"
#: Same literal as ury_sales_plan_production_plan.PP_BLOCK_FIELD; not imported
#: because that module imports this one.
PLAN_BLOCK_FIELD = "custom_ury_production_block"
PLAN_SALES_PLAN_FIELD = "custom_ury_sales_plan"
DAY_MINUTES = 24 * 60


def get_department_blocks(department: str) -> list[dict]:
	"""Return the enabled blocks of a department ordered by sequence."""
	if not department:
		return []

	rows = frappe.get_all(
		BLOCK_DOCTYPE,
		filters={"department": department, "enabled": 1},
		fields=[
			"name",
			"block_name",
			"due_time",
			"sequence",
			"demand_share_percent",
			"release_lead_minutes",
		],
		order_by="sequence asc",
	)
	return [
		{
			"name": row.name,
			"block_name": row.block_name,
			"due_time": get_time(row.due_time),
			"sequence": cint(row.sequence),
			"demand_share_percent": flt(row.demand_share_percent),
			"release_lead_minutes": cint(row.release_lead_minutes),
		}
		for row in rows
	]


def get_item_block_names(item_code: str, branch: str, department: str) -> list[str]:
	"""Return the block names an item is produced in, ordered by sequence."""
	blocks = get_department_blocks(department)
	selected = _selected_blocks_by_item(branch, [item_code]).get(item_code, set())
	return [block["name"] for block in _resolve_item_blocks(blocks, selected)]


def get_block_shares_for_items(
	branch: str,
	department: str,
	item_codes: list[str],
	plan_date,
	company: str | None = None,
) -> dict[str, list[dict]]:
	"""Return {item_code: [{"block": name, "share": float}]} for one department.

	One selection query and one sales query cover all items. An item with no
	blocks in the department maps to an empty list.
	"""
	item_codes = list(dict.fromkeys(item_codes or []))
	if not item_codes:
		return {}

	department_blocks = get_department_blocks(department)
	if not department_blocks:
		return {item_code: [] for item_code in item_codes}

	company = company or frappe.db.get_value("Branch", branch, "company")
	selected = _selected_blocks_by_item(branch, item_codes)
	profile = hourly_sales_profile(branch, company, plan_date, item_codes)

	result = {}
	for item_code in item_codes:
		blocks = _resolve_item_blocks(department_blocks, selected.get(item_code, set()))
		result[item_code] = _item_shares(blocks, profile.get(item_code, {}))
	return result


def get_block_shares(
	branch: str,
	department: str,
	item_code: str,
	plan_date,
	company: str | None = None,
) -> list[dict]:
	"""Return the block shares of one item, or [] when the department has no blocks."""
	shares = get_block_shares_for_items(branch, department, [item_code], plan_date, company)
	return shares.get(item_code, [])


def hourly_sales_profile(
	branch: str,
	company: str,
	plan_date,
	item_codes: list[str],
	weeks: int = 8,
) -> dict[str, dict[int, float]]:
	"""Return signed sold quantity per item and hour over prior same-weekday sales.

	Reads only the `weeks` previous dates on plan_date's weekday, so the query
	filters posting_date IN (...) and needs no weekday function. Returns are
	negative. The hour is computed in Python from posting_time, which avoids a
	DB-specific EXTRACT.
	"""
	if not item_codes:
		return {}

	plan_day = getdate(plan_date)
	dates = [str(plan_day - datetime.timedelta(days=7 * week)) for week in range(1, cint(weeks) + 1)]

	PInv = frappe.qb.DocType("POS Invoice")
	PItem = frappe.qb.DocType("POS Invoice Item")
	sold_as = _sold_as(item_codes)
	rows = (
		frappe.qb.from_(PItem)
		.inner_join(PInv)
		.on(PInv.name == PItem.parent)
		.select(PItem.item_code, PItem.qty, PInv.is_return, PInv.posting_time)
		.where(PInv.docstatus == 1)
		.where(PInv.status.isin(["Consolidated", "Paid"]))
		.where(PInv.branch == branch)
		.where(PInv.company == company)
		.where(PInv.posting_date.isin(dates))
		.where(PItem.item_code.isin(list(sold_as)))
	).run(as_dict=True)

	profile = {}
	for row in rows:
		if not row.posting_time:
			continue
		hour = get_time(row.posting_time).hour
		signed = -abs(flt(row.qty)) if cint(row.is_return) else flt(row.qty)
		for item_code, per_unit in sold_as[row.item_code].items():
			item_hours = profile.setdefault(item_code, {})
			item_hours[hour] = item_hours.get(hour, 0.0) + signed * per_unit
	return profile


def block_windows(blocks: list[dict]) -> list[tuple[str, int, int]]:
	"""Return (name, start_minute, end_minute) windows covering the whole day.

	Blocks must be ordered by sequence. A block starts at its own due_time (the
	first block at midnight) and ends at the next block's due_time. The last
	block ends at the end of the day.
	"""
	dues = [_minute_of(block["due_time"]) for block in blocks]
	windows = []
	for index, block in enumerate(blocks):
		start = 0 if index == 0 else dues[index]
		end = dues[index + 1] if index + 1 < len(blocks) else DAY_MINUTES
		windows.append((block["name"], start, end))
	return windows


def split_by_windows(hour_qty: dict[int, float], blocks: list[dict]) -> dict[str, float]:
	"""Sum hourly quantities into the block window holding each hour's midpoint."""
	windows = block_windows(blocks)
	totals = {name: 0.0 for name, _start, _end in windows}
	for hour, qty in hour_qty.items():
		midpoint = hour * 60 + 30
		for name, start, end in windows:
			if start <= midpoint < end:
				totals[name] += float(qty)
				break
	return totals


def shares_from_quantities(qty_by_block: dict[str, float], blocks: list[dict]) -> dict[str, float]:
	"""Return each block's demand share; shares sum to 1.0.

	Sold quantities win when any are positive. Otherwise demand_share_percent of
	these blocks is used, and an equal split when those are all 0.
	"""
	names = [block["name"] for block in blocks]
	if not names:
		return {}

	sold = {name: max(float(qty_by_block.get(name, 0.0)), 0.0) for name in names}
	if sum(sold.values()) > 0:
		return _normalise(names, sold)

	percent = {
		block["name"]: max(float(block.get("demand_share_percent") or 0), 0.0) for block in blocks
	}
	if sum(percent.values()) > 0:
		return _normalise(names, percent)

	return _normalise(names, {name: 1.0 for name in names})


def _item_shares(blocks: list[dict], hour_qty: dict[int, float]) -> list[dict]:
	"""Return ordered {block, share} rows for one item's blocks."""
	shares = shares_from_quantities(split_by_windows(hour_qty, blocks), blocks)
	return [{"block": block["name"], "share": shares[block["name"]]} for block in blocks]


def _resolve_item_blocks(department_blocks: list[dict], selected: set[str]) -> list[dict]:
	"""Return the item's selected blocks in sequence order, or the first block if none."""
	if not department_blocks:
		return []
	chosen = [block for block in department_blocks if block["name"] in selected]
	return chosen or department_blocks[:1]


def _selected_blocks_by_item(branch: str, item_codes: list[str]) -> dict[str, set[str]]:
	"""Return {item_code: {block names}} from active item configurations of a branch."""
	if not item_codes:
		return {}

	configs = frappe.get_all(
		IPC_DOCTYPE,
		filters={"branch": branch, "active": 1, "item": ["in", list(item_codes)]},
		fields=["name", "item"],
	)
	if not configs:
		return {}

	item_by_config = {config.name: config.item for config in configs}
	child_rows = frappe.get_all(
		ITEM_BLOCK_DOCTYPE,
		filters={"parenttype": IPC_DOCTYPE, "parent": ["in", list(item_by_config)]},
		fields=["parent", "production_block"],
	)

	selected = {}
	for row in child_rows:
		selected.setdefault(item_by_config[row.parent], set()).add(row.production_block)
	return selected


def _normalise(names: list[str], weights: dict[str, float]) -> dict[str, float]:
	"""Scale positive weights to shares; the last block takes the rounding remainder."""
	total = sum(weights[name] for name in names)
	shares = {name: weights[name] / total for name in names[:-1]}
	shares[names[-1]] = max(1.0 - sum(shares.values()), 0.0)
	return shares


def _minute_of(value: datetime.time) -> int:
	"""Return minutes since midnight."""
	return value.hour * 60 + value.minute


def decode_snapshot(snapshot) -> dict:
	"""Return an approval snapshot as a dict; accepts the JSON string form too."""
	if isinstance(snapshot, str):
		return json.loads(snapshot)
	return dict(snapshot or {})


def expand_bundle_rows(snapshot, branch: str, company: str | None = None) -> dict:
	"""The snapshot with each Bundle row replaced by rows for its components.

	Blocks split Pre-Produced items by their own block selection, including items
	sold inside a Product Bundle. The same item from several rows is summed. A
	component without an active configuration is left out; the compile of the
	original snapshot reports it as a blocker.
	"""
	from ury.ury.api.ury_production_context import resolve_production_context

	snapshot = decode_snapshot(snapshot)
	merged = {}

	def add(row, seen):
		item_code = row.get("item_code")
		if row.get("production_policy") != "BUNDLE" or item_code in seen:
			key = (item_code, row.get("department"), row.get("production_policy"), row.get("bom"))
			if key in merged:
				merged[key]["qty"] += flt(row.get("qty"))
			else:
				merged[key] = dict(row, qty=flt(row.get("qty")))
			return
		context = resolve_production_context(item_code, branch, company=company) or {}
		if not context.get("product_bundle"):
			return
		for child in frappe.get_all(
			"Product Bundle Item",
			filters={"parent": context["product_bundle"]},
			fields=["item_code", "qty"],
			order_by="idx asc",
		):
			child_context = resolve_production_context(child.item_code, branch, company=company)
			if not child_context:
				continue
			add(
				{
					"item_code": child.item_code,
					"qty": flt(child.qty) * flt(row.get("qty")),
					"production_policy": child_context.get("production_policy"),
					"bom": child_context.get("bom"),
					"department": child_context.get("department"),
					"production_unit": child_context.get("production_unit"),
					"stock_uom": frappe.db.get_value("Item", child.item_code, "stock_uom"),
				},
				seen | {item_code},
			)

	for row in snapshot.get("items") or []:
		add(row, frozenset())
	return dict(snapshot, items=list(merged.values()))


def _sold_as(item_codes) -> dict[str, dict[str, float]]:
	"""{sold item: {wanted item: quantity per sold unit}}: itself and bundles holding it."""
	sold_as = {code: {code: 1.0} for code in item_codes}
	Bundle = frappe.qb.DocType("Product Bundle")
	Child = frappe.qb.DocType("Product Bundle Item")
	rows = (
		frappe.qb.from_(Child)
		.inner_join(Bundle)
		.on(Bundle.name == Child.parent)
		.select(Bundle.new_item_code, Child.item_code, Child.qty)
		.where(Bundle.disabled == 0)
		.where(Child.item_code.isin(list(item_codes)))
	).run(as_dict=True)
	for row in rows:
		parts = sold_as.setdefault(row.new_item_code, {})
		parts[row.item_code] = parts.get(row.item_code, 0.0) + flt(row.qty)
	return sold_as


def is_block_plan(production_plan) -> bool:
	"""True when the Production Plan (by name) is the plan of one URY Production Block."""
	if not production_plan:
		return False
	return bool(frappe.db.get_value(PLAN_DOCTYPE, production_plan, PLAN_BLOCK_FIELD))


def plan_snapshot(production_plan) -> dict:
	"""The Sales Plan approval snapshot narrowed to one plan's own quantities.

	Only direct targets have a snapshot row. A pure sub-assembly is absent here
	and is re-derived by the compiler from its parents.
	"""
	plan = frappe.get_doc(PLAN_DOCTYPE, production_plan)
	snapshot = _expanded_snapshot(plan.get(PLAN_SALES_PLAN_FIELD))

	planned = {}
	for row in plan.get("po_items"):
		planned[row.item_code] = flt(planned.get(row.item_code)) + flt(row.planned_qty)

	first_row_by_item = {}
	for row in snapshot.get("items") or []:
		first_row_by_item.setdefault(row.get("item_code"), row)

	items = [
		dict(first_row_by_item[item_code], qty=qty)
		for item_code, qty in planned.items()
		if item_code in first_row_by_item
	]
	return dict(snapshot, items=items)


def _expanded_snapshot(sales_plan) -> dict:
	"""A Sales Plan's approval snapshot with bundle rows expanded."""
	plan = frappe.db.get_value(
		SALES_PLAN_DOCTYPE, sales_plan, ["approval_snapshot", "branch", "company"], as_dict=True
	)
	return expand_bundle_rows(plan.approval_snapshot, plan.branch, plan.company)


def compile_plan_bucket(sales_plan_doc, department, production_plan, apply_quantities=True):
	"""One department's bucket for a Production Plan, compiled from its own snapshot.

	Compiled without stock offsets or carried shortfalls: planned_qty is already
	the final quantity, so subtracting stock again would count it twice.
	Returns ``(bucket, blockers)`` in the shape of the department bucket helpers.
	"""
	# Local imports: the compiler and quantities modules import this package's siblings.
	from ury.ury.api.ury_production_plan_quantities import apply_production_plan_quantities
	from ury.ury.api.ury_production_target_compiler import compile_production_targets

	departments, blockers = compile_production_targets(
		plan_snapshot(production_plan),
		sales_plan_doc.get("branch"),
		sales_plan_doc.get("company"),
	)
	bucket = departments.get(department) or {"warehouse": None, "targets": [], "external_receipt_targets": []}
	if apply_quantities:
		bucket = apply_production_plan_quantities(bucket, production_plan)
	return bucket, blockers


# --- Release gate and refresh (WP8) ----------------------------------------------
# Sibling API modules are imported locally: they import this module at load time.

PLAN_HASH_FIELD = "custom_ury_snapshot_hash"
PLAN_DEPARTMENT_FIELD = "custom_ury_department"
PLAN_WAREHOUSE_FIELD = "custom_ury_department_warehouse"
PLAN_OVERRIDE_FIELD = "custom_ury_release_override_reason"
PLAN_REFRESHED_FIELD = "custom_ury_block_refreshed_at"
PLAN_STOCK_OFFSET_FIELD = "custom_ury_stock_offset"
PLAN_ITEM_DEMAND_FIELD = "custom_ury_block_demand"
PLAN_ITEM_SIZING_FIELDS = (
	"custom_ury_suggested_qty",
	"custom_ury_block_demand",
	"custom_ury_carried_shortfall",
	"custom_ury_usable_stock",
	"custom_ury_net_qty",
	"custom_ury_rounded_qty",
	"custom_ury_minimum_applied",
)
DEPARTMENT_DOCTYPE = "URY Production Department"
HARD_ENFORCEMENT = "Hard"


def assert_department_head(plan_doc):
	"""Refuse a Draft quantity edit unless the user is the block's department manager.

	Administrator is always allowed. Department plans (no block) are not checked.
	"""
	if not plan_doc.get(PLAN_BLOCK_FIELD):
		return
	manager = frappe.db.get_value(DEPARTMENT_DOCTYPE, plan_doc.get(PLAN_DEPARTMENT_FIELD), "department_manager")
	user = frappe.session.user
	if user == "Administrator" or (manager and user == manager):
		return
	frappe.throw(
		_("Only the department manager ({0}) can act on block plan {1}.").format(
			manager or _("not set"), plan_doc.name
		),
		frappe.PermissionError,
	)


def assert_can_submit_plan(plan_doc):
	"""Refuse a block plan action unless the user may submit this Production Plan."""
	frappe.has_permission(PLAN_DOCTYPE, "submit", doc=plan_doc, throw=True)


def compute_release_at(plan_date, due_time, lead_minutes):
	"""Release moment of a block: its due time on plan_date, less the lead time."""
	due = datetime.datetime.combine(getdate(plan_date), get_time(due_time))
	return due - datetime.timedelta(minutes=cint(lead_minutes))


def previous_block_plan(blocks, sequence, plans_by_block):
	"""Live plan of the nearest lower-sequence block that has one, or None.

	``blocks`` is a list of ``{"name", "sequence"}`` dicts; ``plans_by_block``
	maps a block name to its live plan row. Blocks without a plan are skipped.
	"""
	earlier = [block for block in blocks if cint(block["sequence"]) < cint(sequence)]
	for block in sorted(earlier, key=lambda block: cint(block["sequence"]), reverse=True):
		if block["name"] in plans_by_block:
			return plans_by_block[block["name"]]
	return None


def release_status(plan_doc, now=None):
	"""Whether a block plan may be submitted now, and the reasons it may not.

	An unsubmitted previous block plan always blocks. The release time blocks
	until it is reached.
	"""
	gate = _gate(plan_doc, now)
	previous = gate["previous_plan"]
	reasons = []
	if gate["previous_open"]:
		reasons.append(_("Previous block plan {0} is not submitted.").format(previous.name))
	elif _needs_refresh(plan_doc, gate):
		reasons.append(_("Refresh quantities before submitting."))
	if gate["too_early"]:
		reasons.append(_("Not released before {0}.").format(format_datetime(gate["release_at"])))
	return {
		"releasable": not reasons,
		"reasons": reasons,
		"release_at": gate["release_at"],
		"previous_plan": previous.name if previous else None,
	}


def _needs_refresh(plan_doc, gate):
	"""A later block must be refreshed before submit.

	Refresh needs the previous block submitted. A refresh made before the
	previous block's due time is stale only once that due time has passed,
	since the carry has opened after it. Before then it is current (carry 0),
	so an early release can go through. The first block (no previous plan) is
	sized at lock.
	"""
	if gate["previous_plan"] is None:
		return False
	refreshed = plan_doc.get(PLAN_REFRESHED_FIELD)
	if not refreshed:
		return True
	carry_opens_at = gate["carry_opens_at"]
	if carry_opens_at is None or gate["now"] < carry_opens_at:
		return False
	return get_datetime(refreshed) < carry_opens_at


def check_block_release(doc, method=None):
	"""Production Plan before_submit: a block plan runs in order and at its release time.

	The previous-block rule has no override. The time rule is lifted by a
	non-empty ``custom_ury_release_override_reason``, recorded as a Comment.
	"""
	if not doc.get(PLAN_BLOCK_FIELD):
		return
	# Same live check as the Board submit path, so a stale Draft is refused on Desk too.
	from ury.ury.api.ury_chef_ui import _assert_live

	_assert_live(doc)
	gate = _gate(doc)
	if gate["previous_open"]:
		frappe.throw(
			_("Block plan {0} is refused: previous block plan {1} is not submitted.").format(
				doc.name, gate["previous_plan"].name
			),
			frappe.ValidationError,
		)
	if _needs_refresh(doc, gate):
		frappe.throw(
			_("Block plan {0} is refused: refresh its quantities first, so they include the previous block's result.").format(
				doc.name
			),
			frappe.ValidationError,
		)
	if not gate["too_early"]:
		return
	reason = (doc.get(PLAN_OVERRIDE_FIELD) or "").strip()
	if not reason:
		frappe.throw(
			_("Block plan {0} is not released before {1}. Give an override reason to release early.").format(
				doc.name, format_datetime(gate["release_at"])
			),
			frappe.ValidationError,
		)
	doc.add_comment("Comment", _("Released early: {0}").format(reason))


def refresh_block_plan(production_plan):
	"""Rebuild a Draft block plan from stock, carried shortfall and sales as they stand now.

	Called at release time so quantities reflect the moment of release. Returns
	the rebuilt rows and the release status.
	"""
	from ury.ury.api.ury_production_stock_offset import encode as encode_offsets

	plan = frappe.get_doc(PLAN_DOCTYPE, production_plan)
	if not plan.get(PLAN_BLOCK_FIELD):
		frappe.throw(_("{0} is not a block plan.").format(production_plan), frappe.ValidationError)
	if cint(plan.docstatus) != 0:
		frappe.throw(
			_("{0} is not a Draft; only Draft block plans can be refreshed.").format(production_plan),
			frappe.ValidationError,
		)
	assert_can_submit_plan(plan)

	sales_plan_doc = frappe.get_doc(SALES_PLAN_DOCTYPE, plan.get(PLAN_SALES_PLAN_FIELD))
	now = now_datetime()
	gate = _gate(plan, now)
	# The carried shortfall is only known once the previous block is submitted;
	# refreshing earlier would freeze an incomplete picture.
	if gate["previous_open"]:
		frappe.throw(
			_("Submit previous block plan {0} before refreshing {1}.").format(
				gate["previous_plan"].name, production_plan
			),
			frappe.ValidationError,
		)
	snapshot = _demand_snapshot(plan)
	plan_date = sales_plan_doc.get("plan_date")
	carried = carry_walk(gate["earlier_plans"], plan.get(PLAN_WAREHOUSE_FIELD), plan_date, now)[0]
	for key, qty in _sales_running_ahead(plan, sales_plan_doc, snapshot, gate["earlier_plans"]).items():
		carried[key] = flt(carried.get(key)) + qty

	bucket, offsets = _compile_refresh(snapshot, plan, sales_plan_doc, carried)
	before = _planned_by_item(plan)
	_replace_po_items(plan, bucket, sales_plan_doc.get("plan_date"))
	plan.set(PLAN_STOCK_OFFSET_FIELD, encode_offsets(offsets, warehouse=bucket.get("warehouse")))
	plan.set(PLAN_REFRESHED_FIELD, now)
	plan.save()
	_comment_refresh(plan, before)

	status = release_status(plan, now)
	return {
		"production_plan": plan.name,
		"rows": [_row_summary(row) for row in plan.get("po_items")],
		"release": dict(status, release_at=status["release_at"].isoformat()),
	}


def _gate(plan_doc, now=None):
	"""Inputs shared by the release rules: earlier live plans and the release moment."""
	block = _block_row(plan_doc.get(PLAN_BLOCK_FIELD))
	blocks = get_department_blocks(block["department"])
	live = _live_plans_by_block(plan_doc, [item["name"] for item in blocks])
	plan_date = frappe.db.get_value(SALES_PLAN_DOCTYPE, plan_doc.get(PLAN_SALES_PLAN_FIELD), "plan_date")
	release_at = compute_release_at(plan_date, block["due_time"], block["release_lead_minutes"])
	previous = previous_block_plan(blocks, block["sequence"], live)
	earlier = [item for item in blocks if cint(item["sequence"]) < block["sequence"]]
	now = now or now_datetime()
	return {
		"now": now,
		"release_at": release_at,
		"previous_plan": previous,
		"previous_open": previous is not None and cint(previous.docstatus) != 1,
		"carry_opens_at": _carry_opens_at(previous, plan_date) if previous is not None else None,
		"earlier_plans": [live[item["name"]] for item in earlier if item["name"] in live],
		"too_early": now < release_at,
	}


def _carry_opens_at(previous, plan_date):
	"""Moment the previous block's shortfall may carry: its own due time on plan_date."""
	previous_block = _block_row(previous[PLAN_BLOCK_FIELD])
	return datetime.datetime.combine(getdate(plan_date), previous_block["due_time"])


def _block_row(block_name):
	if not block_name:
		frappe.throw(_("{0} is not a block plan.").format(block_name), frappe.ValidationError)
	row = frappe.db.get_value(
		BLOCK_DOCTYPE,
		block_name,
		["department", "sequence", "due_time", "release_lead_minutes"],
		as_dict=True,
	)
	if not row:
		frappe.throw(_("URY Production Block {0} does not exist.").format(block_name), frappe.DoesNotExistError)
	return {
		"department": row.department,
		"sequence": cint(row.sequence),
		"due_time": get_time(row.due_time),
		"release_lead_minutes": cint(row.release_lead_minutes),
	}


def _live_plans_by_block(plan_doc, block_names):
	"""Newest live plan per block, for the same Sales Plan and snapshot hash."""
	if not block_names:
		return {}
	rows = frappe.get_all(
		PLAN_DOCTYPE,
		filters={
			PLAN_SALES_PLAN_FIELD: plan_doc.get(PLAN_SALES_PLAN_FIELD),
			PLAN_HASH_FIELD: plan_doc.get(PLAN_HASH_FIELD),
			PLAN_BLOCK_FIELD: ["in", block_names],
			"docstatus": ["<", 2],
		},
		fields=["name", "docstatus", PLAN_BLOCK_FIELD],
		order_by="creation desc",
	)
	by_block = {}
	for row in rows:
		by_block.setdefault(row[PLAN_BLOCK_FIELD], row)
	return by_block


def _demand_snapshot(plan_doc):
	"""The Sales Plan snapshot narrowed to this block's demand.

	A Pre-Produced row carries its block share in custom_ury_block_demand; other
	rows keep their planned quantity. Items absent from the snapshot are skipped,
	as in plan_snapshot, so sub-assemblies are re-derived by the compiler.
	"""
	snapshot = _expanded_snapshot(plan_doc.get(PLAN_SALES_PLAN_FIELD))
	demand = {}
	for row in plan_doc.get("po_items"):
		block_demand = flt(row.get(PLAN_ITEM_DEMAND_FIELD))
		qty = block_demand if block_demand > 0 else flt(row.planned_qty)
		demand[row.item_code] = flt(demand.get(row.item_code)) + qty

	first_row_by_item = {}
	for row in snapshot.get("items") or []:
		first_row_by_item.setdefault(row.get("item_code"), row)
	items = [
		dict(first_row_by_item[code], qty=qty)
		for code, qty in demand.items()
		if code in first_row_by_item and qty > 0
	]
	return dict(snapshot, items=items)


def carry_walk(plans, warehouse, plan_date, now=None):
	"""Walk earlier block plans in sequence order and settle their carried shortfalls.

	A submitted plan's ``planned - produced`` per finished item is a source that
	opens at that block's own due time on ``plan_date``; with ``now`` only the
	sources open by then count. Each plan's own ``custom_ury_carried_shortfall``
	is taken from the oldest sources first, but only from those already open when
	that plan was refreshed. The field also holds sales running ahead, so without
	that check a plan released early would seem to take a shortfall it never saw.
	A source no block took stays in the pool for the next one. Returns
	``(pool, taken)``: ``pool`` is what no block took yet, ``taken[plan_name]``
	what later blocks took from that plan, both keyed by ``(item_code, warehouse)``.
	"""
	sources = []
	taken = {}
	for plan in plans:
		refreshed, block = frappe.db.get_value(PLAN_DOCTYPE, plan["name"], [PLAN_REFRESHED_FIELD, PLAN_BLOCK_FIELD])
		short, carried = {}, {}
		for row in frappe.get_all(
			PLAN_ITEM_DOCTYPE,
			filters={"parenttype": PLAN_DOCTYPE, "parent": plan["name"]},
			fields=["item_code", "warehouse", "planned_qty", "produced_qty", "custom_ury_carried_shortfall"],
		):
			key = (row.item_code, row.warehouse or warehouse)
			carried[key] = flt(carried.get(key)) + flt(row.custom_ury_carried_shortfall)
			gap = max(0.0, flt(row.planned_qty) - flt(row.produced_qty))
			if gap > 0:
				short[key] = flt(short.get(key)) + gap
		for key, qty in carried.items():
			for source in sources:
				if qty <= 0:
					break
				if source["key"] != key or source["left"] <= 0:
					continue
				if not refreshed or get_datetime(refreshed) < source["opens_at"]:
					continue
				take = min(qty, source["left"])
				source["left"] -= take
				qty -= take
				by_key = taken.setdefault(source["plan"], {})
				by_key[key] = flt(by_key.get(key)) + take
		if cint(plan["docstatus"]) != 1 or not short:
			continue
		opens_at = _carry_opens_at({PLAN_BLOCK_FIELD: block}, plan_date)
		if now is None or now >= opens_at:
			sources.extend(
				{"plan": plan["name"], "key": key, "left": gap, "opens_at": opens_at} for key, gap in short.items()
			)
	pool = {}
	for source in sources:
		if source["left"] > 0:
			pool[source["key"]] = flt(pool.get(source["key"])) + source["left"]
	return pool, taken


def _sales_running_ahead(plan_doc, sales_plan_doc, snapshot, earlier_plans):
	"""Sales above what earlier blocks planned, keyed by (item, warehouse).

	Applies only when the Sales Plan lets sales run ahead of plan. Earlier
	blocks planned their share in custom_ury_block_demand.
	"""
	if (sales_plan_doc.get("enforcement_mode") or HARD_ENFORCEMENT) == HARD_ENFORCEMENT:
		return {}
	planned = _earlier_demand(earlier_plans)
	# Only items an earlier block planned have a baseline to run ahead of; the
	# first block, or an item new to this block, would otherwise count every sale.
	codes = [
		code
		for code in dict.fromkeys(row.get("item_code") for row in snapshot.get("items") or [])
		if flt(planned.get(code)) > 0
	]
	if not codes:
		return {}
	sold =_pos_sold_by_item(
		sales_plan_doc.get("branch"), sales_plan_doc.get("company"), sales_plan_doc.get("plan_date"), codes
	)
	warehouse = plan_doc.get(PLAN_WAREHOUSE_FIELD)
	ahead = {}
	for code in codes:
		extra = flt(sold.get(code)) - flt(planned.get(code))
		if extra > 0:
			ahead[(code, warehouse)] = extra
	return ahead


def _pos_sold_by_item(branch, company, plan_date, item_codes):
	"""Net POS quantity sold per item on plan_date in the branch; returns are negative."""
	if not item_codes:
		return {}
	PInv = frappe.qb.DocType("POS Invoice")
	PItem = frappe.qb.DocType("POS Invoice Item")
	sold_as = _sold_as(item_codes)
	rows = (
		frappe.qb.from_(PItem)
		.inner_join(PInv)
		.on(PInv.name == PItem.parent)
		.select(PItem.item_code, PItem.qty, PInv.is_return)
		.where(PInv.docstatus == 1)
		.where(PInv.status.isin(["Paid", "Consolidated"]))
		.where(PInv.branch == branch)
		.where(PInv.company == company)
		.where(PInv.posting_date == getdate(plan_date))
		.where(PItem.item_code.isin(list(sold_as)))
	).run(as_dict=True)

	sold = {}
	for row in rows:
		signed = -abs(flt(row.qty)) if cint(row.is_return) else flt(row.qty)
		for item_code, per_unit in sold_as[row.item_code].items():
			sold[item_code] = flt(sold.get(item_code)) + signed * per_unit
	return sold


def _earlier_demand(plans):
	"""Block demand already planned per item by the given plans."""
	names = [plan.name for plan in plans]
	if not names:
		return {}
	demand = {}
	rows = frappe.get_all(
		PLAN_ITEM_DOCTYPE,
		filters={"parenttype": PLAN_DOCTYPE, "parent": ["in", names]},
		fields=["item_code", PLAN_ITEM_DEMAND_FIELD],
	)
	for row in rows:
		demand[row.item_code] = flt(demand.get(row.item_code)) + flt(row.get(PLAN_ITEM_DEMAND_FIELD))
	return demand


def _compile_refresh(snapshot, plan_doc, sales_plan_doc, carried):
	"""The plan department's bucket with stock measured now and carried shortfall applied."""
	from ury.ury.api.ury_production_stock_offset import measure_offsets
	from ury.ury.api.ury_production_target_compiler import compile_production_targets

	branch = sales_plan_doc.get("branch")
	company = sales_plan_doc.get("company")
	discovered, _blockers = compile_production_targets(snapshot, branch, company)
	offsets = measure_offsets(discovered, company)
	departments, _blockers = compile_production_targets(
		snapshot, branch, company, stock_offsets=offsets, carried_shortfalls=carried
	)
	return departments.get(plan_doc.get(PLAN_DEPARTMENT_FIELD)) or {}, offsets


def _replace_po_items(plan_doc, bucket, plan_date):
	"""Rebuild po_items as creation does; raises before any change when nothing is left."""
	from ury.ury.api.ury_production_plan_quantities import target_key
	from ury.ury.api.ury_sales_plan_production_plan import (
		_creation_quantities,
		_target_to_production_plan_item,
	)

	targets = bucket.get("targets") or []
	quantities = _creation_quantities(targets, bucket.get("warehouse"))
	rows = [
		_target_to_production_plan_item(target, plan_date, quantities[target_key(target)])
		for target in targets
		if quantities[target_key(target)] > 0
	]
	if not rows:
		frappe.throw(
			_("Nothing to produce in {0}; the plan is unchanged.").format(plan_doc.name),
			frappe.ValidationError,
		)
	plan_doc.set("po_items", [])
	for row in rows:
		plan_doc.append("po_items", row)


def _planned_by_item(plan_doc):
	planned = {}
	for row in plan_doc.get("po_items"):
		planned[row.item_code] = flt(planned.get(row.item_code)) + flt(row.planned_qty)
	return planned


def _comment_refresh(plan_doc, before):
	"""Record old -> new planned quantity per item on the plan."""
	after = _planned_by_item(plan_doc)
	changes = [
		"{0} {1} -> {2}".format(code, frappe.format(before.get(code, 0.0)), frappe.format(after.get(code, 0.0)))
		for code in sorted(set(before) | set(after))
		if abs(before.get(code, 0.0) - after.get(code, 0.0)) > 1e-9
	]
	plan_doc.add_comment(
		"Info",
		_("Refreshed: {0} [department {1}]").format(
			"; ".join(changes) or _("no quantity change"), plan_doc.get(PLAN_DEPARTMENT_FIELD)
		),
	)


def _row_summary(row):
	summary = {"item_code": row.item_code, "planned_qty": flt(row.planned_qty)}
	summary.update({field: row.get(field) for field in PLAN_ITEM_SIZING_FIELDS})
	return summary
