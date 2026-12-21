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
				// ury_pos getBranch throws when the user has no URY User row (e.g. Administrator).
				// Stay silent and leave the filter empty so the report still opens.
				frappe.call({
					method: "ury.ury_pos.api.getBranch",
					async: false,
					silent: true,
					callback: function (r) {
						if (r.message) {
							defaultBranch = r.message;
						}
					},
					error: function () {
						defaultBranch = null;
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
