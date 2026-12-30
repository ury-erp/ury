# Copyright (c) 2024, Tridz and contributors
# For license information, please see license.txt

import frappe
from ury.ury_pos.api import get_branch_pos_profile
from frappe.utils import flt
from operator import itemgetter

from ury.ury.services.bom_cost_resolver import get_rate_per_stock_unit, resolve_product_bundle_cost
from ury.ury.utils.menu_price import get_selling_rates

def execute(filters=None):
	# frappe.msgprint(title='Message',indicator='red',msg=("Complete Order Taker Checklist"))
	branch = filters.get("branch")
	pos_profile = get_branch_pos_profile(branch)
	pos_prof = frappe.get_doc('POS Profile' , pos_profile)
	if pos_prof.buying_price_list == "" or pos_prof.buying_price_list == None:
		frappe.throw("Please set a Buying Price List in the POS Profile.")
	buying_price_list = pos_prof.buying_price_list
	price_list = pos_prof.selling_price_list
	columns, data = [], []
	unsorted_data = []
	non_pb_items = frappe.db.sql('''
		SELECT DISTINCT
			a.item_name AS "Item Name",
			a.item_code AS "Item Code"
		FROM `tabItem` a
		LEFT JOIN `tabItem Price` c ON (
			c.item_code = a.item_code
			AND c.`price_list` = %(price_list)s
			AND c.selling = 1
		)
		LEFT JOIN `tabProduct Bundle` d ON d.new_item_code = a.item_code
		WHERE
			c.item_code IS NOT NULL
			AND EXISTS (
				SELECT 1 FROM `tabItem Price` b
				WHERE b.item_code = a.item_code
				AND b.`price_list` = %(buying_price_list)s
				AND b.buying = 1
			)
			AND d.new_item_code IS NULL
		GROUP BY 
			a.item_name
		ORDER BY 
			a.item_name ASC
	''', {"price_list": price_list, "buying_price_list": buying_price_list}, as_dict=True)
	data = []
	for item in _with_selling_price(non_pb_items, price_list):
		food_cost = get_rate_per_stock_unit(item["Item Code"], buying_price_list)
		if food_cost is not None:
			unsorted_data.append(get_item_data(item, food_cost))

	pb_items = frappe.db.sql('''
		SELECT DISTINCT
			a.item_name AS "Item Name",
			a.item_code AS "Item Code"
		FROM `tabItem` a
		LEFT JOIN `tabItem Price` b ON (
			b.item_code = a.item_code
			AND b.`price_list` = %(price_list)s
			AND b.selling = 1
		)
		LEFT JOIN `tabProduct Bundle` d ON d.new_item_code = a.item_code
		WHERE
			b.item_code IS NOT NULL
			AND d.new_item_code IS NOT NULL
		GROUP BY 
			a.item_name
		ORDER BY 
			a.item_name ASC
	''', {"price_list": price_list}, as_dict=True)

	for item in _with_selling_price(pb_items, price_list):
		bundle = resolve_product_bundle_cost(item["Item Code"], buying_price_list)
		if bundle["complete"]:
			item_data = get_item_data(item, bundle["cost"])
			item_data["Food Cost"] = round_half_up(bundle["cost"])
			unsorted_data.append(item_data)

	if unsorted_data != []:
		sorted_data = sorted(unsorted_data, key=itemgetter('Food Cost Percentage'),reverse=True)
		num_items_to_display = 3
		if len(sorted_data) <= num_items_to_display * 2:
			display_items = list(sorted_data)
		else:
			display_items = sorted_data[:num_items_to_display] + sorted_data[-num_items_to_display:]
		# frappe.msgprint(title='Message',indicator='red',msg=("Complete Order Taker Checklist"))
		total_rows = len(display_items)
		for index, dat in enumerate(display_items):
			red = max(0, min(255, int(255 - (255 * index / total_rows))))
			green = max(0, min(255, int(255 * index / total_rows)))

			if index < total_rows/2:
				color = f'rgb(255, {green}, 0)'
			else:
				color = f'rgb({red}, 255, 0)'

			# Create a row with the 'Food Cost' value and colored background
			row = [
				f' {dat["Item Name"]} <span style="display: block; width: 100%; background-color: {color};"><hr style="height: 10px;"></span>',
				dat["Selling Price"],
				dat["Food Cost"],
				dat["Food Cost Percentage"],
				dat["Gross Profit"],
				dat["Gross Profit Percentage"]
			]
			data.append(row)
	columns = ["Item Name","Selling Price","Food Cost","Food Cost Percentage","Gross Profit","Gross Profit Percentage"]
	return columns, data


def get_item_data(item, food_cost):
	selling_price = item["Selling Price"]
	gross_profit = selling_price - food_cost
	return {
		"Item Name": item["Item Name"],
		"Selling Price": selling_price,
		"Food Cost": food_cost,
		"Food Cost Percentage": round_half_up(food_cost / selling_price * 100) if selling_price else 0,
		"Gross Profit": round_half_up(gross_profit),
		"Gross Profit Percentage": round_half_up(gross_profit / selling_price * 100) if selling_price else 0,
	}


def round_half_up(value):
	return flt(value, 2, rounding_method="Commercial Rounding")


def _with_selling_price(items, price_list):
	"""Items sold at a general price, with that price set as "Selling Price"."""
	rates = get_selling_rates([item["Item Code"] for item in items], price_list)
	return [{**item, "Selling Price": rates[item["Item Code"]]} for item in items if item["Item Code"] in rates]
