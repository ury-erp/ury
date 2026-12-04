(() => {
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

	[
		"Purchase Order",
		"Purchase Receipt",
		"Purchase Invoice",
		"Payment Entry",
		"Employee Advance",
		"Expense Claim",
		"Material Request",
		"Journal Entry",
		"POS Invoice",
		"Sales Invoice",
		"Stock Entry",
		"Stock Reconciliation",
		"Item",
		"Supplier",
		"BOM",
		"Product Bundle",
		"Item Price",
		"URY Menu",
		"Employee",
		"POS Profile",
	].forEach((doctype) => {
		frappe.ui.form.on(doctype, {
			refresh(frm) {
				load_approval_status(frm);
			},
		});
	});

	function load_approval_status(frm) {
		if (frm.is_new()) return;

		const reference_doctype = frm.doc.doctype;
		const reference_name = frm.doc.name;
		const request_id = (frm.ury_approval_status_request_id || 0) + 1;
		frm.ury_approval_status_request_id = request_id;

		frappe.call({
			method: "ury.ury.approval.service.get_document_approvals",
			type: "GET",
			args: { reference_doctype, reference_name, action: frm.doc.docstatus === 1 ? "cancel" : "submit" },
			callback(response) {
				if (
					frm.ury_approval_status_request_id !== request_id ||
					frm.doc.doctype !== reference_doctype ||
					frm.doc.name !== reference_name
				) {
					return;
				}
				render_approval_status(frm, response.message || []);
			},
		});
	}

	function render_approval_status(frm, requests) {
		update_primary_action(frm, requests);
		if (frm.doc.docstatus === 1 && !frm.ury_cancellation_button_added) {
			frm.ury_cancellation_button_added = true;
			frm.add_custom_button(__("Request Cancellation"), () => {
				frappe.call({
					method: "ury.ury.approval.cancellations.request_cancellation",
					args: { reference_doctype: frm.doc.doctype, reference_name: frm.doc.name },
					freeze: true,
					callback() {
						frm.reload_doc();
					},
				});
			}, __("Approval"));
		}
		if (!requests.length) return;

		const messages = requests.map((request) => {
			const control = control_label(request);
			let message = `${control}: ${__(request.status)}`;
			if (request.is_open) {
				const approver = request.approver_role || request.approver_user || __("Not configured");
				message += ` — ${__("Level")} ${request.current_level} ${__("of")} ${request.total_levels} (${approver})`;
				const next_approver = request.next_approver_role || request.next_approver_user;
				if (next_approver) {
					message += `; ${__("Next")}: ${__("Level")} ${request.current_level + 1} (${next_approver})`;
				}
			}
			if (request.requested_amount) {
				message += ` — ${format_currency(request.requested_amount)}`;
			}
			return frappe.utils.escape_html(message);
		});

		if (frm.is_dirty()) {
			messages.push(
				`<strong>${frappe.utils.escape_html(
					__("Save the document to refresh approval requirements and enable approval actions.")
				)}</strong>`
			);
		} else if (
			frm.doc.docstatus === 0 &&
			requests.some((request) => request.is_open || request.status === "Rejected")
		) {
			messages.push(
				`<strong>${frappe.utils.escape_html(
					__("Submit will appear after all required approvals are completed.")
				)}</strong>`
			);
		}

		const color = requests.some((request) => request.status === "Rejected")
			? "red"
			: requests.some((request) => request.is_open)
				? "orange"
				: requests.every((request) => request.status === "Approved")
					? "green"
					: "blue";
		frm.dashboard.set_headline_alert(messages.join("<br>"), color);

		if (frm.doc.docstatus !== 0 || frm.is_dirty()) return;
		requests.filter((request) => request.can_decide).forEach((request) => {
			add_decision_buttons(frm, request);
		});
	}

	function update_primary_action(frm, requests) {
		const primary = frm.page.btn_primary;
		if (!primary) return;

		const blocked = requests.some((request) => request.is_open || request.status === "Rejected");
		const should_hide = blocked && frm.doc.docstatus === 0 && !frm.is_dirty();
		if (should_hide && primary.is(":visible")) {
			primary.hide();
			frm.ury_approval_hid_primary = true;
		} else if (!should_hide && frm.ury_approval_hid_primary) {
			primary.show();
			frm.ury_approval_hid_primary = false;
		}
	}

	function add_decision_buttons(frm, request) {
		const control = control_label(request);
		const approve_label = __("Approve {0}", [control]);
		const approve_button = frm.add_custom_button(approve_label, () => {
			if (request.control_type === "purchase_price") {
				frappe.ury.price_hike_review.show({
					request,
					document_name: frm.doc.name,
					on_approve: () => decide(frm, request, "approve"),
				});
				return;
			}
			frappe.confirm(
				__("Approve {0} approval for {1}?", [control, frm.doc.name]),
				() => decide(frm, request, "approve")
			);
		});
		approve_button.addClass("btn-primary");

		frm.add_custom_button(
			__("Reject {0}", [control]),
			() => prompt_remarks(frm, request, "reject"),
			__("Approval")
		);
		frm.add_custom_button(
			__("Request Changes: {0}", [control]),
			() => prompt_remarks(frm, request, "request_changes"),
			__("Approval")
		);
	}

	function prompt_remarks(frm, request, action) {
		const control = control_label(request);
		const action_label = action === "reject" ? __("Reject") : __("Request Changes");
		const dialog = new frappe.ui.Dialog({
			title: `${action_label}: ${control}`,
			fields: [
				{
					fieldname: "remarks",
					fieldtype: "Small Text",
					label: __("Remarks"),
					reqd: 1,
				},
			],
			primary_action_label: action_label,
			primary_action(values) {
				dialog.hide();
				decide(frm, request, action, values.remarks);
			},
		});
		dialog.show();
	}

	function decide(frm, request, action, remarks = null) {
		frappe.call({
			method: "ury.ury.approval.service.decide_approval",
			args: { request_name: request.name, action, remarks },
			freeze: true,
			freeze_message: __("Updating approval..."),
			callback(response) {
				if (!response.exc) {
					frappe.show_alert({
						message: __("Approval status updated"),
						indicator: action === "approve" ? "green" : "orange",
					});
					frm.reload_doc();
				}
			},
		});
	}

	function control_label(request) {
		return __(CONTROL_LABELS[request.control_type] || request.control_type);
	}
})();
