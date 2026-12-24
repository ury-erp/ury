# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Which URY Production Departments a user may see and act on.

Used by the Chef UI (``ury.ury.api.ury_chef_ui``). Every read and every
action resolves the department from stored data and checks it here; a
department or branch sent by the client can only narrow the result.

Rules (track ``sa-chef-ui-production-queue``, decision D2):

- URY Manager, URY Admin, System Manager and Administrator are unrestricted.
- A user with Frappe User Permissions on ``URY Production Department`` sees
  exactly those departments.
- A user without such User Permissions sees every enabled department of the
  branches they belong to. Branches come from User Permissions on
  ``Branch`` when present, otherwise from the ``URY User`` rows on Branch.
- Results are always limited to enabled departments and, when a branch is
  given, to that branch.
"""

from __future__ import annotations

import frappe
from erpnext.stock import utils as stock_utils
from frappe import _

DEPARTMENT_DOCTYPE = "URY Production Department"
BRANCH_DOCTYPE = "Branch"

ELEVATED_ROLES = frozenset({"URY Manager", "URY Admin", "System Manager"})
DEPARTMENT_HEAD_ROLE = "URY Department Head"
CHEF_UI_ROLES = ELEVATED_ROLES | {DEPARTMENT_HEAD_ROLE}
# Roles that record stock for every department (URY Wastage, Stock Correction).
ALL_DEPARTMENT_STOCK_ROLES = ELEVATED_ROLES | {"Stock Manager", "Production Manager"}
# Records stock in every warehouse, whatever the user's Warehouse User Permissions are.
ALL_WAREHOUSE_ROLE = "URY Manager"
WAREHOUSE_FIELDS = {"URY Wastage": "warehouse", "Stock Correction": "set_warehouse"}


def is_elevated(user=None):
	user = user or frappe.session.user
	if user == "Administrator":
		return True
	return bool(ELEVATED_ROLES & set(frappe.get_roles(user)))


def has_chef_ui_access(user=None):
	user = user or frappe.session.user
	if user == "Administrator":
		return True
	return bool(CHEF_UI_ROLES & set(frappe.get_roles(user)))


def require_chef_ui_access(user=None):
	if not has_chef_ui_access(user):
		frappe.throw(_("You are not permitted to use the Chef UI."), frappe.PermissionError)


def _user_permission_values(user, doctype):
	"""Allowed names from Frappe User Permissions, or ``None`` if the user has
	no User Permission rows for ``doctype``."""
	rows = (frappe.permissions.get_user_permissions(user) or {}).get(doctype)
	if not rows:
		return None
	return {row.get("doc") if isinstance(row, dict) else row for row in rows} - {None}


def get_user_branches(user=None):
	"""Branches the user belongs to: Branch User Permissions if any, else the
	``URY User`` child rows on Branch."""
	user = user or frappe.session.user
	permitted = _user_permission_values(user, BRANCH_DOCTYPE)
	if permitted is not None:
		return sorted(permitted)
	rows = frappe.get_all(
		"URY User",
		filters={"user": user, "parenttype": BRANCH_DOCTYPE},
		pluck="parent",
		ignore_permissions=True,
	)
	return sorted(set(rows))


def get_allowed_departments(user=None, branch=None):
	"""Department names the user may access, or ``None`` when unrestricted.

	``None`` is returned only for elevated users and means "no department
	restriction" -- callers still apply ``branch`` themselves. For everyone
	else the result is a (possibly empty) sorted list of enabled departments,
	already limited to ``branch`` when one is given.
	"""
	user = user or frappe.session.user
	if is_elevated(user):
		return None

	filters = {"enabled": 1}
	permitted = _user_permission_values(user, DEPARTMENT_DOCTYPE)
	if permitted is not None:
		if not permitted:
			return []
		filters["name"] = ["in", sorted(permitted)]
	else:
		branches = get_user_branches(user)
		if not branches:
			return []
		filters["branch"] = ["in", branches]

	if branch:
		filters.setdefault("branch", branch)
		if isinstance(filters["branch"], list):
			if branch not in filters["branch"][1]:
				return []
			filters["branch"] = branch

	return sorted(
		frappe.get_all(DEPARTMENT_DOCTYPE, filters=filters, pluck="name", ignore_permissions=True)
	)


def assert_department_access(department, user=None):
	"""Raise ``frappe.PermissionError`` unless ``user`` may access ``department``."""
	if not department:
		frappe.throw(_("No Production Department is set on this record."), frappe.PermissionError)
	allowed = get_allowed_departments(user)
	if allowed is not None and department not in allowed:
		frappe.throw(
			_("You are not permitted to access Production Department {0}.").format(frappe.bold(department)),
			frappe.PermissionError,
		)


def is_department_restricted(user=None):
	"""True for a URY Department Head who holds no role covering every department."""
	user = user or frappe.session.user
	if user == "Administrator":
		return False
	roles = set(frappe.get_roles(user))
	return DEPARTMENT_HEAD_ROLE in roles and not (ALL_DEPARTMENT_STOCK_ROLES & roles)


def get_managed_departments(user=None, branch=None):
	"""Departments whose stock ``user`` may record, or ``None`` when unrestricted.

	Stricter than ``get_allowed_departments``: the user must be enabled, hold the
	URY Department Head role and be the ``department_manager`` of an enabled
	department. There is no fallback to the whole branch.
	"""
	user = user or frappe.session.user
	if user == "Administrator":
		return None
	roles = set(frappe.get_roles(user))
	if ALL_DEPARTMENT_STOCK_ROLES & roles:
		return None
	if DEPARTMENT_HEAD_ROLE not in roles or not frappe.get_cached_value("User", user, "enabled"):
		return []

	filters = {"enabled": 1, "department_manager": user}
	if branch:
		filters["branch"] = branch
	return sorted(
		frappe.get_all(DEPARTMENT_DOCTYPE, filters=filters, pluck="name", ignore_permissions=True)
	)


def assert_managed_department(department, user=None):
	"""Raise ``frappe.PermissionError`` unless ``user`` may record stock for ``department``."""
	if not department:
		frappe.throw(_("Select a Production Department."), title=_("Production Department Required"))
	managed = get_managed_departments(user)
	if managed is not None and department not in managed:
		frappe.throw(
			_("You are not the manager of Production Department {0}.").format(frappe.bold(department)),
			frappe.PermissionError,
		)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def department_query(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict | None = None
):
	"""Department link options on the Desk forms: only those the user may record stock for."""
	conditions = [["name", "like", f"%{txt}%"]]
	if is_department_restricted():
		conditions.append(["name", "in", get_managed_departments()])
	return frappe.get_list(
		DEPARTMENT_DOCTYPE,
		filters=conditions,
		fields=["name"],
		order_by="name",
		limit_start=start,
		limit_page_length=page_len,
		as_list=True,
	)


def records_every_warehouse(user=None):
	return ALL_WAREHOUSE_ROLE in frappe.get_roles(user or frappe.session.user)


def get_permitted_warehouses(user, doctype):
	"""Warehouses ``user`` may record stock in, or ``None`` when unrestricted.

	The warehouse fields ignore User Permissions so that a URY Manager reaches
	every warehouse. Everyone else keeps those limits through the hooks below;
	a department head is held to their department instead.
	"""
	if user == "Administrator" or records_every_warehouse(user):
		return None
	rows = (frappe.permissions.get_user_permissions(user) or {}).get("Warehouse")
	return frappe.permissions.get_allowed_docs_for_doctype(rows or [], doctype) or None


def get_incoming_rate(*args, **kwargs):
	return _erpnext_stock_lookup("get_incoming_rate")(*args, **kwargs)


def get_stock_balance(*args, **kwargs):
	return _erpnext_stock_lookup("get_stock_balance")(*args, **kwargs)


def _erpnext_stock_lookup(name):
	"""ERPNext refuses these lookups outside the user's Warehouse User Permissions.
	A URY Manager uses the variant without that check, where ERPNext has one."""
	lookup = getattr(stock_utils, name)
	return getattr(stock_utils, f"_{name}", lookup) if records_every_warehouse() else lookup


def validate_department_stock_entry(doc, warehouses):
	"""Hold a department head's Wastage or Stock Correction to their own
	department and its warehouse, whichever screen or API saved it."""
	if not is_department_restricted():
		return
	assert_managed_department(doc.department)
	if not doc.is_new():
		# The permission check sees the edited document, so a changed department
		# must not let a head take over another department's draft.
		assert_managed_department(frappe.db.get_value(doc.doctype, doc.name, "department"))
	department_warehouse = frappe.get_cached_value(DEPARTMENT_DOCTYPE, doc.department, "department_warehouse")
	for warehouse in warehouses:
		if warehouse != department_warehouse:
			frappe.throw(
				_("Warehouse {0} is not the warehouse of Production Department {1} ({2}).").format(
					frappe.bold(warehouse or _("(blank)")),
					frappe.bold(doc.department),
					frappe.bold(department_warehouse),
				),
				title=_("Wrong Department Warehouse"),
			)


def department_stock_query_conditions(user=None, doctype=None):
	"""``permission_query_conditions`` for URY Wastage and Stock Correction."""
	user = user or frappe.session.user
	if not is_department_restricted(user):
		return _warehouse_conditions(user, doctype)
	departments = get_managed_departments(user)
	if not departments:
		return "1 = 0"
	names = ", ".join(frappe.db.escape(name) for name in departments)
	return f"`tab{doctype}`.`department` in ({names})"


def _warehouse_conditions(user, doctype):
	warehouses = get_permitted_warehouses(user, doctype)
	if warehouses is None:
		return ""
	column = f"`tab{doctype}`.`{WAREHOUSE_FIELDS[doctype]}`"
	names = ", ".join(frappe.db.escape(name) for name in warehouses)
	condition = f"{column} in ({names})"
	if not frappe.get_system_settings("apply_strict_user_permissions"):
		condition = f"(ifnull({column}, '') = '' or {condition})"
	return condition


def _has_warehouse_permission(doc, user):
	permitted = get_permitted_warehouses(user, doc.doctype)
	if permitted is None:
		return True
	used = [doc.get(WAREHOUSE_FIELDS[doc.doctype])]
	used += [row.get("warehouse") for row in doc.get("items") or [] if row.meta.has_field("warehouse")]
	if doc.is_new() or not frappe.get_system_settings("apply_strict_user_permissions"):
		used = [warehouse for warehouse in used if warehouse]
	return all(warehouse in permitted for warehouse in used)


def has_department_stock_permission(doc, ptype=None, user=None):
	"""``has_permission`` for URY Wastage and Stock Correction."""
	user = user or frappe.session.user
	if not is_department_restricted(user):
		return _has_warehouse_permission(doc, user)
	if not doc.get("department"):
		# A blank new form may be opened; validate requires the department on save.
		return bool(doc.is_new())
	return doc.department in get_managed_departments(user)
