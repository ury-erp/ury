import frappe
from frappe import _
from frappe.utils import flt, get_link_to_form

from ury.ury.utils.menu_price import get_menu_rates


def validate(doc, method=None):
	validate_menu_price(doc)


def validate_menu_price(doc):
	"""Menu prices are changed on the URY Menu, which rebuilds its Item Prices.

	Only edits are refused. ERPNext adds missing Item Prices while an order is
	saved, and refusing those would refuse the order.
	"""
	if doc.is_new() or not any(
		doc.has_value_changed(field) for field in ("price_list_rate", "item_code", "price_list")
	):
		return

	menu_rate = get_menu_rates([doc.item_code], doc.price_list).get(doc.item_code)
	if menu_rate is None or flt(menu_rate) == flt(doc.price_list_rate):
		return

	menu = frappe.db.get_value("Price List", doc.price_list, "restaurant_menu")
	frappe.throw(
		_("The price of {0} comes from {1}, where it is {2}. Change it on the menu instead.").format(
			frappe.bold(doc.item_name or doc.item_code),
			get_link_to_form("URY Menu", menu),
			frappe.bold(frappe.format_value(menu_rate, {"fieldtype": "Currency", "options": "currency"}, doc)),
		),
		title=_("Menu Price"),
	)
