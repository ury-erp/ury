frappe.ui.form.on("Item", {
	refresh(frm) {
		frm.ury_price_control_updating = false;
	},

	custom_ury_enable_price_control(frm) {
		frm.ury_price_control_updating = false;
	},

	custom_ury_warning_price_limit(frm) {
		if (frm.ury_price_control_updating) return;
		_auto_calculate_warning(frm, "price");
	},

	custom_ury_warning_percentage_limit(frm) {
		if (frm.ury_price_control_updating) return;
		_auto_calculate_warning(frm, "percentage");
	},
});

frappe.ui.form.on("URY Item Price Warning Limit", {
	warning_price_limit(frm, cdt, cdn) {
		if (frm.ury_price_control_updating) return;
		_auto_calculate_warning_row(frm, cdt, cdn, "price");
	},

	warning_percentage_limit(frm, cdt, cdn) {
		if (frm.ury_price_control_updating) return;
		_auto_calculate_warning_row(frm, cdt, cdn, "percentage");
	},
});

frappe.ui.form.on("URY Item Price Approval Limit", {
	approval_price_limit(frm, cdt, cdn) {
		if (frm.ury_price_control_updating) return;
		_auto_calculate_approval(frm, cdt, cdn, "price");
	},

	approval_percentage_limit(frm, cdt, cdn) {
		if (frm.ury_price_control_updating) return;
		_auto_calculate_approval(frm, cdt, cdn, "percentage");
	},
});

function _auto_calculate_warning(frm, source) {
	const price = flt(frm.doc.custom_ury_warning_price_limit);
	const percentage = flt(frm.doc.custom_ury_warning_percentage_limit);
	if (!price && !percentage) return;
	_fetch_reference_price(frm, (reference) => {
		if (!reference) return;
		frm.ury_price_control_updating = true;
		try {
			if (source === "price") {
				const new_percentage = reference > 0 ? ((price - reference) / reference) * 100 : 0;
				frm.set_value("custom_ury_warning_percentage_limit", Math.max(0, new_percentage));
			} else {
				const new_price = reference * (1 + percentage / 100);
				frm.set_value("custom_ury_warning_price_limit", Math.max(0, new_price));
			}
		} finally {
			frm.ury_price_control_updating = false;
		}
	});
}

function _auto_calculate_warning_row(frm, cdt, cdn, source) {
	const row = locals[cdt][cdn];
	const price = flt(row.warning_price_limit);
	const percentage = flt(row.warning_percentage_limit);
	if (!price && !percentage) return;
	_fetch_reference_price(frm, (reference) => {
		if (!reference) return;
		frm.ury_price_control_updating = true;
		try {
			if (source === "price") {
				const new_percentage = reference > 0 ? ((price - reference) / reference) * 100 : 0;
				frappe.model.set_value(cdt, cdn, "warning_percentage_limit", Math.max(0, new_percentage));
			} else {
				const new_price = reference * (1 + percentage / 100);
				frappe.model.set_value(cdt, cdn, "warning_price_limit", Math.max(0, new_price));
			}
		} finally {
			frm.ury_price_control_updating = false;
		}
	});
}

function _auto_calculate_approval(frm, cdt, cdn, source) {
	const row = locals[cdt][cdn];
	const price = flt(row.approval_price_limit);
	const percentage = flt(row.approval_percentage_limit);
	if (!price && !percentage) return;
	_fetch_reference_price(frm, (reference) => {
		if (!reference) return;
		frm.ury_price_control_updating = true;
		try {
			if (source === "price") {
				const new_percentage = reference > 0 ? ((price - reference) / reference) * 100 : 0;
				frappe.model.set_value(cdt, cdn, "approval_percentage_limit", Math.max(0, new_percentage));
			} else {
				const new_price = reference * (1 + percentage / 100);
				frappe.model.set_value(cdt, cdn, "approval_price_limit", Math.max(0, new_price));
			}
		} finally {
			frm.ury_price_control_updating = false;
		}
	});
}

function _fetch_reference_price(frm, callback) {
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
