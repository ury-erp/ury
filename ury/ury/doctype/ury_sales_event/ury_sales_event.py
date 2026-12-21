import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate, today


class URYSalesEvent(Document):
	def validate(self):
		if not self.to_date:
			self.to_date = self.from_date

		if getdate(self.to_date) < getdate(self.from_date):
			frappe.throw(_("To Date cannot be before From Date."))

		if self.event_type == "Expected Low Sales (Dip)" and flt(self.forecast_adjustment_percent) > 0:
			frappe.throw(
				_(
					"A low sales day cannot have a positive forecast adjustment. Use a negative value, or 0 for the default reduction."
				)
			)

		# flt: validate() runs before Frappe casts numeric fields, so API input may still be a string.
		if self.forecast_adjustment_percent not in (None, "") and not (
			-90 <= flt(self.forecast_adjustment_percent) <= 200
		):
			frappe.throw(_("Forecast Adjustment (%) must be between -90 and 200."))

		self._warn_overlap()

	def before_insert(self):
		self.recorded_after_event = 1 if getdate(self.to_date or self.from_date) < getdate(today()) else 0

	def _warn_overlap(self):
		filters = {
			"branch": self.branch,
			"event_type": self.event_type,
			"from_date": ["<=", self.to_date],
			"to_date": [">=", self.from_date],
		}
		if self.name:
			filters["name"] = ["!=", self.name]

		overlapping = frappe.get_all(
			"URY Sales Event",
			filters=filters,
			limit=1,
			pluck="name",
		)
		if overlapping:
			frappe.msgprint(
				_("An event of the same type already covers part of this date range for this branch: {0}.").format(
					overlapping[0]
				),
				indicator="orange",
				alert=True,
			)
