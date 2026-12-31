import frappe
from frappe.utils import flt, now


def execute():
	"""Migrate Item global Warning Price/Percentage limits into Branch-wise Warning Limits."""
	frappe.db.auto_commit_on_many_writes = True
	if not frappe.db.has_column("Item", "custom_ury_warning_price_limit"):
		return
	if not frappe.db.has_column("Item", "custom_ury_warning_percentage_limit"):
		return
	if not frappe.db.has_column("Item", "custom_ury_enable_price_control"):
		return
	if not frappe.db.table_exists("URY Item Price Warning Limit"):
		return

	branches = frappe.get_all("Branch", pluck="name")
	if not branches:
		return

	items = frappe.db.sql(
		"""
		select name, custom_ury_warning_price_limit, custom_ury_warning_percentage_limit
		from `tabItem`
		where custom_ury_enable_price_control = 1
		and (
			custom_ury_warning_price_limit > 0
			or custom_ury_warning_percentage_limit > 0
		)
		""",
		as_dict=True,
	)

	for item_row in items:
		frappe.db.sql(
			"""
			delete from `tabURY Item Price Warning Limit`
			where parent = %s and parenttype = 'Item' and parentfield = 'custom_ury_price_warning_limits'
			""",
			(item_row.name,),
		)
		price_limit = flt(item_row.custom_ury_warning_price_limit)
		percentage_limit = flt(item_row.custom_ury_warning_percentage_limit)
		modified = now()

		for branch in branches:
			frappe.db.sql(
				"""
				insert into `tabURY Item Price Warning Limit`
				(name, parent, parenttype, parentfield, branch, warning_price_limit,
				 warning_percentage_limit, enabled, creation, modified, modified_by, owner, idx)
				values (%s, %s, 'Item', 'custom_ury_price_warning_limits', %s, %s, %s, 1, %s, %s, 'Administrator', 'Administrator', 0)
				""",
				(
					frappe.generate_hash(),
					item_row.name,
					branch,
					price_limit,
					percentage_limit,
					modified,
					modified,
				),
			)

		frappe.db.set_value(
			"Item",
			item_row.name,
			{
				"custom_ury_warning_price_limit": 0,
				"custom_ury_warning_percentage_limit": 0,
			},
			update_modified=False,
		)
