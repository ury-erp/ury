import frappe
from frappe.utils import getdate, nowdate

GENERAL_PRICE_FIELDS = ("uom", "customer", "supplier", "batch_no", "packing_unit", "valid_from", "valid_upto")


def get_menu_rates(item_codes, price_list):
	"""Return ``{item_code: rate}`` for the items on the URY Menu that owns `price_list`.

	These are the rates the POS shows. Items missing from the menu are left out,
	and so is every item of a price list without a menu, such as an aggregator's.
	"""
	item_codes = [code for code in (item_codes or []) if code]
	if not item_codes or not price_list:
		return {}

	PriceList = frappe.qb.DocType("Price List")
	MenuItem = frappe.qb.DocType("URY Menu Item")
	rows = (
		frappe.qb.from_(PriceList)
		.inner_join(MenuItem)
		.on((MenuItem.parent == PriceList.restaurant_menu) & (MenuItem.parenttype == "URY Menu"))
		.select(MenuItem.item, MenuItem.rate)
		.where((PriceList.name == price_list) & MenuItem.item.isin(item_codes))
		.orderby(MenuItem.idx)
	).run(as_dict=True)

	rates = {}
	for row in rows:
		rates.setdefault(row.item, row.rate)
	return rates


def get_selling_rates(item_codes, price_list):
	"""Return ``{item_code: rate}`` for one stock unit, sold to anyone, today.

	The menu's own rate wins, then a general Item Price: a price for a box, a
	customer or other dates is not the item's rate. Only a price list without a
	menu, such as an aggregator's, falls back to any price it has.
	"""
	rates = get_menu_rates(item_codes, price_list)
	missing = [code for code in (item_codes or []) if code and code not in rates]
	if not missing or not price_list:
		return rates

	rows = frappe.get_all(
		"Item Price",
		filters={"item_code": ["in", missing], "price_list": price_list},
		fields=["item_code", "price_list_rate", *GENERAL_PRICE_FIELDS],
		order_by="valid_from desc, modified desc",
	)
	if not rows:
		return rates

	stock_uoms = get_stock_uoms(missing)
	for row in rows:
		if is_general_price(row, stock_uoms.get(row.item_code)):
			rates.setdefault(row.item_code, row.price_list_rate)
	if not frappe.db.get_value("Price List", price_list, "restaurant_menu"):
		for row in rows:
			rates.setdefault(row.item_code, row.price_list_rate)
	return rates


def is_general_price(row, stock_uom):
	"""Whether an Item Price is for one stock unit, for anyone, and valid today."""
	today = getdate(nowdate())
	return (
		row.uom in (None, "", stock_uom)
		and not (row.customer or row.supplier or row.batch_no or row.packing_unit)
		and (not row.valid_from or getdate(row.valid_from) <= today)
		and (not row.valid_upto or getdate(row.valid_upto) >= today)
	)


def get_stock_uoms(item_codes):
	return dict(
		frappe.get_all(
			"Item", filters={"name": ["in", list(item_codes)]}, fields=["name", "stock_uom"], as_list=True
		)
	)
