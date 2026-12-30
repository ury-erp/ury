// Cancelling a POS Invoice from the Desk form asks for a reason and goes through
// cancel_order(), as the POS screens do, so the reason is recorded and the KOTs,
// table and stock reservations are released.
(function () {
	// The Point of Sale page reuses these form events; this is for the form only.
	const is_desk_form = () => frappe.get_route()[0] === "Form";

	function prompt_cancel(frm) {
		const dialog = new frappe.ui.Dialog({
			title: __("Confirm Cancellation"),
			fields: [{ fieldname: "reason", fieldtype: "Data", label: __("Reason"), reqd: 1 }],
			primary_action_label: __("Yes"),
			primary_action({ reason }) {
				reason = (reason || "").trim();
				if (!reason) {
					frappe.msgprint(__("Please enter a reason for cancellation."));
					return;
				}

				dialog.disable_primary_action();
				frappe.call({
					method: "ury.ury.doctype.ury_order.ury_order.cancel_order",
					args: { invoice_id: frm.doc.name, reason },
					freeze: true,
					callback() {
						dialog.hide();
						frappe.show_alert({ message: __("Cancelled"), indicator: "red" });
						frm.reload_doc();
					},
					always() {
						dialog.enable_primary_action();
					},
				});
			},
			secondary_action_label: __("No"),
			secondary_action() {
				dialog.hide();
			},
		});
		dialog.show();
	}

	frappe.ui.form.on("POS Invoice", {
		setup(frm) {
			// The standard Cancel button of a submitted invoice calls savecancel().
			const savecancel = frm.savecancel.bind(frm);
			frm.savecancel = (...args) =>
				is_desk_form() ? prompt_cancel(frm) : savecancel(...args);
		},

		refresh(frm) {
			if (!is_desk_form() || frm.is_new() || frm.doc.docstatus === 2) return;

			// cancel_order() applies the same rule.
			const { name, docstatus } = frm.doc;
			frappe
				.xcall("ury.ury.doctype.ury_order.ury_order.can_cancel_order", { invoice_id: name })
				.then((allowed) => {
					if (frm.doc.name !== name || frm.doc.docstatus !== docstatus) return;
					if (docstatus === 1) {
						if (!allowed) frm.page.clear_secondary_action();
						return;
					}
					// Drafts have no standard Cancel button.
					frm.remove_custom_button(__("Cancel Order"));
					if (allowed) frm.add_custom_button(__("Cancel Order"), () => prompt_cancel(frm));
				});
		},
	});
})();
