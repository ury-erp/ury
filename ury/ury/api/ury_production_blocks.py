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
from frappe.utils import cint, flt, get_time, getdate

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
		.where(PItem.item_code.isin(list(item_codes)))
	).run(as_dict=True)

	profile = {}
	for row in rows:
		if not row.posting_time:
			continue
		hour = get_time(row.posting_time).hour
		signed = -abs(flt(row.qty)) if cint(row.is_return) else flt(row.qty)
		item_hours = profile.setdefault(row.item_code, {})
		item_hours[hour] = item_hours.get(hour, 0.0) + signed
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
	snapshot = decode_snapshot(
		frappe.db.get_value(SALES_PLAN_DOCTYPE, plan.get(PLAN_SALES_PLAN_FIELD), "approval_snapshot")
	)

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
