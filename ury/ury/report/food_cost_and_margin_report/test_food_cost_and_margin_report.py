from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, nowdate

from ury.ury.report.food_cost_and_margin_report.food_cost_and_margin_report import execute


class TestFoodCostAndMarginReport(FrappeTestCase):
	def test_expired_price_does_not_add_a_second_row(self):
		suffix = frappe.generate_hash(length=6)
		buying, selling = (
			frappe.get_doc(
				{
					"doctype": "Price List",
					"price_list_name": f"PROD10 {side} {suffix}",
					"currency": "INR",
					side: 1,
				}
			)
			.insert()
			.name
			for side in ("buying", "selling")
		)
		item = (
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": f"PROD10 Butter {suffix}",
					"item_group": frappe.db.get_value("Item Group", {"is_group": 0}),
					"stock_uom": "Kg",
				}
			)
			.insert()
			.name
		)
		for price in (
			{
				"price_list": buying,
				"price_list_rate": 300,
				"valid_from": add_days(nowdate(), -60),
				"valid_upto": add_days(nowdate(), -30),
			},
			{"price_list": buying, "price_list_rate": 500, "valid_from": add_days(nowdate(), -29)},
			{"price_list": selling, "price_list_rate": 1000},
			{"price_list": selling, "price_list_rate": 2000, "valid_from": add_days(nowdate(), 5)},
		):
			frappe.get_doc({"doctype": "Item Price", "item_code": item, "uom": "Kg", **price}).insert()

		profile = SimpleNamespace(buying_price_list=buying, selling_price_list=selling)
		with patch(
			"ury.ury.report.food_cost_and_margin_report.food_cost_and_margin_report.get_branch_pos_profile",
			return_value="PROFILE",
		), patch.object(frappe, "get_doc", return_value=profile):
			columns, rows = execute({"branch": "BRANCH"})

		fieldnames = [column["fieldname"] for column in columns]
		food_cost = fieldnames.index("Food Cost")
		self.assertEqual([row[fieldnames.index("Selling Price")] for row in rows], [1000])
		self.assertEqual([row[food_cost] for row in rows], [500])
