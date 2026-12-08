// Copyright (c) 2026, Safwan Erooth and contributors
// For license information, please see license.txt

frappe.ui.form.on('Alert Settings', {
	refresh: function (frm) {
		if (frm.doc.telegram_token) {
			frm.add_custom_button(__('Send Test Telegram Alert'), function () {
				frappe.call({
					method: 'ury.ury.doctype.alert_settings.alert_settings.send_test_telegram_alert',
					freeze: true,
					freeze_message: __('Sending test Telegram alert...'),
					callback: function (r) {
						if (!r.message) {
							frappe.show_alert({ message: __('No response from server'), indicator: 'red' });
							return;
						}
						const result = r.message;
						if (result.sent) {
							frappe.show_alert({
								message: __('Test alert sent to: {0}', [result.delivered_to.join(', ')]),
								indicator: 'green',
							});
						} else {
							const errors = result.errors && result.errors.length
								? result.errors.join('\n')
								: __('No enabled recipients or token missing');
							frappe.msgprint({
								title: __('Telegram Test Alert Failed'),
								message: errors,
								indicator: 'red',
							});
						}
					},
				});
			});
		}
	},
});
