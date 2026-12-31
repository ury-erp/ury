"""Demo data: submitted stock counts (Stock Corrections) with shortages and a few overages, for recent days.

For the "Stock shortage" card (Owner overview) and the stock count reports (Stock count and wastage).
The restored site has Stock Correction headers but no item lines, so those reports are empty.

Each correction counts a few stock items in one warehouse. The counted qty is set a little below
(shortage) or above (overage) the system balance at that date and time; the system fills in the balance,
rate and amounts exactly as it does for a real count (``before_save``). The document is then marked
submitted directly, like ``sales_plan_fulfilled_seed``: a real submit would post a Stock Entry and
accounting rows that this demo does not need, and the stock balance stays as it is.

Rerunnable: a day that already has a seeded correction (remarks start with the marker) is skipped.

    bench --site urytest2 execute ury.ury.dev_seed.stock_correction_seed.seed --kwargs "{'days': 8}"
"""

import random

import frappe
from frappe.utils import add_days, flt, getdate

MARKER = "[stock-count-demo]"
SEED = 20261126


def _latest_day():
	return str(frappe.db.sql("select max(posting_date) from `tabPOS Invoice` where docstatus = 1")[0][0])


def _candidates(warehouse, day):
	"""Stock items in the warehouse with a positive balance and a rate."""
	from erpnext.stock.utils import get_stock_balance

	out = []
	for item, rate in frappe.db.sql(
		"select item_code, valuation_rate from `tabBin` where warehouse = %s and actual_qty > 2 and valuation_rate > 0 "
		"order by item_code limit 400",
		(warehouse,),
	):
		bal = flt(get_stock_balance(item, warehouse, day, "23:00:00"))
		if bal > 2:
			out.append((item, bal))
	return out


def _recompute(name):
	"""Amounts of a count, worked out from the balance and rate the system filled in.

	On a first save the system computes the book amount before it knows the balance, so the amounts are
	redone here: difference = (counted - balance) x rate; a negative value is a shortage."""
	total = 0.0
	for r in frappe.db.sql(
		"select name, qty, current_qty, valuation_rate from `tabStock Correction Item` where parent = %s", (name,), as_dict=True
	):
		rate, cur, qty = flt(r.valuation_rate), flt(r.current_qty), flt(r.qty)
		diff = (qty - cur) * rate
		frappe.db.set_value(
			"Stock Correction Item",
			r.name,
			{
				"current_valuation_rate": rate,
				"current_amount": cur * rate,
				"amount": qty * rate,
				"quantity_difference": qty - cur,
				"amount_difference": diff,
			},
			update_modified=False,
		)
		total += diff
	return total


def _make(branch, company, warehouse, day, time, items, rng, reason):
	rows = []
	for item, bal in items:
		roll = rng.random()
		if roll < 0.72:  # shortage: 3% to 22% of the balance
			qty = round(bal * (1 - rng.uniform(0.03, 0.22)), 3)
		elif roll < 0.9:  # overage: 2% to 8%
			qty = round(bal * (1 + rng.uniform(0.02, 0.08)), 3)
		else:  # counted exactly
			qty = round(bal, 3)
		rows.append({"item_code": item, "warehouse": warehouse, "qty": qty})
	doc = frappe.get_doc(
		{
			"doctype": "Stock Correction",
			"company": company,
			"branch": branch,
			"posting_date": day,
			"posting_time": time,
			"edit_posting_date": 1,
			"set_warehouse": warehouse,
			"reason": reason,
			"remarks": f"{MARKER} {day} {warehouse}",
			"expense_account": frappe.db.get_value("Company", company, "stock_adjustment_account"),
			"cost_center": frappe.db.get_value("Company", company, "cost_center"),
			"items": rows,
		}
	)
	doc.insert(ignore_permissions=True)
	total = _recompute(doc.name)
	frappe.db.set_value(
		"Stock Correction", doc.name, {"docstatus": 1, "status": "Submitted", "difference_amount": total}, update_modified=False
	)
	frappe.db.sql("update `tabStock Correction Item` set docstatus = 1 where parent = %s", (doc.name,))
	return doc.name, total


def seed(days=8, end_day=None):
	frappe.set_user("Administrator")
	rng = random.Random(SEED)
	end = getdate(end_day or _latest_day())
	branch = frappe.db.get_value("URY Restaurant", {}, "branch")
	company = frappe.db.get_value("Branch", branch, "company")
	warehouses = [w for w in ("Grillax Lulu - TGL", "Store Lulu - TGL", "Bar Lulu - TGL") if frappe.db.exists("Warehouse", w)]
	pools = {}
	made = []
	for back in range(days):
		day = str(add_days(end, -back))
		if frappe.db.exists("Stock Correction", {"remarks": ["like", f"{MARKER} {day}%"], "docstatus": 1}):
			continue
		# one count in the kitchen store most days, a second in the main store or bar on some days
		picks = [warehouses[0]] + ([rng.choice(warehouses[1:])] if back % 2 == 0 and len(warehouses) > 1 else [])
		for n, wh in enumerate(picks):
			pools.setdefault((wh, day), _candidates(wh, day))
			pool = pools[(wh, day)]
			if len(pool) < 3:
				continue
			chosen = rng.sample(pool, k=min(len(pool), rng.randint(3, 6)))
			name, total = _make(branch, company, wh, day, f"23:{40 + n * 5:02d}:00", chosen, rng, "Counting Mistake" if n == 0 else "Others")
			made.append((day, wh, name, round(total)))
		frappe.db.commit()
	print({"created": len(made), "corrections": made})
	return made
