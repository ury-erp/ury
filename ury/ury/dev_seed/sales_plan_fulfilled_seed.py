"""Demo data: one Sales Plan for a past day, built from what was actually sold that day.

For showing the "plan fulfilled" reports (Production planning, Department production, Owner overview)
with a plan that was mostly met. For a branch and a date it reads the submitted, non-return POS orders,
and writes ONE submitted plan (Locked for Production) with a line per dish sold:

* Planned qty is the sold qty for most dishes, one more than sold for about a quarter of them (made but
  not all sold), and one dish is under-planned (sold more than planned), so the report shows
  full, partial and over-plan lines and lands at about 95%.
* ``fulfilled_qty`` is the qty sold; ``committed_qty`` is 0 (nothing left reserved on a past day).
* Production unit comes from the dish's item group (bar / breads / kitchen); policy from the same.
  There is no URY Item Production Configuration on this restored site, so nothing is read from it.
* The plan is written straight to the submitted state with its approval snapshot, the way
  ``purchasing_seed`` backfills plans, because the approval path needs production configuration
  and BOMs that this demo site does not carry.

``mixed=True`` gives a rougher day (about 70%) so two days can be compared.

Rerunnable: a branch that already has a live plan for that date is left alone.

    bench --site urytest2 execute ury.ury.dev_seed.sales_plan_fulfilled_seed.seed --kwargs "{'plan_date': '2026-11-24'}"
"""

import hashlib
import json
from collections import OrderedDict

import frappe
from frappe.utils import add_days, nowdate

SERVICE_PERIOD = "Full day"
BAR_GROUPS = {"Soft Drinks", "Juice and Icecream", "Juices&Mocktails", "Smoothies", "Beverages", "Cool Drinks"}
BREAD_GROUPS = {"BREADS"}
PRE_PRODUCED_GROUPS = {"BREADS", "SOUP", "SALADS"}


def _unit_for(group, units):
	if group in BAR_GROUPS:
		return units.get("bar")
	if group in BREAD_GROUPS:
		return units.get("bread") or units.get("kitchen")
	return units.get("kitchen")


def _policy_for(group):
	if group in BAR_GROUPS:
		return "DIRECT_RETAIL"
	if group in PRE_PRODUCED_GROUPS:
		return "PRE_PRODUCED"
	return "MADE_TO_ORDER"


def _production_units(branch):
	out = {}
	for name in frappe.get_all("URY Production Unit", filters={"branch": branch}, pluck="name"):
		low = name.lower()
		if "bar" in low:
			out.setdefault("bar", name)
		elif "bread" in low:
			out.setdefault("bread", name)
		else:
			out.setdefault("kitchen", name)
	return out


def _sold(branch, plan_date):
	rows = frappe.db.sql(
		"""
		SELECT pii.item_code, i.item_group, i.stock_uom, SUM(pii.qty) AS qty
		FROM `tabPOS Invoice Item` pii
		JOIN `tabPOS Invoice` pi ON pi.name = pii.parent
		JOIN `tabItem` i ON i.name = pii.item_code
		WHERE pi.docstatus = 1 AND pi.is_return = 0 AND pi.branch = %s AND pi.posting_date = %s
		GROUP BY pii.item_code, i.item_group, i.stock_uom
		ORDER BY SUM(pii.qty) DESC, pii.item_code
		""",
		(branch, plan_date),
		as_dict=True,
	)
	return rows


def seed(plan_date=None, branch=None, mixed=False):
	frappe.set_user("Administrator")
	plan_date = str(plan_date or add_days(nowdate(), -1))
	branches = [branch] if branch else frappe.get_all("URY Restaurant", pluck="branch", distinct=True)
	out = {}
	for br in branches:
		if frappe.db.exists("URY Sales Plan", {"branch": br, "plan_date": plan_date, "docstatus": 1}):
			out[br] = "skipped: already has a plan for that date"
			continue
		sold = _sold(br, plan_date)
		if not sold:
			out[br] = "skipped: no submitted orders that day"
			continue
		company = frappe.db.get_value("Branch", br, "company")
		units = _production_units(br)

		lines = OrderedDict()
		for n, row in enumerate(sold):
			qty = float(row.qty)
			if mixed:
				# a rougher day: about half the dishes made well beyond what sold, a few under-planned
				if n % 3 == 0:
					planned = max(qty + 1, round(qty * 2.0))
				elif n % 5 == 2:
					planned = max(qty + 1, round(qty * 1.4))
				elif n % 7 == 1 and qty >= 2:
					planned = round(qty * 0.8)
				else:
					planned = qty
			elif n == 0 and qty >= 2:
				planned = qty - 1  # under-planned: sold more than planned
			elif n % 4 == 3:
				planned = qty + 1  # made a bit more than sold
			else:
				planned = qty  # fully met
			lines[row.item_code] = {
				"item_code": row.item_code,
				"qty": planned,
				"fulfilled": qty,
				"stock_uom": row.stock_uom,
				"production_unit": _unit_for(row.item_group, units),
				"production_policy": _policy_for(row.item_group),
			}

		doc = frappe.get_doc(
			{
				"doctype": "URY Sales Plan",
				"status": "Draft",
				"branch": br,
				"company": company,
				"plan_date": plan_date,
				"service_period": SERVICE_PERIOD,
				"enforcement_mode": "Soft",
			}
		)
		for line in lines.values():
			doc.append(
				"items",
				{
					"item_code": line["item_code"],
					"qty": line["qty"],
					"stock_uom": line["stock_uom"],
					"production_unit": line["production_unit"],
					"production_policy": line["production_policy"],
				},
			)
		snapshot = {
			"branch": br,
			"company": company,
			"plan_date": plan_date,
			"service_period": SERVICE_PERIOD,
			"items": [
				{
					"item_code": l["item_code"],
					"qty": l["qty"],
					"stock_uom": l["stock_uom"],
					"department": None,
					"production_unit": l["production_unit"],
					"production_policy": l["production_policy"],
					"bom": None,
					"bom_revision": None,
				}
				for l in lines.values()
			],
			"insight_snapshot": {},
		}
		encoded = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), default=str)
		doc.approval_snapshot = encoded
		doc.approval_snapshot_hash = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
		doc.insert(ignore_permissions=True)

		# Straight to the submitted state; see the module docstring.
		frappe.db.set_value(
			"URY Sales Plan", doc.name, {"docstatus": 1, "status": "Locked for Production"}, update_modified=False
		)
		for row in doc.items:
			frappe.db.set_value(
				"URY Sales Plan Item",
				row.name,
				{"docstatus": 1, "committed_qty": 0, "fulfilled_qty": lines[row.item_code]["fulfilled"]},
				update_modified=False,
			)
		frappe.db.commit()

		planned = sum(l["qty"] for l in lines.values())
		fulfilled = sum(l["fulfilled"] for l in lines.values())
		out[br] = {
			"plan": doc.name,
			"date": plan_date,
			"lines": len(lines),
			"planned": planned,
			"fulfilled": fulfilled,
			"fulfilled_percent": round(100 * fulfilled / planned, 1) if planned else None,
		}
	print(out)
	return out
