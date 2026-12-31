// Desk shows every draft as "Draft", which hides a correction whose automatic submit failed.
frappe.listview_settings["Stock Correction"] = {
	add_fields: ["status"],
	has_indicator_for_draft: true,
	get_indicator(doc) {
		if (doc.status === "Failed") return [__("Failed"), "red", "status,=,Failed"];
		if (doc.docstatus === 0) return [__("Draft"), "orange", "docstatus,=,0"];
	},
};
