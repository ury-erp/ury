"""Grant the department-head release rights and the Production Manager report reads.

Two grants that existing sites are missing:

1. ``URY Department Head``: the ``v3_47`` baseline, re-applied by calling its
   ``execute()``. The baseline now gives Material Request read, report, write,
   create and submit. A department manager who releases a block creates the
   Material Transfer and top-up Purchase requests as themselves. Without
   create, both generators fail and only the Error Log records it.
2. ``Production Manager``: select, read, report, print and export on the
   doctypes the "Production Plan vs Actual Production" report reads. Its
   ``ref_doctype`` is Production Plan, which the report checks for ``report``.
   The report's ``execute()`` also reads URY Sales Plan and URY Production
   Block. Production Plan Item is a child table and follows its parent's
   permissions, so it has no row here.

Idempotent. ``add_permission`` returns early when the role already has a rule
at that permlevel, and ``update_permission_property`` only sets flags, so a
second run re-asserts the same rows and creates no duplicates.

The Report's role list (which includes Production Manager) is synced from the
report JSON on migrate, in ``post_model_sync``, before this patch runs.

Fresh installs do not run patches (``set_all_patches_as_completed``), so
``ury.install.ensure_role_permissions`` calls this module as well.
"""

import frappe
from frappe.core.doctype.doctype.doctype import validate_permissions_for_doctype
from frappe.permissions import add_permission, update_permission_property

from ury.patches.v3_47 import add_department_head_role_permissions as department_head

PRODUCTION_MANAGER = "Production Manager"

REPORT_PERMISSIONS = {"select": 1, "read": 1, "report": 1, "print": 1, "export": 1}
FILTER_PERMISSIONS = {"select": 1, "read": 1}

PRODUCTION_REPORT_DOCTYPES = [
	("Production Plan", REPORT_PERMISSIONS),
	("URY Sales Plan", REPORT_PERMISSIONS),
	("URY Production Block", REPORT_PERMISSIONS),
	("Company", FILTER_PERMISSIONS),
	("Branch", FILTER_PERMISSIONS),
	("Item", FILTER_PERMISSIONS),
	("URY Production Department", FILTER_PERMISSIONS),
]


def execute():
	department_head.execute()
	for doctype, perms in PRODUCTION_REPORT_DOCTYPES:
		if not frappe.db.exists("DocType", doctype):
			continue
		apply_role_permissions(doctype, PRODUCTION_MANAGER, perms)
	frappe.clear_cache()


def apply_role_permissions(doctype, role, perms, permlevel=0):
	add_permission(doctype, role, permlevel)
	for ptype, value in perms.items():
		update_permission_property(
			doctype=doctype, role=role, permlevel=permlevel, ptype=ptype, value=value, validate=False
		)
	validate_permissions_for_doctype(doctype)
