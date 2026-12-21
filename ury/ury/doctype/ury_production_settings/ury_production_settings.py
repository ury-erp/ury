import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

from ury.ury.api.ury_production_settings import (
	DEFAULT_FORECAST_WEEKS,
	MAX_DIP_DOWNLIFT_PERCENT,
	MAX_FORECAST_WEEKS_AGO,
)

WEIGHT_TOTAL = 100.0
WEIGHT_TOLERANCE = 0.01


class URYProductionSettings(Document):
	def validate(self):
		self.validate_sales_forecast_weeks()
		self.validate_sales_forecast_week_count()
		self.validate_dip_downlift_percent()

	def validate_dip_downlift_percent(self):
		if self.dip_downlift_percent is None or self.dip_downlift_percent == "":
			return
		percent = flt(self.dip_downlift_percent)
		if percent < 0 or percent > MAX_DIP_DOWNLIFT_PERCENT:
			frappe.throw(
				_("Low Sales Day Reduction (%) must be between 0 and {0}").format(
					MAX_DIP_DOWNLIFT_PERCENT
				)
			)

	def validate_sales_forecast_week_count(self):
		count = cint(self.sales_forecast_week_count)
		if count <= 0:
			return

		if count > MAX_FORECAST_WEEKS_AGO:
			frappe.throw(
				_("Number of Weeks ({0}) cannot be more than {1}").format(count, MAX_FORECAST_WEEKS_AGO)
			)

		rows = self.get("sales_forecast_weeks") or []
		if rows:
			if count > len(rows):
				frappe.throw(
					_("Number of Weeks ({0}) cannot be more than the {1} rows in Sales Forecast Weeks").format(
						count, len(rows)
					)
				)
		elif count > len(DEFAULT_FORECAST_WEEKS):
			frappe.throw(
				_("Number of Weeks ({0}) cannot be more than the {1} default weeks").format(
					count, len(DEFAULT_FORECAST_WEEKS)
				)
			)

	def validate_sales_forecast_weeks(self):
		rows = self.get("sales_forecast_weeks") or []
		if not rows:
			return

		seen_weeks = set()
		total = 0.0
		for row in rows:
			weeks_ago = cint(row.weeks_ago)
			if weeks_ago < 1 or weeks_ago > MAX_FORECAST_WEEKS_AGO:
				frappe.throw(
					_("Row {0}: Weeks Ago must be between 1 and {1}").format(row.idx, MAX_FORECAST_WEEKS_AGO)
				)
			if weeks_ago in seen_weeks:
				frappe.throw(_("Sales Forecast Weeks: Weeks Ago {0} is listed more than once").format(weeks_ago))
			seen_weeks.add(weeks_ago)

			weight = flt(row.weight)
			if weight <= 0:
				frappe.throw(_("Row {0}: Weight must be greater than 0").format(row.idx))
			total += weight

		if abs(total - WEIGHT_TOTAL) > WEIGHT_TOLERANCE:
			frappe.throw(
				_("Sales Forecast Weeks weights must total 100%. Current total: {0}%").format(flt(total, 2))
			)
