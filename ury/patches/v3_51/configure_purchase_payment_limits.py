from collections import defaultdict

import frappe

from ury.ury.approval.setup import create_approval_custom_fields


def execute():
	if not frappe.db.has_column("URY Approval Level", "purchase_total_threshold"):
		create_approval_custom_fields()
		return
	rows_by_branch = defaultdict(list)
	rows = frappe.get_all(
		"URY Approval Level",
		filters={"parenttype": "Branch", "parentfield": "custom_ury_purchase_approval_levels"},
		fields=["name", "parent", "level"],
		order_by="parent, level",
	)
	for row in rows:
		rows_by_branch[row.parent].append(row)
	for branch_rows in rows_by_branch.values():
		if len(branch_rows) > 1:
			frappe.db.set_value("URY Approval Level", branch_rows[-1].name, "purchase_total_threshold", 0)
	create_approval_custom_fields()
