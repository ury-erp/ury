import frappe
from frappe import _
from frappe.model.document import Document


class URYBranchOperatingException(Document):
	def validate(self):
		self.validate_unique_branch_date()
		self.validate_opening_hours()

	def validate_unique_branch_date(self):
		duplicate = frappe.db.exists(
			"URY Branch Operating Exception",
			{
				"branch": self.branch,
				"exception_date": self.exception_date,
				"name": ["!=", self.name or ""],
			},
		)
		if duplicate:
			frappe.throw(
				_("An operating exception already exists for branch {0} on {1}: {2}").format(
					self.branch, self.exception_date, duplicate
				)
			)

	def validate_opening_hours(self):
		if bool(self.open_time) != bool(self.close_time):
			frappe.throw(_("Set both opening and closing time, or neither"))

		if self.is_closed and (self.open_time or self.close_time):
			frappe.throw(_("A closed day cannot have opening hours"))
