"""Real-record fixtures for batch production tests (track sa-batch-production-release-1).

Tests using these helpers are `unittest.TestCase` classes that roll back in
`tearDown`; nothing is committed. They use the site's first company and its
standard warehouses, and create their own items, BOMs and stock.
"""

import frappe
from frappe.utils import add_days, flt, today

PREFIX = "ZZ-BATCH-TEST"


def company():
	"""The test branch's company, so departments and units always match it.

	The global default company can point at a company that owns no branch
	(other test suites change it), so it is only the fallback.
	"""
	branch_company = frappe.db.get_value("Branch", BRANCH, "company") if BRANCH else None
	return (
		branch_company
		or frappe.defaults.get_global_default("company")
		or frappe.get_all("Company", pluck="name", limit=1)[0]
	)


def warehouse(label):
	"""Return '<label> - <abbr>' for the test company, creating it if missing."""
	abbr = frappe.get_cached_value("Company", company(), "abbr")
	name = f"{label} - {abbr}"
	if not frappe.db.exists("Warehouse", name):
		frappe.get_doc(
			{"doctype": "Warehouse", "warehouse_name": label, "company": company(), "is_group": 0}
		).insert(ignore_permissions=True)
	return name


def make_item(code, batch=False, expiry=False, shelf_life=0, create_new_batch=None, rate=10):
	code = f"{PREFIX}-{code}"
	if frappe.db.exists("Item", code):
		frappe.delete_doc("Item", code, force=1, ignore_permissions=True)
	return frappe.get_doc(
		{
			"doctype": "Item",
			"item_code": code,
			"item_name": code,
			"item_group": "All Item Groups",
			"stock_uom": "Nos",
			"is_stock_item": 1,
			"has_batch_no": int(batch),
			"create_new_batch": int(batch if create_new_batch is None else create_new_batch),
			"has_expiry_date": int(expiry),
			"shelf_life_in_days": shelf_life,
			"valuation_rate": rate,
		}
	).insert(ignore_permissions=True)


def make_bom(item, components, qty=1):
	bom = frappe.get_doc(
		{
			"doctype": "BOM",
			"item": item,
			"company": company(),
			"quantity": qty,
			"is_active": 1,
			"is_default": 1,
			"rm_cost_as_per": "Valuation Rate",
			"items": [{"item_code": code, "qty": q, "rate": 5} for code, q in components],
		}
	)
	bom.insert(ignore_permissions=True)
	bom.submit()
	return bom


def stock_entry(purpose, rows, posting_date=None, **kwargs):
	doc = frappe.get_doc(
		{"doctype": "Stock Entry", "company": company(), "stock_entry_type": purpose, "purpose": purpose, **kwargs}
	)
	if posting_date:
		doc.set_posting_time = 1
		doc.posting_date = posting_date
	for row in rows:
		doc.append("items", row)
	doc.insert(ignore_permissions=True)
	doc.submit()
	return doc


def receive(item_code, qty, wh, rate=5, batch_no=None, posting_date=None):
	row = {"item_code": item_code, "qty": qty, "t_warehouse": wh, "basic_rate": rate}
	if batch_no:
		row.update({"batch_no": batch_no, "use_serial_batch_fields": 1})
	return stock_entry("Material Receipt", [row], posting_date=posting_date)


def manufacture(fg_item, fg_qty, fg_wh, components, src_wh, posting_date=None):
	rows = [{"item_code": code, "qty": q, "s_warehouse": src_wh} for code, q in components]
	rows.append({"item_code": fg_item, "qty": fg_qty, "t_warehouse": fg_wh, "is_finished_item": 1, "basic_rate": 20})
	return stock_entry("Manufacture", rows, posting_date=posting_date)


def _first_branch():
	try:
		return frappe.get_all("Branch", pluck="name", order_by="creation", limit=1)[0]
	except Exception:
		return "URY"


# The site's own branch, so tests run on any site (ury.local now uses "Half and Honey").
BRANCH = _first_branch()


def cost_center():
	return frappe.get_cached_value("Company", company(), "cost_center") or frappe.get_all(
		"Cost Center", filters={"company": company(), "is_group": 0}, pluck="name", limit=1
	)[0]


def make_department(label, wh):
	name = f"{PREFIX}-DEPT-{label}"
	if not frappe.db.exists("URY Production Department", name):
		frappe.get_doc(
			{
				"doctype": "URY Production Department",
				"department_name": name,
				"company": company(),
				"branch": BRANCH,
				"department_warehouse": wh,
				"cost_center": cost_center(),
				"enabled": 1,
			}
		).insert(ignore_permissions=True)
	return name


def make_unit(label, department, wh):
	name = f"{PREFIX}-UNIT-{label}"
	if not frappe.db.exists("URY Production Unit", name):
		frappe.get_doc(
			{
				"doctype": "URY Production Unit",
				"production": name,
				"department": department,
				"branch": BRANCH,
				"warehouse": wh,
				"enabled": 1,
			}
		).insert(ignore_permissions=True)
	return name


def make_config(item, policy, bom=None, department=None, unit=None, sourcing_mode="IN_HOUSE", minimum=0, **extra):
	doc = frappe.get_doc(
		{
			"doctype": "URY Item Production Configuration",
			"item": item,
			"branch": BRANCH,
			"department": department,
			"production_unit": unit,
			"production_policy": policy,
			"sourcing_mode": sourcing_mode if policy == "PRE_PRODUCED" else None,
			"bom": bom,
			"active": 1,
			"controlled_by_sales_plan": 0,
			"availability_mode": "Stock Available",
			"minimum_production_qty": minimum,
			**extra,
		}
	)
	doc.insert(ignore_permissions=True)
	return doc


def batches_of(item_code):
	return frappe.get_all("Batch", filters={"item": item_code}, pluck="name", order_by="creation")


def expire_batch(batch_no, days_ago=1):
	"""Move a batch's expiry into the past (test-only shortcut)."""
	frappe.db.set_value(
		"Batch",
		batch_no,
		{"manufacturing_date": add_days(today(), -(days_ago + 5)), "expiry_date": add_days(today(), -days_ago)},
		update_modified=False,
	)


def batch_qty(batch_no, wh):
	from ury.ury.api.ury_batch_service import get_batch_balances

	batch = frappe.db.get_value("Batch", batch_no, "item")
	for row in get_batch_balances(batch, wh, include_expired=True):
		if row.batch_no == batch_no:
			return flt(row.qty)
	return 0.0
