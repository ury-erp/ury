import frappe
from frappe.core.doctype.report.report import Report
from frappe.utils import get_datetime_in_timezone, get_system_timezone


def use_system_time_zone():
	"""Make CURDATE() and NOW() follow the System Settings time zone on this connection."""
	offset = get_datetime_in_timezone(get_system_timezone()).isoformat()[-6:]
	frappe.db.sql("SET time_zone = %s", offset)


class CustomReport(Report):
	def execute_script_report(self, filters):
		use_system_time_zone()
		return super().execute_script_report(filters)

	def execute_query_report(self, filters):
		use_system_time_zone()
		# The Query Report frontend omits filters left blank, but a query report's
		# SQL may still reference %(fieldname)s for optional filters. Supply the
		# missing keys from the report's filter definitions (blank when unset)
		# instead of letting frappe.db.sql raise KeyError on the missing param.
		if isinstance(filters, dict):
			for f in self.filters:
				if f.fieldname and f.fieldname not in filters:
					default = f.default or ""
					filters[f.fieldname] = default.strip() if isinstance(default, str) else default
		return super().execute_query_report(filters)
