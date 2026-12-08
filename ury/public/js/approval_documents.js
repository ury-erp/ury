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

	frappe.realtime.on("ury_approval_status_changed", (payload) => {
		const frm = cur_frm;
		if (
			!frm ||
			frm.is_new() ||
			frm.doc.doctype !== payload.reference_doctype ||
			frm.doc.name !== payload.reference_name
		) {
			return;
		}
		// Wait briefly so the database transaction is committed before we
		// re-query the latest approval status.
		setTimeout(() => load_approval_status(frm), 300);
	});

	[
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
		// Always render approval UI from a clean slate so repeated refreshes or
		// realtime updates do not accumulate duplicate buttons or headlines.
		frm.clear_custom_buttons();
		frm.ury_cancellation_button_added = false;
		if (frm.dashboard && frm.dashboard.clear_headline) {
			frm.dashboard.clear_headline();
		}

		if (frm.doc.docstatus === 1) {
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
					__("Submit is disabled until all required approvals are completed.")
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

	function add_decision_buttons(frm, request) {
		const control = control_label(request);
		const approve_label = __("Approve {0}", [control]);
		const reject_label = __("Reject {0}", [control]);

		// Approve is shown as the primary toolbar action and dressed with the
		// same espresso "solid" variant used by the standard ERPNext Submit
		// button, so default/hover/focus/disabled states match exactly.
		const approve_button = frm.add_custom_button(approve_label, () => {
			if (request.control_type === "purchase_price") {
				frappe.ury.price_hike_review.show({
					request,
					document_name: frm.doc.name,
					branch: request.branch || frm.doc.custom_ury_branch || frm.doc.branch,
					on_approve: () => decide(frm, request, "approve"),
				});
				return;
			}
			if (request.control_type === "expense") {
				confirm_expense_approval(frm, request, control);
				return;
			}
			frappe.confirm(
				__("Approve {0} approval for {1}?", [control, frm.doc.name]),
				() => decide(frm, request, "approve")
			);
		});
		if (frappe.ui.button && frappe.ui.button.dress) {
			frappe.ui.button.dress(approve_button, { variant: "solid" });
		}

		// Reject is grouped under Approval as a secondary action.
		frm.add_custom_button(reject_label, () => prompt_reject_remarks(frm, request), __("Approval"));
	}

	function prompt_reject_remarks(frm, request) {
		const control = control_label(request);
		const dialog = new frappe.ui.Dialog({
			title: `${__("Reject")}: ${control}`,
			fields: [
				{
					fieldname: "remarks",
					fieldtype: "Small Text",
					label: __("Remarks"),
					reqd: 1,
				},
			],
			primary_action_label: __("Reject"),
			primary_action(values) {
				dialog.hide();
				decide(frm, request, "reject", values.remarks);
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

	function confirm_expense_approval(frm, request, control) {
		frappe.call({
			method: "ury.ury.approval.budget.get_expense_budget_summary",
			type: "GET",
			args: { request_name: request.name },
			freeze: true,
			freeze_message: __("Loading budget information..."),
			callback(response) {
				const data = response.message || {};
				const currency = frappe.defaults.get_default("currency");
				const budgets = data.budgets || [];
				const missing = data.missing || [];
				const has_excess = budgets.some((row) => flt(row.excess) > 0);
				const has_missing = missing.length > 0;

				let html = `<p><strong>${__("Transaction")}:</strong> ${frappe.utils.escape_html(
					data.transaction
				)}</p>`;

				if (budgets.length) {
					html += `<table class="table table-bordered table-hover">
						<thead>
							<tr>
								<th>${__("Budget")}</th>
								<th>${__("Account")}</th>
								<th>${__("Cost Center")}</th>
								<th class="text-right">${__("Allocated")}</th>
								<th class="text-right">${__("Utilized")}</th>
								<th class="text-right">${__("Available")}</th>
								<th class="text-right">${__("Expense Amount")}</th>
								<th class="text-right">${__("Excess")}</th>
							</tr>
						</thead>
						<tbody>`;
					budgets.forEach((row) => {
						html += `<tr>
							<td>${frappe.utils.escape_html(row.budget)}</td>
							<td>${frappe.utils.escape_html(row.account)}</td>
							<td>${frappe.utils.escape_html(row.cost_center)}</td>
							<td class="text-right">${format_currency(row.allocated, currency)}</td>
							<td class="text-right">${format_currency(row.utilized, currency)}</td>
							<td class="text-right"><strong>${format_currency(
								row.available,
								currency
							)}</strong></td>
							<td class="text-right">${format_currency(row.amount, currency)}</td>
							<td class="text-right ${flt(row.excess) > 0 ? "text-danger" : ""}">${format_currency(
								row.excess,
								currency
							)}</td>
						</tr>`;
					});
					html += `</tbody></table>`;
				}

				if (has_missing) {
					html += `<div class="alert alert-warning">${frappe.utils.escape_html(
						data.no_budget_warning
					)}</div>`;
					html += `<table class="table table-bordered">
						<thead>
							<tr>
								<th>${__("Account")}</th>
								<th>${__("Cost Center")}</th>
								<th class="text-right">${__("Amount")}</th>
								<th>${__("Note")}</th>
							</tr>
						</thead>
						<tbody>`;
					missing.forEach((row) => {
						const note = row.is_expense_account
							? __("No matching budget")
							: __("Not an expense account; no budget lookup performed");
						html += `<tr>
							<td>${frappe.utils.escape_html(row.account)}</td>
							<td>${frappe.utils.escape_html(row.cost_center)}</td>
							<td class="text-right">${format_currency(row.amount, currency)}</td>
							<td>${frappe.utils.escape_html(note)}</td>
						</tr>`;
					});
					html += `</tbody></table>`;
				}

				if (has_excess) {
					const total_excess = budgets.reduce((sum, row) => sum + flt(row.excess), 0);
					html += `<div class="alert alert-danger">
						<strong>${__("Warning")}:</strong> ${__(
							"This expense exceeds the available budget by {0}.",
							[format_currency(total_excess, currency)]
						)}
					</div>`;
				}

				const dialog = new frappe.ui.Dialog({
					title: __("{0} Approval", [control]),
					fields: [{ fieldname: "budget_html", fieldtype: "HTML", options: html }],
					primary_action_label: __("Approve"),
					primary_action() {
						dialog.hide();
						decide(frm, request, "approve");
					},
					secondary_action_label: __("Cancel"),
					secondary_action() {
						dialog.hide();
					},
				});
				dialog.show();
			},
		});
	}
})();
