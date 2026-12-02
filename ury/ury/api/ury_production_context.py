"""Single authoritative resolver for branch-scoped item production context."""

from contextlib import contextmanager
from copy import deepcopy

import frappe

from ury.ury.api.ury_production_validation import normalize_production_policy


DOCTYPE = "URY Item Production Configuration"
_CACHE_ATTRIBUTE = "ury_production_context_cache"


@contextmanager
def production_context_cache():
	existing = getattr(frappe.local, _CACHE_ATTRIBUTE, None)
	if existing is not None:
		yield existing
		return

	cache = {}
	setattr(frappe.local, _CACHE_ATTRIBUTE, cache)
	try:
		yield cache
	finally:
		delattr(frappe.local, _CACHE_ATTRIBUTE)


@frappe.whitelist()
def resolve_production_context(item, branch, company=None, department=None):
	cache = getattr(frappe.local, _CACHE_ATTRIBUTE, None)
	key = (item, branch, company, department)
	if cache is not None and key in cache:
		return deepcopy(cache[key])

	context = _resolve_production_context(item, branch, company, department)
	if cache is not None:
		cache[key] = deepcopy(context)
		return deepcopy(context)
	return context


def _resolve_production_context(item, branch, company=None, department=None):
	"""Return one active, branch-scoped production context or ``None``."""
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
