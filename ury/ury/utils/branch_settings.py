# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Per-branch restaurant settings.

These settings used to live on the deprecated ``URY Restaurant`` doctype (one
record per branch, looked up by ``URY Restaurant.branch``). They are now
custom fields in the "Restaurant Details" section of ERPNext ``Branch``. All
runtime code reads them through this module; nothing reads URY Restaurant.
"""

import frappe

BRANCH_SETTING_FIELDS = (
	"company",
	"custom_invoice_series_prefix",
	"custom_aggregator_series_prefix",
	"custom_active_menu",
	"custom_default_tax_template",
	"custom_default_room",
	"custom_room_wise_menu",
	"custom_order_type_wise_menu",
)

MENU_FOR_ROOM_FIELD = "custom_menu_for_room"
ORDER_TYPE_MENU_FIELD = "custom_order_type_menu"


def get_branch_settings(branch):
	"""Return the restaurant settings of ``branch`` as a ``frappe._dict``.

	Returns an empty dict when ``branch`` is falsy or does not exist.
	"""
	if not branch:
		return frappe._dict()
	settings = frappe.db.get_value("Branch", branch, BRANCH_SETTING_FIELDS, as_dict=True)
	return settings or frappe._dict()


def _get_child_menu(branch, doctype, parentfield, filters):
	"""Menu from a Menu for Room / Order Type Menu row on ``branch``."""
	return frappe.db.get_value(
		doctype,
		{"parenttype": "Branch", "parent": branch, "parentfield": parentfield, **filters},
		"menu",
	)


def get_branch_room_menu(branch, room):
	"""The Menu for Room row of ``room`` on ``branch``, ignoring the room-wise
	switch and with no fallback. None when there is no row."""
	if not branch or not room:
		return None
	return _get_child_menu(branch, "Menu for Room", MENU_FOR_ROOM_FIELD, {"room": room})


def get_branch_order_type_menu(branch, order_type):
	"""The Order Type Menu row of ``order_type`` on ``branch``, ignoring the
	order-type-wise switch and with no fallback. None when there is no row."""
	if not branch or not order_type:
		return None
	return _get_child_menu(branch, "Order Type Menu", ORDER_TYPE_MENU_FIELD, {"order_type": order_type})


def get_branch_menu(branch, room=None, order_type=None, cashier=False):
	"""Resolve the URY Menu for ``branch``.

	Same precedence as the former URY Restaurant resolution:
	1. ``room`` given and room-wise menu on: the room's row, else the default menu.
	2. ``cashier`` with ``order_type`` and order-type-wise menu on: the order
	   type's row, else the default menu.
	3. Otherwise the default menu (``custom_active_menu``).

	Returns None when nothing is configured; callers decide whether to throw.
	"""
	settings = get_branch_settings(branch)
	if not settings:
		return None

	menu = None
	if room:
		if settings.custom_room_wise_menu:
			menu = _get_child_menu(branch, "Menu for Room", MENU_FOR_ROOM_FIELD, {"room": room})
	elif cashier and order_type:
		if settings.custom_order_type_wise_menu:
			menu = _get_child_menu(
				branch, "Order Type Menu", ORDER_TYPE_MENU_FIELD, {"order_type": order_type}
			)

	return menu or settings.custom_active_menu or None


def get_branch_series_prefix(branch, aggregator=False):
	"""Invoice naming-series prefix for ``branch``.

	For aggregator orders the aggregator prefix wins when set; otherwise the
	invoice prefix is used. Returns None when neither is set, so callers keep
	the POS Profile's default series (same as the former behaviour).
	"""
	settings = get_branch_settings(branch)
	if aggregator and settings.get("custom_aggregator_series_prefix"):
		return settings.custom_aggregator_series_prefix
	return settings.get("custom_invoice_series_prefix") or None
