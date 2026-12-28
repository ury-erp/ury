// Copyright (c) 2023, Tridz and contributors
// For license information, please see license.txt
/* eslint-disable */

frappe.query_reports["Pending KOTs"] = {
	"filters": [
		{
			"fieldname":"branch",
			"label": __("Branch"),
			"fieldtype":"Link",
			"options":"Branch",
			"reqd": 1,
			"default": function () {
				var defaultBranch = null;
				frappe.call({
					method: "ury.ury_pos.api.getBranch",
					async: false,
					silent: true,
					callback: function (r) {
						if (r.message) { defaultBranch = r.message; }
					},
					error: function () { defaultBranch = null; }
				});
				return defaultBranch;
			}
		},
		
	]
};