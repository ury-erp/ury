from datetime import time

import frappe
from frappe.utils import getdate, get_time
from erpnext.accounts.doctype.pos_invoice_merge_log.pos_invoice_merge_log import POSInvoiceMergeLog

class CustomPOSInvoiceMergeLog(POSInvoiceMergeLog):
	def validate(self):
		super().validate()
		self.set_sales_closing_date_and_time()

	def before_submit(self):
		self.move_earlier_days_to_own_logs()

	def move_earlier_days_to_own_logs(self):
		"""Merge the bills of each sale day into their own Sales Invoice.

		A merge log makes one Sales Invoice, which has one posting date. A shift
		that runs past midnight would put all its bills on the last day.
		"""
		_closing_time, closing_date = self.get_sales_closing_time_and_date()
		if closing_date:
			return

		sale_dates = dict(
			frappe.get_all(
				"POS Invoice",
				filters={"name": ["in", [row.pos_invoice for row in self.pos_invoices]]},
				fields=["name", "posting_date"],
				as_list=True,
			)
		)
		rows_by_day = {}
		for row in self.pos_invoices:
			rows_by_day.setdefault(sale_dates[row.pos_invoice], []).append(row)

		# Oldest first, so a sale is merged before a return made on a later day.
		*earlier_days, last_day = sorted(rows_by_day)
		if not earlier_days:
			return

		for day in earlier_days:
			merge_log = frappe.copy_doc(self)
			merge_log.set("pos_invoices", [frappe.copy_doc(row) for row in rows_by_day[day]])
			merge_log.save(ignore_permissions=True)
			merge_log.submit()

		self.set("pos_invoices", rows_by_day[last_day])

	def set_sales_closing_date_and_time(self):
		closing_time, closing_date = self.get_sales_closing_time_and_date()
		if closing_time:
			self.posting_time = closing_time
		if closing_date:
			self.posting_date = closing_date

	def get_sales_closing_time_and_date(self):
		"""Returns (closing_time, closing_date) from POS Profile/POS Closing Entry if configured,
		otherwise (None, None).
		"""
		pos_profile = None
		period_start_date = None

		if self.pos_closing_entry:
			closing_data = frappe.db.get_value(
				"POS Closing Entry",
				self.pos_closing_entry,
				["pos_profile", "period_start_date"],
				as_dict=True,
			)
			if closing_data:
				pos_profile = closing_data.get("pos_profile")
				period_start_date = closing_data.get("period_start_date")

		if not pos_profile and self.pos_invoices:
			first_inv = self.pos_invoices[0].pos_invoice
			if first_inv:
				pos_profile = frappe.db.get_value("POS Invoice", first_inv, "pos_profile")
				if not period_start_date:
					pos_opening = frappe.db.get_value("POS Invoice", first_inv, "pos_opening_entry")
					if pos_opening:
						period_start_date = frappe.db.get_value(
							"POS Opening Entry", pos_opening, "period_start_date"
						)

		if not pos_profile:
			return None, None

		profile_fields = []
		if frappe.db.has_column("POS Profile", "custom_sales_closing_time"):
			profile_fields.append("custom_sales_closing_time")
		if frappe.db.has_column("POS Profile", "custom_enable_opening_date"):
			profile_fields.append("custom_enable_opening_date")

		if not profile_fields:
			return None, None

		profile_data = frappe.db.get_value(
			"POS Profile",
			pos_profile,
			profile_fields,
			as_dict=True,
		)
		if not profile_data:
			return None, None

		closing_time = None
		sales_closing_time = profile_data.get("custom_sales_closing_time")
		if sales_closing_time:
			closing_time = get_time(sales_closing_time)

		closing_date = None
		if profile_data.get("custom_enable_opening_date") and period_start_date:
			closing_date = getdate(period_start_date)

		return closing_time, closing_date

	def get_posting_date_and_time(self, invoice):
		"""Post on the sale date, which `invoice` has from its POS Invoices.

		An earlier day is posted at its end, after the stock entries of that day.
		"""
		closing_time, closing_date = self.get_sales_closing_time_and_date()
		merge_date = getdate(self.posting_date)
		posting_date = closing_date or getdate(invoice.posting_date or merge_date)
		if closing_time:
			return posting_date, closing_time
		if closing_date or posting_date == merge_date:
			return posting_date, get_time(self.posting_time)
		return posting_date, time(23, 59, 59)

	def process_merging_into_sales_invoice(self, data):
		sales_invoice = self.get_new_sales_invoice()
		sales_invoice = self.merge_pos_invoice_into(sales_invoice, data)

		posting_date, posting_time = self.get_posting_date_and_time(sales_invoice)

		sales_invoice.is_consolidated = 1
		# Sales Invoice.validate resets is_consolidated unless this flag is set
		sales_invoice.flags.is_consolidated = True
		sales_invoice.set_posting_time = 1

		sales_invoice.posting_date = posting_date
		sales_invoice.posting_time = posting_time

		sales_invoice.save()
		sales_invoice.submit()
		self.consolidated_invoice = sales_invoice.name

		return sales_invoice

	def process_merging_into_credit_notes(self, data):
		credit_notes = {}
		for key, value in data.items():
			if not value:
				continue

			credit_note = self.get_new_sales_invoice()
			credit_note.is_return = 1

			credit_note = self.merge_pos_invoice_into(credit_note, value)
			credit_note.return_against = key

			credit_note.is_consolidated = 1
			credit_note.flags.is_consolidated = True
			credit_note.set_posting_time = 1
			credit_note.posting_date, credit_note.posting_time = self.get_posting_date_and_time(credit_note)
			credit_note.save()
			credit_note.submit()
			credit_notes[key] = credit_note.name

		return credit_notes
