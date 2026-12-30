import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import get_datetime_in_timezone, get_system_timezone, now_datetime

from ury.ury.class_overrides.report import CustomReport


class TestReportSystemTime(FrappeTestCase):
	def setUp(self):
		# Put the database at least six hours away from the site time zone.
		site_offset = get_datetime_in_timezone(get_system_timezone()).utcoffset().total_seconds()
		frappe.db.sql("SET time_zone = %s", "-06:00" if site_offset > 0 else "+06:00")
		self.addCleanup(frappe.db.sql, "SET time_zone = DEFAULT")

	def assertSystemTime(self, value):
		self.assertLess(abs((now_datetime() - value).total_seconds()), 60)

	def test_query_report_uses_system_time(self):
		report = CustomReport({"doctype": "Report", "query": "SELECT NOW() AS `now`"})
		_columns, rows = report.execute_query_report({})
		self.assertSystemTime(rows[0][0])

	def test_script_report_uses_system_time(self):
		report = CustomReport({"doctype": "Report", "is_standard": "Yes", "disable_prepared_report_automation": 1})
		report.execute_module = lambda filters: frappe.db.sql("SELECT NOW()")
		self.assertSystemTime(report.execute_script_report({})[0][0])
