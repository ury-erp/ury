"""Add `custom_ury_kot_item` to Work Order.

Order-triggered Work Orders are now created one per made-to-order bundle
child, so the single `URY KOT Items.custom_ury_work_order` link cannot point
at all of them. Each Work Order records the KOT item it was created for, and
the posting service finds the child's Work Order by (KOT item, production
item). `create_custom_fields` only runs on install, so existing sites get the
field here, idempotently.
"""
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

from ury.setup_customizations import get_custom_fields


def execute():
	fields = get_custom_fields().get("Work Order")
	if not fields:
		return
	create_custom_fields({"Work Order": fields}, update=True)
