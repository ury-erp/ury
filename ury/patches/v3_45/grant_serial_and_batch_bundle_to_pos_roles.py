"""Let POS roles submit and cancel POS Invoices that carry batch-tracked items.

ERPNext v16 creates a Serial and Batch Bundle for every batch-tracked POS
Invoice row at submit (`make_bundle_using_old_serial_batch_fields`) and cancels
it with the invoice. The bundle is created as the session user, so a cashier
without Serial and Batch Bundle permission gets a PermissionError on submit.
Verified on ury.local (track sa-batch-production-release-1, Stage 3).

Same idempotent add_permission/update_permission_property pattern as
v3_29.grant_stock_reservation_write_to_order_roles.
"""

import frappe
from frappe.core.doctype.doctype.doctype import validate_permissions_for_doctype
from frappe.permissions import add_permission, update_permission_property

DOCTYPE = "Serial and Batch Bundle"
PERMLEVEL = 0
GRANTS = {
	"URY Cashier": {"read": 1, "create": 1, "write": 1, "submit": 1, "cancel": 1},
	"URY Manager": {"read": 1, "create": 1, "write": 1, "submit": 1, "cancel": 1},
	"URY Captain": {"read": 1, "create": 1, "write": 1},
}


def execute():
	if not frappe.db.exists("DocType", DOCTYPE):
		return
	for role, perms in GRANTS.items():
		if not frappe.db.exists("Role", role):
			continue
		add_permission(DOCTYPE, role, PERMLEVEL)
		for ptype, value in perms.items():
			update_permission_property(
				doctype=DOCTYPE, role=role, permlevel=PERMLEVEL, ptype=ptype, value=value, validate=False
			)
	validate_permissions_for_doctype(DOCTYPE)
	frappe.clear_cache(doctype=DOCTYPE)
