import frappe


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
