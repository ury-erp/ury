"""Set the BOM on active MADE_TO_ORDER production configurations that have none.

Track ``sa-sync-order-performance`` (Plan v3). The order path now reads the BOM from
``URY Item Production Configuration.bom`` instead of looking up the item's active
default BOM, and the field is required for active MADE_TO_ORDER configurations.

Each configuration without a BOM gets the BOM the order path used until now: the
item's active, submitted BOM for the branch's company, default first, then most
recently modified. A configuration whose item has no such BOM is left empty and
logged; its orders already failed with ``MISSING_BOM``.

Written with ``frappe.db.set_value`` so the configuration's validation does not run
during migrate. Idempotent: only rows with an empty ``bom`` are read.
"""

import frappe

IPC = "URY Item Production Configuration"


def execute():
	if not frappe.db.has_column(IPC, "bom"):
		return

	rows = frappe.get_all(
		IPC,
		filters={"production_policy": "MADE_TO_ORDER", "active": 1, "bom": ["is", "not set"]},
		fields=["name", "item", "branch"],
	)
	if not rows:
		return

	company_by_branch = {}
	for branch in {row.branch for row in rows if row.branch}:
		company_by_branch[branch] = frappe.db.get_value("Branch", branch, "company")

	boms = frappe.get_all(
		"BOM",
		filters={"item": ["in", list({row.item for row in rows})], "is_active": 1, "docstatus": 1},
		fields=["name", "item", "company"],
		order_by="is_default desc, modified desc",
	)
	bom_by_item_company = {}
	for bom in boms:
		bom_by_item_company.setdefault((bom.item, bom.company), bom.name)

	skipped = []
	for row in rows:
		bom = bom_by_item_company.get((row.item, company_by_branch.get(row.branch)))
		if not bom:
			skipped.append(row.name)
			continue
		frappe.db.set_value(IPC, row.name, "bom", bom, update_modified=False)

	if skipped:
		frappe.logger("ury_patches").warning(
			"set_made_to_order_configuration_bom: no active BOM for configurations %s; "
			"set a BOM on each before taking orders for these items.",
			", ".join(skipped),
		)
