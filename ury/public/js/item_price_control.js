frappe.ui.form.on("Item", {
	refresh(frm) {
		frm.ury_price_control_updating = false;
		frm.doc.__ury_reference_price = null;
	},

	custom_ury_enable_price_control(frm) {
		frm.ury_price_control_updating = false;
		frm.doc.__ury_reference_price = null;
	},
});

frappe.ui.form.on("URY Item Price Warning Limit", {
	warning_price_limit(frm, cdt, cdn) {
		if (frm.ury_price_control_updating) return;
		_auto_calculate(frm, cdt, cdn, "warning_price_limit", "warning_percentage_limit", "price");
	},

	warning_percentage_limit(frm, cdt, cdn) {
		if (frm.ury_price_control_updating) return;
		_auto_calculate(frm, cdt, cdn, "warning_price_limit", "warning_percentage_limit", "percentage");
	},
});

frappe.ui.form.on("URY Item Price Approval Limit", {
	form_render(frm, cdt, cdn) {
		_set_branch_query(frm, cdt, cdn);
	},

	entity(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (row.branch && row.entity) {
			frappe.db.get_value("Branch", row.branch, "company").then((r) => {
				if (r.message && r.message.company && r.message.company !== row.entity) {
					frappe.model.set_value(cdt, cdn, "branch", "");
				}
			});
		}
		_set_branch_query(frm, cdt, cdn);
	},

	approval_price_limit(frm, cdt, cdn) {
		if (frm.ury_price_control_updating) return;
		_auto_calculate(frm, cdt, cdn, "approval_price_limit", "approval_percentage_limit", "price");
	},

	approval_percentage_limit(frm, cdt, cdn) {
		if (frm.ury_price_control_updating) return;
		_auto_calculate(frm, cdt, cdn, "approval_price_limit", "approval_percentage_limit", "percentage");
	},
});

function _set_branch_query(frm, cdt, cdn) {
	const row = locals[cdt][cdn];
	const grid = frm.fields_dict.custom_ury_price_approval_limits.grid;
	const grid_row = grid.get_row(cdn);
	if (!grid_row) return;
	grid_row.get_field("branch").set_query = function () {
		return {
			filters: row.entity ? { company: row.entity } : {},
		};
	};
}

function _auto_calculate(frm, cdt, cdn, price_field, percentage_field, source) {
	const row = locals[cdt][cdn];
	const price = flt(row[price_field]);
	const percentage = flt(row[percentage_field]);

	// If the user cleared the selected input, reset the calculated counterpart.
	if (source === "price" && !price) {
		if (percentage) {
			frm.ury_price_control_updating = true;
			frappe.model.set_value(cdt, cdn, percentage_field, 0).then(() => {
				frm.ury_price_control_updating = false;
			});
		}
		return;
	}
	if (source === "percentage" && !percentage) {
		if (price) {
			frm.ury_price_control_updating = true;
			frappe.model.set_value(cdt, cdn, price_field, 0).then(() => {
				frm.ury_price_control_updating = false;
			});
		}
		return;
	}

	_fetch_reference_price(frm, (reference) => {
		if (!reference) return;
		frm.ury_price_control_updating = true;
		try {
			if (source === "price") {
				const new_percentage = reference > 0 ? (price / reference) * 100 : 0;
				frappe.model
					.set_value(cdt, cdn, percentage_field, Math.max(0, new_percentage))
					.then(() => {
						frm.ury_price_control_updating = false;
					});
			} else {
				const new_price = reference * (percentage / 100);
				frappe.model
					.set_value(cdt, cdn, price_field, Math.max(0, new_price))
					.then(() => {
						frm.ury_price_control_updating = false;
					});
			}
		} catch (error) {
			frm.ury_price_control_updating = false;
			throw error;
		}
	});
}

function _fetch_reference_price(frm, callback) {
	// An unsaved item has no purchase history to convert against.
	if (frm.is_new()) {
		callback(0);
		return;
	}
	if (frm.doc.__ury_reference_price) {
		callback(frm.doc.__ury_reference_price);
		return;
	}
	frappe.call({
		method: "ury.ury.approval.purchases.get_item_reference_price",
		args: { item_code: frm.doc.name },
		callback(response) {
			const reference = flt(response.message);
			frm.doc.__ury_reference_price = reference;
			callback(reference);
		},
	});
}
