"""Single authoritative resolver for branch-scoped item production context."""

from contextlib import contextmanager

import frappe

from ury.ury.api.ury_production_validation import normalize_production_policy


DOCTYPE = "URY Item Production Configuration"

# Memo for `resolve_production_context`, active only inside
# `production_context_memo()`. `sync_order` resolves the same item's context
# 3-4 times per line (pricing warehouse, availability pre-check, availability,
# reservation). Not kept in Redis: department and production unit `enabled`
# and `availability_mode` are switched live, so a cached context could keep
# selling a disabled item. The memo ends with the block, which never spans a
# configuration change. See tracks/sa-sync-order-performance (Plan v3).
_MEMO_ATTR = "ury_production_context_memo"


@contextmanager
def production_context_memo():
	"""Reuse resolved production contexts until the block exits. Nested blocks share the outer memo."""
	if getattr(frappe.local, _MEMO_ATTR, None) is not None:
		yield
		return
	setattr(frappe.local, _MEMO_ATTR, {})
	try:
		yield
	finally:
		setattr(frappe.local, _MEMO_ATTR, None)


@frappe.whitelist()
def resolve_production_context(item, branch, company=None, department=None):
	"""Return one active, branch-scoped production context or ``None``."""
	memo = getattr(frappe.local, _MEMO_ATTR, None)
	if memo is None:
		return _resolve_production_context(item, branch, company, department)
	key = (item, branch, company, department)
	if key not in memo:
		found, row = _memo_match(memo, item, branch, company, department)
		memo[key] = row if found else _resolve_production_context(item, branch, company, department)
	row = memo[key]
	# A copy, so a caller that mutates its context cannot change the memo.
	return frappe._dict(row) if row is not None else None


def _memo_match(memo, item, branch, company, department):
	"""(True, row) when a memoized row answers this lookup without a query, else (False, None).

	The unfiltered lookup (no department) is the one active row for the item
	and branch. A department-filtered lookup returns that same row when its
	department matches, and None otherwise; a company-scoped lookup returns it
	when its company matches. Only a resolved row is reused: a None for the
	unfiltered lookup can mean two active rows, which a department filter may
	still narrow to one.
	"""
	for (key_item, key_branch, _key_company, key_department), row in memo.items():
		if key_item != item or key_branch != branch or key_department or row is None:
			continue
		if company and row.get("company") and row.get("company") != company:
			return True, None
		if department and row.get("department") != department:
			# The department filter excludes the one active row.
			return True, None
		return True, row
	return False, None


def _resolve_production_context(item, branch, company=None, department=None):
	if not item or not branch:
		return None

	filters = {"item": item, "branch": branch, "active": 1}
	if department:
		filters["department"] = department

	rows = frappe.get_all(
		DOCTYPE,
		fields=[
			"name", "item", "branch", "department", "production_unit",
			"production_policy", "bom", "direct_retail_warehouse",
			"controlled_by_sales_plan", "allow_over_plan_sale", "availability_mode",
			"product_bundle", "sourcing_mode", "external_receiving_warehouse",
		],
		filters=filters,
		limit=2,
	)
	if len(rows) != 1:
		return None

	row = frappe._dict(rows[0])
	row.production_policy = normalize_production_policy(row.get("production_policy"))
	if not row.production_policy:
		return None
	# D13: the Department Warehouse is the PRE_PRODUCED stock authority.
	# `direct_retail_warehouse` is for DIRECT_RETAIL goods only (bought in,
	# not prepared -- water bottles, sodas). A PRE_PRODUCED item's finished
	# goods live in its department warehouse, so manufacturing output
	# (Production Plan path and the batch-manufacture path alike) and POS
	# availability never read different warehouses. MTO issues components
	# from the production unit's warehouse (with the department warehouse as
	# a narrow fallback for older configurations).
	if row.production_policy == "PRE_PRODUCED":
		row.warehouse = frappe.db.get_value(
			"URY Production Department", row.get("department"), "department_warehouse"
		)
	elif row.production_policy == "DIRECT_RETAIL":
		row.warehouse = row.get("direct_retail_warehouse")
	else:
		row.warehouse = frappe.db.get_value(
			"URY Production Unit", row.get("production_unit"), "warehouse"
		) or frappe.db.get_value(
			"URY Production Department", row.get("department"), "department_warehouse"
		)
	# Derived from the linked records' own `enabled` field -- neither
	# `production_unit_disabled` nor `department_disabled` is a real column
	# on this doctype, so they cannot come from the `frappe.get_all` row.
	# Absence of a linked production_unit/department is not itself a
	# disabled state -- e.g. PRE_PRODUCED/DIRECT_RETAIL rows have no
	# production_unit at all.
	if row.get("production_unit"):
		row.production_unit_disabled = (
			0
			if frappe.db.get_value("URY Production Unit", row.get("production_unit"), "enabled")
			else 1
		)
	else:
		row.production_unit_disabled = 0
	if row.get("department"):
		row.department_disabled = (
			0
			if frappe.db.get_value("URY Production Department", row.get("department"), "enabled")
			else 1
		)
	else:
		row.department_disabled = 0
	row.company = frappe.db.get_value("Branch", branch, "company")
	if company and row.company and company != row.company:
		return None
	return row
