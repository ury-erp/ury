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
			frm.add_custom_button(__("Review Price Comparison"), review_price_hike);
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
				frm.add_custom_button(__("Approve {0}", [control]), () =>
					frm.doc.control_type === "purchase_price"
						? review_price_hike()
						: decide_approval(frm, "approve"),
				).addClass("btn-primary");
				frm.add_custom_button(__("Request Changes: {0}", [control]), () =>
					prompt_decision(frm, "request_changes"),
				);
				frm.add_custom_button(__("Reject {0}", [control]), () => prompt_decision(frm, "reject"));
			},
		});
	},
});

function prompt_decision(frm, action) {
	const action_label = action === "reject" ? __("Reject") : __("Request Changes");
	const title = `${action_label}: ${control_label(frm.doc)}`;
	frappe.prompt(
		{
			fieldname: "remarks",
			fieldtype: "Small Text",
			label: __("Remarks"),
			reqd: 1,
		},
		(values) => decide_approval(frm, action, values.remarks),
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
