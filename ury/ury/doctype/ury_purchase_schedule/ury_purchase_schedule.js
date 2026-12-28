// Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
// For license information, please see license.txt

frappe.ui.form.on("URY Purchase Schedule", {
	setup(frm) {
		const warehouse_query = () => ({
			filters: { company: frm.doc.company, is_group: 0 },
		});
		frm.set_query("warehouse", warehouse_query);
		frm.set_query("warehouse", "stock_scope_warehouses", warehouse_query);
	},

	refresh(frm) {
		if (!frm.is_new() && !frm.is_dirty() && frm.doc.enabled) {
			frm.add_custom_button(__("Create Purchase Request"), () => {
				frappe.call({
					method: "ury.ury.api.ury_purchase_schedule.create_purchase_cycle",
					args: { schedule: frm.doc.name },
					freeze: true,
					freeze_message: __("Calculating purchase quantities..."),
					callback(r) {
						const res = r.message || {};
						if (res.material_request) {
							if (res.existing) {
								frappe.show_alert({
									message: __("A request already exists for this cycle date."),
									indicator: "orange",
								});
							}
							frappe.set_route("Form", "Material Request", res.material_request);
							return;
						}
						const lines = (res.skipped || []).map(
							(d) => `<li>${frappe.utils.escape_html(d.item_code)}: ${frappe.utils.escape_html(d.reason || "")}</li>`
						);
						frappe.msgprint({
							title: __("No Purchase Request Created"),
							indicator: "orange",
							message: lines.length
								? `<ul>${lines.join("")}</ul>`
								: __("No items need to be purchased."),
						});
					},
				});
			});
		}

		frm.add_custom_button(__("Get Items from Item Group"), () => {
			frappe.prompt(
				{ fieldname: "item_group", fieldtype: "Link", options: "Item Group", label: __("Item Group"), reqd: 1 },
				(values) => {
					frappe.call({
						method: "ury.ury.doctype.ury_purchase_schedule.ury_purchase_schedule.get_items_from_item_group",
						args: { item_group: values.item_group, company: frm.doc.company },
						callback(r) {
							const existing = new Set((frm.doc.items || []).map((d) => d.item_code));
							(r.message || []).forEach((item) => {
								if (existing.has(item.item_code)) return;
								const row = frm.add_child("items");
								row.item_code = item.item_code;
								row.item_name = item.item_name;
								row.item_group = item.item_group;
								row.lead_time_days = item.lead_time_days;
							});
							frm.refresh_field("items");
						},
					});
				},
				__("Get Items from Item Group"),
				__("Get Items")
			);
		});
	},

	company(frm) {
		frm.set_value("warehouse", null);
	},
});

frappe.ui.form.on("URY Purchase Schedule Item", {
	item_code(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.item_code) return;
		frappe.db.get_value("Item", row.item_code, ["purchase_uom", "stock_uom"], (item) => {
			frappe.model.set_value(cdt, cdn, "uom", item.purchase_uom || item.stock_uom);
		});
	},
});
