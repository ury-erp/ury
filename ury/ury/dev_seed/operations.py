"""Permanent, rerunnable demo-data seed for kitchen operations config on the
"My Restaurant" demo branch: production departments/units, item production
configurations for the full ``catalog.py`` menu, one ``URY Report Settings``
record, and a handful of aggregator (Zomato/Swiggy/Direct) settings on the
Branch.

Idempotent: every insert is guarded by ``frappe.db.exists`` so this is safe
to call repeatedly (e.g. after ``bench migrate`` wipes manually-entered test
data).

Usage (from a bench console / ``bench execute``)::

    bench execute ury.ury.dev_seed.operations.seed

Conventions here are copied from existing seed/setup code so the records
look like anything a real branch onboarding would create:

- ``URY Production Department`` / ``URY Item Production Configuration``
  shape and idempotency pattern: ``ury/ury/api/seed_v3_demo.py``.
- Default warehouse / cost center lookup pattern (``Finished Goods -
  <company abbr>``, ``company.cost_center`` fallback to first non-group Cost
  Center): ``ury/ury/api/minimal/business_setup.py`` (around its POS
  Profile & Warehouse step).
- Real item groups / item_codes seeded for this branch: ``catalog.py``
  (``ITEM_GROUPS`` / ``MENU_ITEMS`` in this same package).
- ``URY Report Settings`` fields (``branch``, ``extended_hours``, ``hours``,
  ``buying_price_list``, ``direct_fixed_expenses``/``indirect_fixed_expenses``/
  ``employee_costs``/``monthly_fixed_expenses`` as ``URY Fixed Expenses``
  rows, ``percentage_expenses`` as ``URY Variable Expenses`` rows,
  ``depreciation``, ``electricity_charges``, ``consumables`` as ``URY
  Materials`` rows): ``ury/ury/doctype/ury_report_settings/ury_report_settings.json``
  and its child tables (``ury_fixed_expenses.json``,
  ``ury_variable_expenses.json``, ``ury_materials.json``), cross-checked
  against ``frontend/src/pages/Dashboard/ReportSettingsPage.tsx`` which reads/
  writes exactly those fields via ``frappe.client.get``/``frappe.client.get_list``.
- Aggregators are NOT a standalone doctype: ``frontend/src/pages/Dashboard/
  AggregatorPage.tsx`` reads/writes a child table field ``custom_aggregator_settings``
  on ``Branch`` (a custom field, see ``ury/fixtures/custom_field.json``,
  ``dt=Branch fieldname=custom_aggregator_settings options="Aggregator
  Settings"``). The child doctype ``Aggregator Settings``
  (``ury/ury/doctype/aggregator_settings/aggregator_settings.json``) only has
  fields ``customer``, ``price_list``, ``mode_of_payments`` — there is no
  separate "aggregator name" field, so the aggregator's identity is carried
  by the linked Customer/Price List/Mode of Payment names (the frontend's
  create flow names all three identically, e.g. "Zomato" -> Customer
  "Zomato", Price List "Zomato", Mode of Payment "Zomato" — mirrored here).
"""

import frappe
from frappe.utils import add_days, getdate, today


# ---------------------------------------------------------------------------
# Production departments / units
# ---------------------------------------------------------------------------

# (department_name, production_unit_name, item_groups_from_catalog)
DEPARTMENTS = [
	{
		"department_name": "Indian Kitchen",
		"production_unit": "Indian Kitchen",
		"item_groups": ["Starters", "Main Course", "Biryani & Rice"],
	},
	{
		"department_name": "Chinese",
		"production_unit": "Chinese",
		"item_groups": ["Chinese"],
	},
	{
		"department_name": "Tandoor",
		"production_unit": "Tandoor",
		"item_groups": [],  # no catalog.py item_group maps 1:1; kept for menu growth
	},
	{
		"department_name": "Beverage Station",
		"production_unit": "Beverage Station",
		"item_groups": ["Beverages", "Desserts"],
	},
]

# item_group -> department_name, used to place every catalog.py item into a
# production department/unit and to pick a sensible production_policy.
ITEM_GROUP_TO_DEPARTMENT = {
	"Starters": "Indian Kitchen",
	"Main Course": "Indian Kitchen",
	"Biryani & Rice": "Indian Kitchen",
	"Chinese": "Chinese",
	"Beverages": "Beverage Station",
	"Desserts": "Beverage Station",
	# "Pizza" (and any other item_group not covered above) previously had no
	# entry here at all -- _ensure_item_production_configurations() treats a
	# missing key the same as a deliberate demo gap (department=None), which
	# is why every Pizza-group item (Margherita Pizza included) ended up
	# with no department/BOM on any branch this seed ever touched. Only the
	# two names in NEEDS_ATTENTION_DEMO_ITEMS are meant to be gapped.
	"Pizza": "Indian Kitchen",
}

# item_group -> production_policy. Beverages/Desserts are made on demand
# rather than batch pre-produced; everything else is PRE_PRODUCED to match
# seed_v3_demo.py's convention.
ITEM_GROUP_TO_POLICY = {
	"Starters": "PRE_PRODUCED",
	"Main Course": "PRE_PRODUCED",
	"Biryani & Rice": "PRE_PRODUCED",
	"Chinese": "PRE_PRODUCED",
	"Beverages": "MADE_TO_ORDER",
	"Desserts": "MADE_TO_ORDER",
}

# Aggregators to seed on the Branch's custom_aggregator_settings child table.
AGGREGATORS = ["Zomato", "Swiggy", "Direct"]

# Deliberately left WITHOUT a production unit so the Sales Plan page's
# "Needs Attention" list (frontend/src/pages/Dashboard/SalesPlanPage.tsx,
# `missingProductionUnit`) has a small, realistic number of gaps to
# demonstrate that UX -- not the whole 41-item catalog. Two low-volume,
# unrelated items are picked on purpose so this reads as an onboarding gap
# rather than a systemic one.
NEEDS_ATTENTION_DEMO_ITEMS = {"Kulfi", "Buttermilk (Chaas)"}

# Department to fall back to for a stray history item whose item_group isn't
# in ITEM_GROUP_TO_DEPARTMENT at all (see
# _ensure_item_production_configurations_for_stray_history_items).
FALLBACK_DEPARTMENT_FOR_UNMAPPED_ITEM_GROUP = "Indian Kitchen"
BEVERAGE_NAME_KEYWORDS = ("coffee", "tea", "juice", "soda", "shake", "lassi", "chai")


def _get_branch():
	branch_name = frappe.db.get_value("Branch", {}, "name")
	if not branch_name:
		frappe.throw("No Branch found on this site — cannot seed operations demo data.")
	return branch_name


def _get_company(branch_name=None):
	"""Resolve the company for seeding. Prefers the given branch's own
	`company` field -- picking an arbitrary Company row on the site (the
	previous behavior) silently mismatches multi-company sites and produces
	department/production-unit/config rows scoped to the wrong company,
	which then fail URYItemProductionConfiguration's company-ownership
	validation.
	"""
	if branch_name:
		branch_company = frappe.db.get_value("Branch", branch_name, "company")
		if branch_company:
			return branch_company
	company_name = frappe.db.get_value("Company", {}, "name")
	if not company_name:
		frappe.throw("No Company found on this site — cannot seed operations demo data.")
	return company_name


def _get_default_warehouse(company_name):
	"""Mirrors business_setup.py's ``Finished Goods - <abbr>`` convention,
	falling back to any non-group warehouse for the company if that specific
	one doesn't exist on this bench.
	"""
	abbr = frappe.db.get_value("Company", company_name, "abbr")
	preferred = f"Finished Goods - {abbr}" if abbr else None
	if preferred and frappe.db.exists("Warehouse", preferred):
		return preferred
	fallback = frappe.db.get_value(
		"Warehouse", {"company": company_name, "is_group": 0}, "name"
	)
	if not fallback:
		frappe.throw(
			f"No Warehouse found for company {company_name} — cannot seed production departments."
		)
	return fallback


def _get_default_cost_center(company_name):
	"""Mirrors business_setup.py: prefer the Company's own default cost
	center, fall back to the first non-group Cost Center for the company.
	"""
	company_cost_center = frappe.db.get_value("Company", company_name, "cost_center")
	if company_cost_center:
		return company_cost_center
	fallback = frappe.db.get_value(
		"Cost Center", {"company": company_name, "is_group": 0}, "name"
	)
	if not fallback:
		frappe.throw(
			f"No Cost Center found for company {company_name} — cannot seed production departments."
		)
	return fallback


def _ensure_departments(branch_name, company_name, warehouse, cost_center):
	dept_names = {}
	created = []
	for d in DEPARTMENTS:
		if frappe.db.exists("URY Production Department", d["department_name"]):
			dept_names[d["department_name"]] = d["department_name"]
			continue
		doc = frappe.get_doc(
			{
				"doctype": "URY Production Department",
				"department_name": d["department_name"],
				"enabled": 1,
				"company": company_name,
				"branch": branch_name,
				"department_warehouse": warehouse,
				"cost_center": cost_center,
			}
		)
		doc.insert(ignore_permissions=True)
		dept_names[d["department_name"]] = doc.name
		created.append(doc.name)
		print(f"Created URY Production Department: {doc.name}")
	return dept_names, created


def _ensure_production_units(dept_names, branch_name):
	"""URY Production Unit requires a ``department`` link (reqd field, see
	ury/ury/doctype/ury_production_unit/ury_production_unit.json). It does
	NOT require a pos_profile, so a bare unit can be created here for
	catalog/config purposes even without a POS Profile wired up yet.

	``branch`` must also be set: `URY Item Production Configuration`'s
	`validate_link_ownership()` (ury_item_production_configuration.py:39-43)
	fetches the Production Unit's `branch`/`company` and throws "Production
	Unit {0} is required" if `branch` comes back empty -- confirmed live on
	the bench (all 30 item configs failed with this exact message before
	`branch` was added here).
	"""
	created = []
	for d in DEPARTMENTS:
		unit_name = d["production_unit"]
		dept_name = dept_names.get(d["department_name"])
		if frappe.db.exists("URY Production Unit", unit_name):
			current_dept = frappe.db.get_value("URY Production Unit", unit_name, "department")
			current_branch = frappe.db.get_value("URY Production Unit", unit_name, "branch")
			if not current_dept and dept_name:
				frappe.db.set_value("URY Production Unit", unit_name, "department", dept_name)
				print(f"Linked existing Production Unit {unit_name} -> department {dept_name}")
			if not current_branch and branch_name:
				frappe.db.set_value("URY Production Unit", unit_name, "branch", branch_name)
				print(f"Linked existing Production Unit {unit_name} -> branch {branch_name}")
			continue
		doc = frappe.get_doc(
			{
				"doctype": "URY Production Unit",
				"production": unit_name,
				"enabled": 1,
				"department": dept_name,
				"branch": branch_name,
			}
		)
		doc.insert(ignore_permissions=True)
		created.append(doc.name)
		print(f"Created URY Production Unit: {doc.name}")
	return created


def _ensure_production_item_groups():
	"""Populate each Production Unit's ``URY Production Item Groups`` child
	table (fieldname ``item_groups``, child fieldname ``item_group``) so the
	*real* order-creation path (``ury_kot_generate.py::process_items_for_kot``)
	can actually route a POS order: it matches each ordered item's
	``item_group`` against this exact child table per Production Unit
	(scoped by ``POS Profile.branch`` -> ``URY Production Unit.branch``).

	``kot_seed.py`` seeds KOT tickets by setting ``URY KOT.production``
	directly and does not touch this table, so without this step a real POS
	order would find no routing match at all even though the KDS screens
	already show seeded data -- this is the gap this function closes.

	Uses ``DEPARTMENTS`` (the same production_unit -> item_groups mapping
	``kot_seed.py``'s comments describe as authoritative) so seeded and
	real-order routing agree. Every catalog.py item group
	(``ITEM_GROUP_TO_DEPARTMENT`` covers all six) ends up in exactly one
	unit's table; "Tandoor" intentionally gets none for now (no catalog.py
	item group maps 1:1 to it yet -- kept for menu growth, matching
	``DEPARTMENTS``' own comment) so it is not a silent gap, just an empty
	unit until a Tandoor item group exists.

	Idempotent: appends a child row only if that (parent, item_group) pair
	isn't already present, so a second run adds no duplicates.
	"""
	updated = []
	for d in DEPARTMENTS:
		unit_name = d["production_unit"]
		item_groups = d["item_groups"]
		if not item_groups:
			continue
		if not frappe.db.exists("URY Production Unit", unit_name):
			print(f"Skipped production item groups for {unit_name}: unit not found")
			continue

		existing = {
			row.item_group
			for row in frappe.get_all(
				"URY Production Item Groups",
				fields=["item_group"],
				filters={"parent": unit_name, "parenttype": "URY Production Unit"},
			)
		}
		missing = [ig for ig in item_groups if ig not in existing]
		if not missing:
			continue

		doc = frappe.get_doc("URY Production Unit", unit_name)
		for ig in missing:
			doc.append("item_groups", {"item_group": ig})
		doc.save(ignore_permissions=True)
		updated.append(unit_name)
		print(f"Added item groups {missing} to Production Unit {unit_name}")
	return updated


def _ensure_item_production_configurations(branch_name, dept_names):
	"""One row per real Item that catalog.py seeded (its MENU_ITEMS), mapped
	to a department/production_unit via ITEM_GROUP_TO_DEPARTMENT and a
	production_policy via ITEM_GROUP_TO_POLICY. Uses catalog.py's own
	MENU_ITEMS list rather than a generic Item filter, since catalog.py
	seeds items with is_stock_item=0 (they're menu/sales items, not stock
	items) — the ``is_stock_item=1`` filter seed_v3_demo.py uses would match
	none of them.

	Every item except ``NEEDS_ATTENTION_DEMO_ITEMS`` gets a real
	department/production_unit. Those two are backfilled to a *cleared*
	production_unit/department even if a config row already exists (e.g.
	from an older run of this seed, before this gap was made deliberate),
	so re-running this function always converges on "41 assigned, 2 not"
	rather than leaving stale full assignments in place.
	"""
	# Local import to avoid a hard import-time dependency cycle; catalog.py
	# has no side effects at import time.
	from ury.ury.dev_seed.catalog import MENU_ITEMS

	created = []
	updated = []
	skipped = []
	for item_name, item_group, _rate in MENU_ITEMS:
		if not frappe.db.exists("Item", item_name):
			skipped.append(item_name)
			continue

		dept_key = ITEM_GROUP_TO_DEPARTMENT.get(item_group)
		is_demo_gap = item_name in NEEDS_ATTENTION_DEMO_ITEMS
		department = dept_names.get(dept_key) if dept_key and not is_demo_gap else None
		# production_unit names mirror department names here.
		production_unit = dept_key if not is_demo_gap else None
		production_policy = ITEM_GROUP_TO_POLICY.get(item_group, "PRE_PRODUCED")

		existing_name = frappe.db.exists("URY Item Production Configuration", {"item": item_name})
		if existing_name:
			current = frappe.db.get_value(
				"URY Item Production Configuration",
				existing_name,
				["department", "production_unit"],
				as_dict=True,
			)
			if current.department != department or current.production_unit != production_unit:
				frappe.db.set_value(
					"URY Item Production Configuration",
					existing_name,
					{"department": department, "production_unit": production_unit},
				)
				updated.append(item_name)
				print(f"Updated Item Production Configuration for {item_name} -> production_unit={production_unit}")
			continue

		doc = frappe.get_doc(
			{
				"doctype": "URY Item Production Configuration",
				"item": item_name,
				"branch": branch_name,
				"department": department,
				"production_unit": production_unit,
				"production_policy": production_policy,
				"active": 1,
			}
		)
		try:
			doc.insert(ignore_permissions=True)
			created.append(doc.name)
			print(f"Created Item Production Configuration for {item_name}")
		except Exception as e:
			print(f"Skipped Item Production Configuration for {item_name}: {e}")

	if skipped:
		print(f"Skipped {len(skipped)} MENU_ITEMS not found as Items (run catalog.seed() first): {skipped}")
	if updated:
		print(f"Updated {len(updated)} existing Item Production Configurations: {updated}")
	return created


def _ensure_item_production_configurations_for_stray_history_items(branch_name, dept_names):
	"""Covers Items with real POS Invoice history on this branch that aren't
	part of catalog.py's MENU_ITEMS (e.g. legacy/manually created test items
	such as "Burger"/"Fries"/"Pizza"/"Wings"/"Coffee" seen on this bench).
	``get_comparable_weekday_history`` (ury/ury/api/ury_dashboard.py) surfaces
	items sold on the configured forecast-week dates (same weekday N weeks
	before the plan date, per URY Production Settings > Sales Forecast Weeks),
	not just catalog items, so without this such items show up on the Sales Plan page's
	"Needs Attention" list even though the only intended gap is
	``NEEDS_ATTENTION_DEMO_ITEMS``. Assigns each a sensible production unit
	via ITEM_GROUP_TO_DEPARTMENT, falling back to a beverage-keyword check
	and then FALLBACK_DEPARTMENT_FOR_UNMAPPED_ITEM_GROUP, so only the two
	intentional demo items remain unassigned.
	"""
	from ury.ury.dev_seed.catalog import MENU_ITEMS

	menu_item_names = {name for name, _group, _rate in MENU_ITEMS}

	item_codes = frappe.db.sql_list(
		"""
		SELECT DISTINCT pii.item_code
		FROM `tabPOS Invoice Item` pii
		INNER JOIN `tabPOS Invoice` pi ON pi.name = pii.parent
		WHERE pi.branch = %(branch)s AND pi.docstatus = 1
		""",
		{"branch": branch_name},
	)

	created = []
	for item_code in item_codes:
		if item_code in menu_item_names or item_code in NEEDS_ATTENTION_DEMO_ITEMS:
			continue
		if frappe.db.exists("URY Item Production Configuration", {"item": item_code}):
			continue

		item_group = frappe.db.get_value("Item", item_code, "item_group")
		dept_key = ITEM_GROUP_TO_DEPARTMENT.get(item_group)
		if not dept_key and any(k in item_code.lower() for k in BEVERAGE_NAME_KEYWORDS):
			dept_key = "Beverage Station"
		if not dept_key:
			dept_key = FALLBACK_DEPARTMENT_FOR_UNMAPPED_ITEM_GROUP
		department = dept_names.get(dept_key)
		production_policy = "MADE_TO_ORDER" if dept_key == "Beverage Station" else "PRE_PRODUCED"

		doc = frappe.get_doc(
			{
				"doctype": "URY Item Production Configuration",
				"item": item_code,
				"branch": branch_name,
				"department": department,
				"production_unit": dept_key,
				"production_policy": production_policy,
				"active": 1,
			}
		)
		try:
			doc.insert(ignore_permissions=True)
			created.append(doc.name)
			print(f"Created Item Production Configuration for stray history item {item_code} -> {dept_key}")
		except Exception as e:
			print(f"Skipped stray history item {item_code}: {e}")
	return created


# ---------------------------------------------------------------------------
# URY Report Settings
# ---------------------------------------------------------------------------


def _ensure_report_settings(branch_name):
	if frappe.db.exists("URY Report Settings", {"branch": branch_name}):
		print(f"URY Report Settings already exists for branch {branch_name}")
		return None

	price_list = frappe.db.get_value("Price List", {"selling": 1}, "name") or "Standard Selling"

	doc = frappe.get_doc(
		{
			"doctype": "URY Report Settings",
			"branch": branch_name,
			"extended_hours": 1,
			"hours": 4,
			"buying_price_list": price_list,
			"depreciation": 5.0,
			"electricity_charges": 1200.0,
			"direct_fixed_expenses": [
				{"expense": "Rent", "amount": 45000},
				{"expense": "Gas", "amount": 8000},
			],
			"indirect_fixed_expenses": [
				{"expense": "Staff Food Charges", "amount": 6000},
			],
			"percentage_expenses": [
				{"expense": "Marketing", "percentage_type": "Gross Sales", "percent": 3},
				{"expense": "Aggregator Commission", "percentage_type": "Gross Sales", "percent": 18},
			],
			"employee_costs": [
				{"expense": "Kitchen Staff Salaries", "amount": 120000},
				{"expense": "Service Staff Salaries", "amount": 90000},
			],
			"monthly_fixed_expenses": [
				{"expense": "Internet & POS Software", "amount": 3500},
				{"expense": "Pest Control", "amount": 1500},
			],
			"consumables": [
				{"material": "Packaging Boxes", "cost_per_unit": 5},
				{"material": "Napkins", "cost_per_unit": 1},
			],
		}
	)
	doc.insert(ignore_permissions=True)
	print(f"Created URY Report Settings: {doc.name}")
	return doc.name


# ---------------------------------------------------------------------------
# Aggregators (Branch.custom_aggregator_settings, per AggregatorPage.tsx)
# ---------------------------------------------------------------------------


def _ensure_aggregators(branch_name):
	"""Create Customer / Price List / Mode of Payment for each aggregator
	name (mirroring AggregatorPage.tsx's create flow, which names all three
	identically to the aggregator) and append a row to
	Branch.custom_aggregator_settings if one for that Customer isn't already
	there.
	"""
	customer_group = (
		frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "All Customer Groups"
	)
	territory = frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories"

	branch_doc = frappe.get_doc("Branch", branch_name)
	if not hasattr(branch_doc, "custom_aggregator_settings"):
		print(
			"Branch has no custom_aggregator_settings field on this site "
			"(custom field not installed) — skipping aggregator seed."
		)
		return []

	existing_customers = {row.customer for row in branch_doc.custom_aggregator_settings}

	created = []
	for name in AGGREGATORS:
		if not frappe.db.exists("Customer", name):
			frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": name,
					"customer_type": "Company",
					"customer_group": customer_group,
					"territory": territory,
				}
			).insert(ignore_permissions=True)
			print(f"Created Customer: {name}")

		if not frappe.db.exists("Price List", name):
			frappe.get_doc(
				{"doctype": "Price List", "price_list_name": name, "selling": 1, "currency": "INR"}
			).insert(ignore_permissions=True)
			print(f"Created Price List: {name}")

		if not frappe.db.exists("Mode of Payment", name):
			frappe.get_doc(
				{"doctype": "Mode of Payment", "mode_of_payment": name, "type": "Bank"}
			).insert(ignore_permissions=True)
			print(f"Created Mode of Payment: {name}")

		if name in existing_customers:
			continue

		branch_doc.append(
			"custom_aggregator_settings",
			{
				"customer": name,
				"price_list": name,
				"mode_of_payments": name,
			},
		)
		created.append(name)

	if created:
		branch_doc.save(ignore_permissions=True)
		print(f"Added aggregator settings to Branch {branch_name}: {created}")

	return created


#: Barfi (MADE_TO_ORDER) and Margherita Pizza (PRE_PRODUCED) both slipped
#: through catalog.py with no BOM ever seeded -- in fact no MADE_TO_ORDER
#: item in the whole catalog has one, and "Pizza" was entirely missing from
#: ITEM_GROUP_TO_DEPARTMENT above (fixed there, but that only helps a FUTURE
#: seed run -- an already-provisioned branch's config row needs backfilling
#: directly, which is what _ensure_item_bom_and_department() below does).
#: This is exactly what let real Sales Plan approvals hit
#: "Department/BOM is required for manufactured Item X" on rows that had
#: nothing else to do with the item's own data. Raw materials reused from
#: BLCS's own BOM (BOM-BLCS-003) -- these are already generic pantry items
#: (Garlic/Salt/Oil/Seasoning) reused across unrelated dishes in this demo
#: data, not literally item-specific ingredients; accuracy of the recipe
#: itself is not the point of this seed.
ITEMS_NEEDING_BOM_BACKFILL = {
	"Barfi": {"department": "Beverage Station", "production_unit": "Beverage Station", "raw_materials": ["SLTPDR", "SFOIL"]},
	"Margherita Pizza": {"department": "Indian Kitchen", "production_unit": "Indian Kitchen", "raw_materials": ["SLTPDR", "SFOIL", "GAR"]},
}


def _ensure_item_bom_and_department(item_code, department, production_unit, raw_materials, company_name):
	"""Idempotently create+submit a minimal BOM for `item_code`, and backfill
	it plus `department`/`production_unit` onto every URY Item Production
	Configuration row for that item that's still missing them (e.g. a live
	environment seeded/branch-configured before this function existed)."""
	existing = frappe.db.get_value("BOM", {"item": item_code, "docstatus": 1, "is_default": 1}, "name")
	if not existing:
		missing = [i for i in raw_materials if not frappe.db.exists("Item", i)]
		if missing or not frappe.db.exists("Item", item_code):
			print(f"operations.seed: expected Items not found ({[item_code] + missing}) — skipping {item_code} BOM.")
			return None
		try:
			doc = frappe.get_doc(
				{
					"doctype": "BOM",
					"item": item_code,
					"company": company_name,
					"quantity": 1,
					"is_active": 1,
					"is_default": 1,
					"items": [{"item_code": raw_item, "qty": 1} for raw_item in raw_materials],
				}
			)
			doc.insert(ignore_permissions=True)
			doc.submit()
			existing = doc.name
			print(f"Created BOM: {existing}")
		except Exception as e:
			print(f"  ! Failed to create BOM for {item_code}: {e}")
			frappe.db.rollback()
			return None

	for config_name in frappe.db.get_all("URY Item Production Configuration", {"item": item_code}, pluck="name"):
		updates = {}
		current = frappe.db.get_value(
			"URY Item Production Configuration", config_name, ["bom", "department", "production_unit"], as_dict=True
		)
		if not current.bom:
			updates["bom"] = existing
		if not current.department:
			updates["department"] = department
		if not current.production_unit:
			updates["production_unit"] = production_unit
		if updates:
			frappe.db.set_value("URY Item Production Configuration", config_name, updates)
			print(f"Backfilled {updates} onto Item Production Configuration {config_name}")

	return existing


def _ensure_bom_backfills(company_name):
	for item_code, spec in ITEMS_NEEDING_BOM_BACKFILL.items():
		_ensure_item_bom_and_department(
			item_code, spec["department"], spec["production_unit"], spec["raw_materials"], company_name
		)


# ---------------------------------------------------------------------------
# URY Branch Operating Exception / URY Sales Event samples
# ---------------------------------------------------------------------------


def _ensure_sales_calendar_samples(branch_name):
	"""Sample closure, short-hours day, and sales events for the Sales Plan
	history badges. Dates are relative to the seed date (``today()``) so the
	demo always lines up with "plan for today".

	Idempotent: an exception is skipped if one already exists for
	(branch, exception_date); an event is skipped if one already exists with
	the same branch, event_type and from_date.
	"""
	base = getdate(today())
	exceptions = [
		{
			"exception_date": add_days(base, -7),
			"is_closed": 1,
			"reason_category": "Public Holiday",
			"reason": "Seed: public holiday (closed)",
		},
		{
			"exception_date": add_days(base, -21),
			"is_closed": 0,
			"open_time": "12:00:00",
			"close_time": "16:00:00",
			"reason_category": "Maintenance",
			"reason": "Seed: short hours",
		},
	]
	events = [
		{
			"event_type": "Unplanned Promotion",
			"from_date": add_days(base, -14),
			"history_treatment": "Exclude from normal-day history",
			"notes": "Seed: flash discount",
		},
		{
			"event_type": "Expected Low Sales (Dip)",
			"from_date": add_days(base, 7),
			"forecast_adjustment_percent": -25,
			"notes": "Seed: low sales day",
		},
	]

	created = []
	for e in exceptions:
		if frappe.db.exists(
			"URY Branch Operating Exception",
			{"branch": branch_name, "exception_date": e["exception_date"]},
		):
			continue
		doc = frappe.get_doc(
			{"doctype": "URY Branch Operating Exception", "branch": branch_name, **e}
		)
		doc.insert(ignore_permissions=True)
		created.append(doc.name)
		print(f"Created URY Branch Operating Exception: {doc.name}")

	for ev in events:
		if frappe.db.exists(
			"URY Sales Event",
			{"branch": branch_name, "event_type": ev["event_type"], "from_date": ev["from_date"]},
		):
			continue
		doc = frappe.get_doc(
			{
				"doctype": "URY Sales Event",
				"branch": branch_name,
				"to_date": ev["from_date"],
				**ev,
			}
		)
		doc.insert(ignore_permissions=True)
		created.append(doc.name)
		print(f"Created URY Sales Event: {doc.name}")

	return created


def seed():
	"""Idempotent entrypoint — safe to call repeatedly, e.g. via
	``bench execute ury.ury.dev_seed.operations.seed``.
	"""
	branch_name = _get_branch()
	company_name = _get_company(branch_name)
	warehouse = _get_default_warehouse(company_name)
	cost_center = _get_default_cost_center(company_name)

	dept_names, departments_created = _ensure_departments(
		branch_name, company_name, warehouse, cost_center
	)
	production_units_created = _ensure_production_units(dept_names, branch_name)
	production_item_groups_updated = _ensure_production_item_groups()
	item_configs_created = _ensure_item_production_configurations(branch_name, dept_names)
	item_configs_created += _ensure_item_production_configurations_for_stray_history_items(
		branch_name, dept_names
	)
	_ensure_bom_backfills(company_name)
	report_settings = _ensure_report_settings(branch_name)
	aggregators_created = _ensure_aggregators(branch_name)
	sales_calendar_samples_created = _ensure_sales_calendar_samples(branch_name)

	frappe.db.commit()

	summary = {
		"branch": branch_name,
		"company": company_name,
		"departments_created": len(departments_created),
		"production_units_created": len(production_units_created),
		"production_item_groups_updated": production_item_groups_updated,
		"item_configs_created": len(item_configs_created),
		"bom_backfills": list(ITEMS_NEEDING_BOM_BACKFILL.keys()),
		"report_settings_created": report_settings,
		"aggregators_created": aggregators_created,
		"sales_calendar_samples_created": sales_calendar_samples_created,
	}
	print(f"Operations seed complete: {summary}")
	return summary


# Backwards-compatible alias matching the ``run()`` convention used by
# ury/ury/api/seed_v3_demo.py.
run = seed
