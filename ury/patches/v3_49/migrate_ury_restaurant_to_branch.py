"""Move URY Restaurant settings onto Branch.

URY Restaurant is deprecated; Branch now carries the restaurant settings as
custom fields. This patch:

1. Creates/updates the Branch custom fields and applies the deprecation
   properties to the `restaurant` custom fields (and drops the `branch`
   fetch_from on POS Profile).
2. For each URY Restaurant (oldest first) that points at an existing Branch,
   copies each setting to the Branch only where the Branch value is empty.
   The first restaurant on a branch wins; later ones are logged and skipped.
3. Copies Menu for Room / Order Type Menu rows to Branch when the Branch has
   none yet.
4. Sets POS Profile.company_address from the restaurant address when empty and
   the address is linked to the profile's company (ERPNext rejects unlinked
   company addresses when POS invoices are consolidated); others are logged.

Re-running is a no-op. Writes bypass Branch.save() so existing branches are
not revalidated.
"""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.utils import now

from ury.setup_customizations import get_custom_fields

LOG_TITLE = "URY Restaurant migration"
DEPRECATION_NOTE = "DEPRECATED: Will be removed in future. Use Branch instead."

# URY Restaurant fieldname -> Branch fieldname
SCALAR_FIELD_MAP = {
	"company": "company",
	"invoice_series_prefix": "custom_invoice_series_prefix",
	"aggregator_series_prefix": "custom_aggregator_series_prefix",
	"active_menu": "custom_active_menu",
	"default_tax_template": "custom_default_tax_template",
	"default_room": "custom_default_room",
	"room_wise_menu": "custom_room_wise_menu",
	"order_type_wise_menu": "custom_order_type_wise_menu",
}

# (restaurant parentfield, Branch parentfield, child doctype, copied columns)
CHILD_TABLES = (
	("menu_for_room", "custom_menu_for_room", "Menu for Room", ("menu", "room")),
	("order_type_menu", "custom_order_type_menu", "Order Type Menu", ("order_type", "menu")),
)

RESTAURANT_FIELD_DOCTYPES = ("POS Profile", "POS Opening Entry", "POS Invoice", "Sales Invoice")
CLEAR_CACHE_DOCTYPES = ("Branch", "POS Profile", "POS Opening Entry", "POS Invoice", "Sales Invoice")


def execute():
	_apply_custom_fields()
	_apply_deprecation_properties()

	if not frappe.db.table_exists("URY Restaurant"):
		_clear_caches()
		return

	restaurants = frappe.get_all(
		"URY Restaurant",
		fields=["name", "branch", "address", *SCALAR_FIELD_MAP],
		order_by="creation asc",
	)
	seen_branches = set()
	for restaurant in restaurants:
		if not should_migrate(restaurant, seen_branches, frappe.db.exists("Branch", restaurant.branch or "")):
			continue
		seen_branches.add(restaurant.branch)
		_migrate_restaurant(restaurant)

	_clear_caches()


def _apply_custom_fields():
	all_fields = get_custom_fields()
	subset = {"Branch": all_fields["Branch"]}
	for doctype in RESTAURANT_FIELD_DOCTYPES:
		subset[doctype] = [df for df in all_fields.get(doctype, []) if df["fieldname"] == "restaurant"]
	subset["POS Profile"] += [df for df in all_fields["POS Profile"] if df["fieldname"] == "branch"]
	create_custom_fields(subset, update=True)


def _apply_deprecation_properties():
	"""create_custom_fields only sets keys present in the dict, so a removed
	fetch_from must be cleared explicitly."""
	for doctype in RESTAURANT_FIELD_DOCTYPES:
		name = f"{doctype}-restaurant"
		if frappe.db.exists("Custom Field", name):
			frappe.db.set_value(
				"Custom Field",
				name,
				{"fetch_from": None, "hidden": 1, "reqd": 0, "description": DEPRECATION_NOTE},
			)
	if frappe.db.exists("Custom Field", "POS Profile-branch"):
		frappe.db.set_value("Custom Field", "POS Profile-branch", {"fetch_from": None})


def should_migrate(restaurant, seen_branches, branch_exists):
	"""Decide whether a restaurant is migrated; log the reason when it is not."""
	if not restaurant.get("branch"):
		_log(f"{restaurant.name}: no branch set, skipped")
		return False
	if not branch_exists:
		_log(f"{restaurant.name}: branch {restaurant.branch} does not exist, skipped")
		return False
	if restaurant.branch in seen_branches:
		_log(f"{restaurant.name}: branch {restaurant.branch} already migrated from an earlier restaurant, skipped")
		return False
	return True


def get_branch_updates(restaurant, branch_values):
	"""Return {branch_field: value} for settings that are set on the restaurant
	and empty on the Branch (fill-only-empty)."""
	updates = {}
	for source, target in SCALAR_FIELD_MAP.items():
		value = restaurant.get(source)
		if value in (None, "", 0):
			continue
		if branch_values.get(target) in (None, "", 0):
			updates[target] = value
	return updates


def build_child_rows(source_rows, columns, branch, parentfield, doctype):
	"""Child row dicts for the Branch, with sequential idx."""
	timestamp = now()
	return [
		{
			"doctype": doctype,
			"parenttype": "Branch",
			"parentfield": parentfield,
			"parent": branch,
			"idx": idx,
			"owner": "Administrator",
			"modified_by": "Administrator",
			"creation": timestamp,
			"modified": timestamp,
			**{col: row.get(col) for col in columns},
		}
		for idx, row in enumerate(source_rows, start=1)
	]


def _migrate_restaurant(restaurant):
	branch = restaurant.branch
	branch_values = frappe.db.get_value("Branch", branch, list(set(SCALAR_FIELD_MAP.values())), as_dict=True)
	updates = get_branch_updates(restaurant, branch_values)
	if updates:
		frappe.db.set_value("Branch", branch, updates, update_modified=False)

	for source_field, target_field, doctype, columns in CHILD_TABLES:
		_copy_child_rows(restaurant.name, branch, source_field, target_field, doctype, columns)

	_set_pos_profile_address(restaurant)


def _copy_child_rows(restaurant, branch, source_field, target_field, doctype, columns):
	if frappe.db.count(doctype, {"parent": branch, "parenttype": "Branch", "parentfield": target_field}):
		return
	source_rows = frappe.get_all(
		doctype,
		filters={"parent": restaurant, "parenttype": "URY Restaurant", "parentfield": source_field},
		fields=list(columns),
		order_by="idx asc",
	)
	for row in build_child_rows(source_rows, columns, branch, target_field, doctype):
		frappe.get_doc(row).db_insert()


def _set_pos_profile_address(restaurant):
	if not restaurant.address:
		return
	profiles = frappe.get_all(
		"POS Profile",
		or_filters={"branch": restaurant.branch, "restaurant": restaurant.name},
		fields=["name", "company", "company_address"],
	)
	for profile in profiles:
		if profile.company_address:
			continue
		if not _address_belongs_to_company(restaurant.address, profile.company):
			_log(
				f"POS Profile {profile.name}: address {restaurant.address} of restaurant {restaurant.name} "
				f"is not linked to company {profile.company}; company_address left empty"
			)
			continue
		frappe.db.set_value(
			"POS Profile", profile.name, "company_address", restaurant.address, update_modified=False
		)


def _address_belongs_to_company(address, company):
	# Same rule as AccountsController.validate_company_linked_addresses.
	return bool(
		company
		and frappe.db.exists(
			"Dynamic Link",
			{"parent": address, "parenttype": "Address", "link_doctype": "Company", "link_name": company},
		)
	)


def _log(message):
	print(f"{LOG_TITLE}: {message}")
	frappe.log_error(title=LOG_TITLE, message=message)


def _clear_caches():
	for doctype in CLEAR_CACHE_DOCTYPES:
		frappe.clear_cache(doctype=doctype)
