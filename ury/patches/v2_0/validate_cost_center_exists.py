"""
Validate that companies have at least one Cost Center.

The URY POS Profile validation hook requires a cost_center. This patch ensures
that if a company has no default cost center, at least one non-group cost center
exists so the POS Profile creation can auto-resolve the cost center.
"""

import frappe


def execute():
	companies = frappe.get_all("Company", fields=["name"])

	for company in companies:
		# Check if company has a default cost center field (v16+)
		if frappe.db.has_column("Company", "default_cost_center"):
			default_cc = frappe.db.get_value("Company", company.name, "default_cost_center")
			if default_cc:
				continue

		# Check if any non-group cost center exists for this company
		existing_cc = frappe.db.get_value(
			"Cost Center",
			{"company": company.name, "is_group": 0},
			"name",
		)

		if not existing_cc:
			# Create a default cost center
			try:
				# Find the root cost center for this company
				root_cc = frappe.db.get_value(
					"Cost Center", {"company": company.name, "is_group": 1}, "name"
				)

				cc = frappe.get_doc(
					{
						"doctype": "Cost Center",
						"cost_center_name": "Main",
						"company": company.name,
						"is_group": 0,
						"parent_cost_center": root_cc,
					}
				)
				cc.flags.ignore_permissions = True
				cc.flags.ignore_mandatory = True
				cc.insert()

				# Set it as the company's default if the field exists
				if frappe.db.has_column("Company", "default_cost_center"):
					frappe.db.set_value("Company", company.name, "default_cost_center", cc.name)

				frappe.db.commit()
			except Exception:
				# Non-critical — user can create cost center manually
				pass
