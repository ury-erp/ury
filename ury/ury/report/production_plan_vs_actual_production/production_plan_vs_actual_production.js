// Copyright (c) 2026, Tridz and contributors
// For license information, please see license.txt

frappe.query_reports["Production Plan vs Actual Production"] = {
	"filters": [
		{
			"fieldname": "company",
			"label": __("Company"),
			"fieldtype": "Link",
			"options": "Company",
			"reqd": 1,
			"default": frappe.defaults.get_user_default("Company")
		},
		{
			"fieldname": "branch",
			"label": __("Branch"),
			"fieldtype": "Link",
			"options": "Branch",
			"reqd": 1,
			"default": function () {
				var defaultBranch = null;
				frappe.call({
					method: "ury.ury.hooks.user_access_utils.getBranch",
					async: false,
					callback: function (r) {
						if (r.message) {
							defaultBranch = r.message;
						}
					}
				});
				return defaultBranch;
			}
		},
		{
			"fieldname": "from_date",
			"label": __("From Date"),
			"fieldtype": "Date",
			"reqd": 1,
			"default": frappe.datetime.add_days(frappe.datetime.get_today(), -7)
		},
		{
			"fieldname": "to_date",
			"label": __("To Date"),
			"fieldtype": "Date",
			"reqd": 1,
			"default": frappe.datetime.get_today()
		},
		{
			"fieldname": "department",
			"label": __("Department"),
			"fieldtype": "Link",
			"options": "URY Production Department"
		},
		{
			"fieldname": "item_code",
			"label": __("Item"),
			"fieldtype": "Link",
			"options": "Item"
		},
		{
			"fieldname": "production_block",
			"label": __("Production Block"),
			"fieldtype": "Link",
			"options": "URY Production Block"
		}
	]
};
