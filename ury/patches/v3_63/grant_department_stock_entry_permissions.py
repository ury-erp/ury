"""Let department heads and URY Managers record wastage and stock corrections.

Sites with Custom DocPerm rows for a DocType ignore its JSON permissions, so the
grants are repeated here. Which departments a head may use is enforced by the
``has_permission`` hooks in ``ury.ury.utils.department_scope``.

``report`` is left out for department heads on Stock Correction: the Stock
Correction Report has no roles of its own and lists every department.

Idempotent. Also called from ``ury.install.ensure_role_permissions``.
"""

import frappe
from frappe.core.doctype.doctype.doctype import validate_permissions_for_doctype
from frappe.permissions import add_permission, update_permission_property

RECORD = ("select", "read", "write", "create", "submit", "cancel", "print")

GRANTS = (
	("URY Wastage", "URY Department Head", (*RECORD, "report")),
	("URY Wastage", "URY Manager", (*RECORD, "report")),
	("Stock Correction", "URY Department Head", RECORD),
)


def execute():
	for doctype, role, ptypes in GRANTS:
		if not frappe.db.exists("DocType", doctype) or not frappe.db.exists("Role", role):
			continue
		add_permission(doctype, role, 0)
		for ptype in ptypes:
			update_permission_property(doctype, role, 0, ptype, 1, validate=False)
		validate_permissions_for_doctype(doctype)
