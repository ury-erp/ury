"""
Ensure the Cash mode of payment has a default account for each company.

ERPNext's POS Profile validation throws if any payment method in the profile
has no linked account for the company. This patch auto-assigns the default
cash/bank account from the company to the Cash mode of payment when missing.
"""

import frappe


def execute():
	companies = frappe.get_all("Company", fields=["name", "default_cash_account"])

	for company in companies:
		if not company.default_cash_account:
			continue

		# Check if Cash mode of payment already has an account for this company
		exists = frappe.db.exists(
			"Mode of Payment Account",
			{"parent": "Cash", "company": company.name},
		)

		if not exists:
			try:
				mop = frappe.get_doc("Mode of Payment", "Cash")
				mop.append(
					"accounts",
					{
						"company": company.name,
						"default_account": company.default_cash_account,
					},
				)
				mop.flags.ignore_permissions = True
				mop.save()
				frappe.db.commit()
			except Exception:
				# Non-critical — POS profile can still be set up manually
				pass
