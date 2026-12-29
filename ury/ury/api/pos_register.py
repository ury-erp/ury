"""Endpoints used by the POS register screen modes."""

import json

import frappe
from erpnext.accounts.doctype.loyalty_program.loyalty_program import (
	get_loyalty_program_details_with_points,
)
from frappe import _
from frappe.utils import cint, flt

from ury.ury.doctype.ury_order.ury_order import (
	_apply_invoice_discount,
	_enforce_order_access,
	_is_merged_bill,
	_resolve_menu_for_sync,
	_validate_additional_discount,
	get_redeemable_loyalty_points,
	price_items_for_invoice,
)
from ury.ury.hooks.ury_pos_invoice import apply_staff_discount_policy
from ury.ury.utils.branch_settings import get_branch_menu, get_branch_settings
from ury.ury_pos.api import getBranch
from ury.ury_pos.default_customer import resolve_default_customer

TILE_LAYOUT_ROLES = {"URY Manager", "URY Admin", "System Manager"}
TILE_TYPES = ("course", "item", "action")
TILE_SIZES = ("1x1", "2x1", "2x2")
TILE_COLORS = ("slate", "red", "orange", "amber", "green", "teal", "blue", "violet", "pink")
MAX_TILES = 200
MAX_LAYOUT_BYTES = 64 * 1024


def _get_own_profile(pos_profile):
	profile = frappe.get_doc("POS Profile", pos_profile)
	if profile.branch != getBranch():
		frappe.throw(_("Not permitted to use this POS Profile"), frappe.PermissionError)
	return profile


def _invalid_layout(reason):
	frappe.throw(_("Invalid tile layout: {0}").format(reason), frappe.ValidationError)


def _is_name(value):
	return isinstance(value, str) and 0 < len(value) <= 140


def _check_layout_size(text):
	if len(text.encode("utf-8")) > MAX_LAYOUT_BYTES:
		_invalid_layout(_("it is larger than 64 KB"))


def _validate_tile_layout(layout):
	"""Return a clean copy of the layout, or throw."""
	if isinstance(layout, str):
		_check_layout_size(layout)
		try:
			layout = json.loads(layout)
		except ValueError:
			_invalid_layout(_("it is not valid JSON"))

	if not isinstance(layout, dict) or set(layout) - {"version", "tiles", "courseOrder"}:
		_invalid_layout(_("expected version, tiles and courseOrder"))
	if type(layout.get("version")) is not int or layout["version"] != 1:
		_invalid_layout(_("unsupported version"))

	tiles = layout.get("tiles")
	course_order = layout.get("courseOrder", [])
	if not isinstance(tiles, list) or len(tiles) > MAX_TILES:
		_invalid_layout(_("tiles must be a list of at most {0}").format(MAX_TILES))
	if not isinstance(course_order, list) or not all(_is_name(course) for course in course_order):
		_invalid_layout(_("courseOrder must be a list of course names"))

	clean_tiles = []
	for tile in tiles:
		if not isinstance(tile, dict) or set(tile) - {"type", "id", "size", "color"}:
			_invalid_layout(_("unknown tile field"))
		if tile.get("type") not in TILE_TYPES:
			_invalid_layout(_("unknown tile type"))
		if not _is_name(tile.get("id")):
			_invalid_layout(_("tile id is missing"))
		if tile.get("size") not in TILE_SIZES:
			_invalid_layout(_("unknown tile size"))
		# A tile without a colour uses the default one.
		if tile.get("color") is not None and tile["color"] not in TILE_COLORS:
			_invalid_layout(_("unknown tile colour"))
		clean_tiles.append({key: value for key, value in tile.items() if value is not None})

	return {"version": 1, "tiles": clean_tiles, "courseOrder": course_order}


@frappe.whitelist(methods=["POST"])
def save_pos_tile_layout(pos_profile, layout):
	if not TILE_LAYOUT_ROLES.intersection(frappe.get_roles()):
		frappe.throw(_("Not permitted to change the tile layout"), frappe.PermissionError)
	_get_own_profile(pos_profile)

	clean = _validate_tile_layout(layout)
	text = json.dumps(clean, separators=(",", ":"), ensure_ascii=False)
	_check_layout_size(text)
	frappe.db.set_value("POS Profile", pos_profile, "custom_pos_tile_layout", text)
	return clean


@frappe.whitelist()
def preview_order_totals(
	pos_profile, items, order_type, customer=None, table=None, room=None, aggregator_id=None
):
	"""Totals `sync_order` would produce for a new cart. Writes nothing."""
	if isinstance(items, str):
		items = json.loads(items)

	profile = _get_own_profile(pos_profile)
	branch = profile.branch
	if table and frappe.db.get_value("URY Table", table, "branch") != branch:
		frappe.throw(_("Not permitted to use a table outside your branch"), frappe.PermissionError)

	if not items:
		return {
			"net_total": 0,
			"taxes": [],
			"total_taxes": 0,
			"grand_total": 0,
			"rounded_total": 0,
		}

	if not customer:
		customer = resolve_default_customer(profile, order_type)

	# Same precedence as sync_order: a table decides its own menu; otherwise the
	# price list follows the order type and courses follow the room.
	if table:
		menu = price_menu = _resolve_menu_for_sync(branch, table=table)
	else:
		price_menu = get_branch_menu(branch, order_type=order_type, cashier=True)
		menu = _resolve_menu_for_sync(branch, room=room, order_type=order_type) or frappe.db.get_value(
			"URY Menu", {"branch": branch}, "name"
		)

	if order_type == "Aggregators":
		price_list = frappe.db.get_value(
			"Aggregator Settings",
			{"customer": customer, "parent": branch, "parenttype": "Branch"},
			"price_list",
		)
		if not price_list:
			frappe.throw(
				_("Price list for customer {0} in branch {1} not found in Aggregator Settings.").format(
					customer, branch
				)
			)
	else:
		price_list = frappe.db.get_value("Price List", dict(restaurant_menu=price_menu, enabled=1))

	template = None
	if (
		table
		or order_type != "Aggregators"
		or frappe.db.get_value("Branch", branch, "custom_no_taxes") == 0
	):
		template = get_branch_settings(branch).get("custom_default_tax_template")

	# ERPNext may auto-insert or update Item Prices while filling item details;
	# the savepoint keeps the preview read only.
	frappe.db.savepoint("ury_preview_totals")
	try:
		invoice = frappe.new_doc("POS Invoice")
		invoice.is_pos = 1
		invoice.branch = branch
		invoice.pos_profile = pos_profile
		invoice.company = profile.company
		invoice.currency = profile.currency
		invoice.customer = customer
		invoice.order_type = order_type
		invoice.restaurant_table = table
		invoice.custom_aggregator_id = aggregator_id
		invoice.taxes_and_charges = template
		invoice.selling_price_list = price_list
		for row in price_items_for_invoice(items, price_list, pos_profile, branch, menu):
			invoice.append("items", row)

		invoice.set_missing_values(for_validate=True)
		invoice.calculate_taxes_and_totals()

		return {
			"net_total": flt(invoice.net_total),
			"taxes": [
				{"description": tax.description, "amount": flt(tax.tax_amount)} for tax in invoice.taxes
			],
			"total_taxes": flt(invoice.total_taxes_and_charges),
			"grand_total": flt(invoice.grand_total),
			"rounded_total": flt(invoice.rounded_total),
		}
	finally:
		frappe.db.rollback(save_point="ury_preview_totals")


@frappe.whitelist()
def preview_bill_discount(invoice, discount_type, discount_value):
	"""Totals `make_invoice` would produce for a saved draft with this discount. Writes nothing."""
	doc = frappe.get_doc("POS Invoice", invoice)
	if doc.branch != getBranch() or not frappe.has_permission("POS Invoice", "read", doc=doc):
		frappe.throw(_("Not permitted to access this order"), frappe.PermissionError)
	_enforce_order_access(doc, require_modify=True)
	if doc.docstatus != 0:
		frappe.throw(_("A discount can only be applied to an open bill."), frappe.ValidationError)
	if _is_merged_bill(doc):
		frappe.throw(
			_("A discount cannot be applied to a merged bill. Remove the discount to settle it."),
			frappe.ValidationError,
		)

	discount_type = (discount_type or "percentage").strip().lower()
	discount = _validate_additional_discount(discount_value, doc.pos_profile, discount_type)
	profile = frappe.get_cached_doc("POS Profile", doc.pos_profile)

	# The document is changed in memory only and never saved.
	_apply_invoice_discount(doc, discount, discount_type, profile, True)
	doc.calculate_taxes_and_totals()
	# Settlement enforces the staff discount caps when it saves.
	apply_staff_discount_policy(doc)

	return {
		"discount_amount": flt(doc.discount_amount),
		"net_total": flt(doc.net_total),
		"total_taxes": flt(doc.total_taxes_and_charges),
		"grand_total": flt(doc.grand_total),
		"rounded_total": flt(doc.rounded_total),
	}


@frappe.whitelist()
def get_delivery_riders():
	"""Enabled users of the caller's branch."""
	return frappe.db.sql(
		"""SELECT DISTINCT u.name, u.full_name
		FROM `tabURY User` AS a
		INNER JOIN `tabUser` AS u ON u.name = a.user
		WHERE a.parent = %s AND a.parenttype = 'Branch' AND u.enabled = 1
		ORDER BY u.full_name""",
		(getBranch(),),
		as_dict=True,
	)


@frappe.whitelist()
def get_open_bill_riders():
	"""Riders who have an open bill in the caller's branch."""
	return frappe.db.sql(
		"""SELECT DISTINCT i.custom_delivery_rider AS name, u.full_name
		FROM `tabPOS Invoice` AS i
		LEFT JOIN `tabUser` AS u ON u.name = i.custom_delivery_rider
		WHERE i.branch = %s AND i.status = 'Draft' AND i.custom_delivery_rider IS NOT NULL
			AND i.custom_delivery_rider != ''
		ORDER BY u.full_name""",
		(getBranch(),),
		as_dict=True,
	)


@frappe.whitelist(methods=["POST"])
def set_delivery_rider(invoice, rider=None):
	"""Assign or clear (blank `rider`) the rider of a draft Delivery bill."""
	doc = frappe.get_doc("POS Invoice", invoice)
	if doc.branch != getBranch() or not frappe.has_permission("POS Invoice", "write", doc=doc):
		frappe.throw(_("Not permitted to modify this order"), frappe.PermissionError)
	_enforce_order_access(doc, require_modify=True)
	if doc.docstatus != 0 or doc.order_type != "Delivery":
		frappe.throw(_("A rider can only be set on an open Delivery bill."), frappe.ValidationError)

	rider = rider or None
	if rider and rider not in {row["name"] for row in get_delivery_riders()}:
		frappe.throw(_("{0} is not a user of this branch.").format(rider), frappe.ValidationError)

	# `modified` is left alone so an open cart is not reported as stale.
	doc.db_set("custom_delivery_rider", rider, update_modified=False)
	return {"name": doc.name, "custom_delivery_rider": rider}


@frappe.whitelist()
def get_loyalty_info(customer, company, invoice_total=None):
	"""The customer's points and how many of them this bill can take."""
	getBranch()
	frappe.has_permission("Customer", doc=customer, throw=True)

	info = {
		"loyalty_program": None,
		"points": 0,
		"conversion_factor": 0,
		"max_redeemable_points": 0,
		"max_redeemable_amount": 0,
	}
	program = frappe.db.get_value("Customer", customer, "loyalty_program")
	if not program:
		return info

	details = get_loyalty_program_details_with_points(customer, program, company=company)
	if details.company and details.company != company:
		return info

	points = max(cint(details.loyalty_points), 0)
	factor = flt(details.conversion_factor)
	redeemable = 0
	if points and factor > 0 and details.expense_account:
		redeemable = min(points, get_redeemable_loyalty_points(customer, program, company))
	if redeemable and invoice_total not in (None, ""):
		# The margin keeps a float quotient such as 2.9999999 from losing a point.
		redeemable = min(redeemable, max(int(flt(invoice_total) / factor + 1e-9), 0))

	info.update(
		loyalty_program=program,
		points=points,
		conversion_factor=factor,
		max_redeemable_points=redeemable,
		max_redeemable_amount=flt(redeemable * factor, 2),
	)
	return info
