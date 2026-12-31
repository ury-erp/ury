const CONTROL_LABELS = {
	purchase_total: "Purchase Total",
	purchase_price: "Purchase Price Hike",
	expense: "Expense / Budget",
	backdated: "Backdated Entry",
	master_data: "Master Data",
	stock: "Stock / Adjustment",
	cancellation: "Cancellation",
	payment: "Payment",
};

frappe.ui.form.on("URY Approval Request", {
	refresh(frm) {
		const control = control_label(frm.doc);
		frm.dashboard.set_headline_alert(`${__("Approval Control")}: ${control}`, "blue");
		render_details_html(frm);

		// Render action buttons from a clean slate to avoid duplicates on reload.
		frm.clear_custom_buttons();

		const review_price_hike = () =>
			frappe.call({
				method: "ury.ury.approval.service.get_document_approvals",
				type: "GET",
				args: {
					reference_doctype: frm.doc.reference_doctype,
					reference_name: frm.doc.reference_name,
					action: frm.doc.action,
				},
				callback(response) {
					const latest = (response.message || []).find((request) => request.name === frm.doc.name);
					frappe.ury.price_hike_review.show({
						request: { ...frm.doc, ...latest },
						details: latest?.price_comparisons || frm.doc.details,
						document_name: frm.doc.reference_name,
						on_approve: latest?.can_decide ? () => decide_approval(frm, "approve") : null,
					});
				},
			});
		if (frm.doc.control_type === "purchase_price") {
			frm.add_custom_button(__("Review Price Comparison"), review_price_hike, __("Approval"));
		}
		frappe.call({
			method: "ury.ury.approval.service.get_document_approvals",
			type: "GET",
			args: {
				reference_doctype: frm.doc.reference_doctype,
				reference_name: frm.doc.reference_name,
				action: frm.doc.action,
			},
			callback(response) {
				const request = (response.message || []).find((row) => row.name === frm.doc.name);
				if (!request?.can_decide) {
					return;
				}
				const approve_btn = frm.add_custom_button(__("Approve {0}", [control]), () =>
					frm.doc.control_type === "purchase_price"
						? review_price_hike()
						: decide_approval(frm, "approve")
				);
				if (frappe.ui.button && frappe.ui.button.dress) {
					frappe.ui.button.dress(approve_btn, { variant: "solid" });
				}
				frm.add_custom_button(__("Reject {0}", [control]), () => prompt_reject(frm), __("Approval"));
			},
		});
	},
});

function prompt_reject(frm) {
	const title = `${__("Reject")}: ${control_label(frm.doc)}`;
	frappe.prompt(
		{
			fieldname: "remarks",
			fieldtype: "Small Text",
			label: __("Remarks"),
			reqd: 1,
		},
		(values) => decide_approval(frm, "reject", values.remarks),
		title,
		__("Confirm"),
	);
}

function control_label(doc) {
	return __(CONTROL_LABELS[doc.control_type] || doc.control_type);
}

function decide_approval(frm, action, remarks = null) {
	frappe.call({
		method: "ury.ury.approval.service.decide_approval",
		args: {
			request_name: frm.doc.name,
			action,
			remarks,
		},
		freeze: true,
		callback() {
			frm.reload_doc();
		},
	});
}

function render_details_html(frm) {
	const wrapper = frm.fields_dict.details_html?.$wrapper;
	if (!wrapper) return;

	let parsed;
	try {
		parsed = JSON.parse(frm.doc.details || "null");
	} catch (e) {
		parsed = null;
	}

	if (!parsed) {
		wrapper.html(`<div class="text-muted">${__("No details available.")}</div>`);
		return;
	}

	if (frm.doc.control_type === "purchase_price" && Array.isArray(parsed)) {
		wrapper.html(purchase_price_details_html(parsed));
	} else if (Array.isArray(parsed)) {
		wrapper.html(generic_list_details_html(parsed));
	} else {
		wrapper.html(key_value_details_html(parsed, frm.doc));
	}
}

function purchase_price_details_html(rows) {
	if (!rows.length) {
		return `<div class="text-muted">${__("No price comparison details available.")}</div>`;
	}
	const head = `<table class="table table-bordered table-sm">
		<thead><tr>
			<th>${__("Item")}</th>
			<th class="text-right">${__("Reference Rate")}</th>
			<th class="text-right">${__("Purchase Rate")}</th>
			<th class="text-right">${__("Increase")}</th>
			<th>${__("Required Level")}</th>
		</tr></thead><tbody>`;
	const body = rows
		.map((row) => {
			const currency = row.currency || __("Company Currency");
			const reference_source =
				row.reference_source === "Last Purchase Rate"
					? __("Last Purchase Rate")
					: `${__("Price List")}: ${row.price_list || ""}`;
			return `<tr>
				<td>${escape_html(row.item_code || "—")}<br><small class="text-muted">${escape_html(row.item_name || "")}</small></td>
				<td class="text-right">${format_currency(row.reference_rate || 0, currency)}<br><small class="text-muted">${escape_html(reference_source)}</small></td>
				<td class="text-right"><strong>${format_currency(row.rate || 0, currency)}</strong></td>
				<td class="text-right text-warning"><strong>+${format_currency(row.difference || 0, currency)} (${(row.percentage || 0).toFixed(2)}%)</strong></td>
				<td>${__("Level {0}", [row.approval_level || "—"])}</td>
			</tr>`;
		})
		.join("");
	return `${head}${body}</tbody></table>`;
}

function key_value_details_html(data, doc) {
	const rows = Object.entries(data).map(([key, value]) => {
		let display = value;
		if (typeof value === "number" && (key.includes("amount") || key.includes("limit") || key.includes("total"))) {
			display = format_currency(value, doc.transaction_currency || frappe.boot.sysdefaults.currency);
		} else if (typeof value === "object") {
			display = `<pre class="small">${escape_html(JSON.stringify(value, null, 2))}</pre>`;
		} else {
			display = escape_html(value);
		}
		return `<tr><td class="text-muted" style="width: 40%">${escape_html(label_for(key))}</td><td>${display}</td></tr>`;
	});
	return `<table class="table table-bordered table-sm">${rows.join("")}</table>`;
}

function generic_list_details_html(rows) {
	const head = Object.keys(rows[0] || {})
		.map((key) => `<th>${escape_html(label_for(key))}</th>`)
		.join("");
	const body = rows
		.map(
			(row) =>
				`<tr>${Object.values(row)
					.map((value) => `<td>${escape_html(typeof value === "object" ? JSON.stringify(value) : value)}</td>`)
					.join("")}</tr>`
		)
		.join("");
	return `<table class="table table-bordered table-sm"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}

function label_for(key) {
	const labels = {
		amount: __("Transaction Amount"),
		amount_field: __("Amount Field"),
		company_currency: __("Company Currency"),
		transaction_currency: __("Transaction Currency"),
		transaction_grand_total: __("Transaction Grand Total"),
		conversion_rate: __("Conversion Rate"),
		selected_level: __("Approval Level"),
		selected_payment_limit: __("Approval Limit"),
		payment_classification: __("Payment Classification"),
		party_type: __("Party Type"),
		party: __("Party"),
		unallocated_advance_amount: __("Unallocated Advance Amount"),
		invoice_exposures: __("Invoice Exposures"),
	};
	return labels[key] || key.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

function escape_html(value) {
	return frappe.utils.escape_html(value == null ? "" : String(value));
}
