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
_LOOKUP_MEMO_ATTR = "ury_production_lookup_memo"


@contextmanager
def production_context_memo():
	"""Reuse resolved production contexts until the block exits. Nested blocks share the outer memo."""
	if getattr(frappe.local, _MEMO_ATTR, None) is not None:
		yield
		return
	setattr(frappe.local, _MEMO_ATTR, {})
	setattr(frappe.local, _LOOKUP_MEMO_ATTR, {})
	try:
		yield
	finally:
		setattr(frappe.local, _MEMO_ATTR, None)
		setattr(frappe.local, _LOOKUP_MEMO_ATTR, None)


def request_doc(doctype, name):
	"""`frappe.get_doc(doctype, name)`, loaded once inside `production_context_memo()`.

	Callers must treat the document as read-only: it is shared by every caller
	in the block.
	"""
	return memoized_lookup(("doc", doctype, name), lambda: frappe.get_doc(doctype, name))


def remember_doc(doc):
	"""Make `request_doc` return `doc` (already loaded and current) inside the block."""
	memo = getattr(frappe.local, _LOOKUP_MEMO_ATTR, None)
	if memo is not None and doc and doc.name:
		memo[("doc", doc.doctype, doc.name)] = doc


def memoized_lookup(key, compute):
	"""`compute()` once per `key` inside `production_context_memo()`, else every call.

	For small configuration reads repeated per order line (production unit and
	department `enabled`, doctype existence) that cannot change within the
	block.
	"""
	memo = getattr(frappe.local, _LOOKUP_MEMO_ATTR, None)
	if memo is None:
		return compute()
	if key not in memo:
		memo[key] = compute()
	return memo[key]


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


_CONTEXT_FIELDS = [
	"name", "item", "branch", "department", "production_unit",
	"production_policy", "bom", "direct_retail_warehouse",
	"controlled_by_sales_plan", "allow_over_plan_sale", "availability_mode",
	"product_bundle", "sourcing_mode", "external_receiving_warehouse", "minimum_production_qty",
]


def prefetch_production_contexts(items, branch):
	"""Resolve the unfiltered context of every item in `items` with batched reads.

	Fills the memo exactly as one `resolve_production_context(item, branch)`
	call per item would, so later lookups in the block (any company or
	department) are answered from it. Does nothing outside
	`production_context_memo()`.
	"""
	memo = getattr(frappe.local, _MEMO_ATTR, None)
	if memo is None or not branch:
		return
	items = [item for item in dict.fromkeys(items or []) if item and (item, branch, None, None) not in memo]
	if not items:
		return
	rows_by_item = {}
	for row in frappe.get_all(
		DOCTYPE,
		fields=_CONTEXT_FIELDS,
		filters={"item": ["in", items], "branch": branch, "active": 1},
	):
		rows_by_item.setdefault(row.item, []).append(row)
	single = [rows[0] for rows in rows_by_item.values() if len(rows) == 1]
	contexts = {row.item: row for row in _complete_contexts(single, branch)}
	for item in items:
		memo[(item, branch, None, None)] = contexts.get(item)


def _resolve_production_context(item, branch, company=None, department=None):
	if not item or not branch:
		return None

	filters = {"item": item, "branch": branch, "active": 1}
	if department:
		filters["department"] = department

	rows = frappe.get_all(DOCTYPE, fields=_CONTEXT_FIELDS, filters=filters, limit=2)
	if len(rows) != 1:
		return None

	contexts = _complete_contexts(rows, branch)
	if not contexts:
		return None
	row = contexts[0]
	if company and row.company and company != row.company:
		return None
	return row


def _complete_contexts(rows, branch):
	"""Add warehouse, disabled flags and company to configuration rows of one branch.

	Rows without a recognised production policy are dropped. The linked
	production units and departments are read in one query each.
	"""
	rows = [frappe._dict(row) for row in rows]
	for row in rows:
		row.production_policy = normalize_production_policy(row.get("production_policy"))
	rows = [row for row in rows if row.production_policy]
	if not rows:
		return []

	unit_names = sorted({row.production_unit for row in rows if row.get("production_unit")})
	department_names = sorted({row.department for row in rows if row.get("department")})
	units = {
		unit["name"]: unit
		for unit in frappe.get_all(
			"URY Production Unit",
			filters={"name": ["in", unit_names]},
			fields=["name", "warehouse", "enabled"],
		)
	} if unit_names else {}
	departments = {
		department["name"]: department
		for department in frappe.get_all(
			"URY Production Department",
			filters={"name": ["in", department_names]},
			fields=["name", "department_warehouse", "enabled"],
		)
	} if department_names else {}
	company = frappe.db.get_value("Branch", branch, "company")

	for row in rows:
		unit = units.get(row.get("production_unit")) or {}
		department = departments.get(row.get("department")) or {}
		# D13: the Department Warehouse is the PRE_PRODUCED stock authority.
		# `direct_retail_warehouse` is for DIRECT_RETAIL goods only (bought in,
		# not prepared -- water bottles, sodas). A PRE_PRODUCED item's finished
		# goods live in its department warehouse, so manufacturing output
		# (Production Plan path and the batch-manufacture path alike) and POS
		# availability never read different warehouses. MTO issues components
		# from the production unit's warehouse (with the department warehouse as
		# a narrow fallback for older configurations).
		if row.production_policy == "PRE_PRODUCED":
			row.warehouse = department.get("department_warehouse")
		elif row.production_policy == "DIRECT_RETAIL":
			row.warehouse = row.get("direct_retail_warehouse")
		else:
			row.warehouse = unit.get("warehouse") or department.get("department_warehouse")
		# Derived from the linked records' own `enabled` field -- neither
		# `production_unit_disabled` nor `department_disabled` is a real column
		# on this doctype. Absence of a linked production_unit/department is
		# not itself a disabled state -- e.g. PRE_PRODUCED/DIRECT_RETAIL rows
		# have no production_unit at all. A link to a missing record reads as
		# disabled, as before.
		row.production_unit_disabled = (
			(0 if unit.get("enabled") else 1) if row.get("production_unit") else 0
		)
		row.department_disabled = (0 if department.get("enabled") else 1) if row.get("department") else 0
		row.company = company
	return rows
