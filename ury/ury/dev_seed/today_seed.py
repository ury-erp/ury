"""Demo data: a handful of POS orders for TODAY, in every branch, and their KOTs.

For when the dashboards open on "the latest day with sales" and today has nothing yet.
Small on purpose (default 2 orders per branch, about a dozen in all):

* Orders are built with the same invoice builder as ``historical_sales`` / ``day_seed``
  (items, taxes, payment, table, waiter, cashier), submitted, and dated today.
* Posting times are in the past: between ``START_HOUR`` and a few minutes ago, so nothing is
  future-dated and the hourly charts do not show orders that have not happened.
* No daily P&L or attendance row is written (``day_seed.seed_day`` writes those).
* KOTs come from ``order_kot_seed.seed``, which gives every order that has none its tickets
  (one per station, stamped queue / prep / served, a few modified or cancelled).

Rerunnable: a branch that already has a submitted order today is skipped.

    bench --site urytest2 execute ury.ury.dev_seed.today_seed.seed
    bench --site urytest2 execute ury.ury.dev_seed.today_seed.seed --kwargs "{'per_branch': 3}"
"""

import random
from contextlib import contextmanager

import frappe
from frappe.utils import getdate, now_datetime, today

from ury.ury.dev_seed import historical_sales as hs
from ury.ury.dev_seed import order_kot_seed

SEED = 20261125
START_HOUR = 6  # earliest posting hour
LATEST_AGO_MIN = 5  # latest posting time: this many minutes before now


@contextmanager
def _negative_stock_allowed():
	"""URY's POS Invoice check is skipped while Stock Settings allows negative stock. The invoice builder
	sets update_stock = 0, so no stock moves; the setting is put back as it was, even on an error."""
	before = frappe.db.get_single_value("Stock Settings", "allow_negative_stock")
	frappe.db.set_single_value("Stock Settings", "allow_negative_stock", 1)
	frappe.clear_cache(doctype="Stock Settings")
	frappe.db.commit()
	try:
		yield
	finally:
		frappe.db.set_single_value("Stock Settings", "allow_negative_stock", before or 0)
		frappe.clear_cache(doctype="Stock Settings")
		frappe.db.commit()


def _posting_times(count, rng):
	"""``count`` sorted HH:MM:SS between START_HOUR and a few minutes ago."""
	now = now_datetime()
	end = max(now.hour * 60 + now.minute - LATEST_AGO_MIN, START_HOUR * 60 + 1)
	minutes = sorted(rng.randint(START_HOUR * 60, end) for _ in range(count))
	return [f"{m // 60:02d}:{m % 60:02d}:00" for m in minutes]


def _roll_opening_forward(profile):
	"""ERPNext only takes POS invoices while the profile's open POS Opening Entry started today."""
	opening = frappe.db.get_value(
		"POS Opening Entry",
		{"pos_profile": profile, "status": "Open", "docstatus": 1},
		["name", "period_start_date"],
		as_dict=True,
	)
	if opening and str(getdate(opening.period_start_date)) != today():
		frappe.db.set_value("POS Opening Entry", opening.name, "period_start_date", f"{today()} 00:00:00")


def seed(per_branch=2, with_kots=True):
	with _negative_stock_allowed():
		return _seed(per_branch, with_kots)


def _seed(per_branch, with_kots):
	frappe.set_user("Administrator")
	rng = random.Random(SEED)
	random.seed(SEED)  # the historical_sales builders draw from the global generator
	date = str(getdate(today()))
	out = {}
	for branch in frappe.get_all("URY Restaurant", pluck="branch", distinct=True):
		restaurant = hs._get_restaurant(branch)
		profile = hs._get_pos_profile(branch)
		if not (restaurant and profile):
			out[branch] = "skipped: no restaurant / POS profile"
			continue
		if frappe.db.exists("POS Invoice", {"branch": branch, "posting_date": date, "docstatus": 1}):
			out[branch] = "skipped: already has orders today"
			continue
		company = frappe.db.get_value("POS Profile", profile, "company") or frappe.db.get_value(
			"Branch", branch, "company"
		)
		_roll_opening_forward(profile)

		tables = hs._get_tables(branch)
		price_list = hs._get_price_list()
		prices = hs._get_item_prices(price_list)
		items = [i for i in hs._get_items() if i.item_code in prices]
		customers = hs._get_customers()
		mop = hs._get_mode_of_payment()
		if not (items and prices and customers and mop):
			out[branch] = "skipped: catalog incomplete (run dev_seed.catalog.seed)"
			continue
		tax = hs._get_tax_template(restaurant)
		currency = frappe.db.get_value("Company", company, "default_currency") or "INR"
		cashiers = hs._ensure_min_staff("URY Cashier", hs.MIN_STAFF_PER_ROLE, "cashier") or ["Administrator"]
		waiters = hs._ensure_min_staff("URY Captain", hs.MIN_STAFF_PER_ROLE, "waiter") or ["Administrator"]
		repeat, one_time = hs._split_customer_pools(customers)

		made = 0
		for posting_time in _posting_times(per_branch, rng):
			order_type = rng.choice(hs.ORDER_TYPES)
			try:
				name = hs._seed_submitted_invoice(
					branch_name=branch,
					company_name=company,
					restaurant_name=restaurant,
					pos_profile=profile,
					price_list=price_list,
					tax_template=tax,
					table=rng.choice(tables) if (tables and order_type == "Dine In") else None,
					customer=hs._pick_customer(repeat, one_time),
					cashier=hs._weighted_pick(cashiers, hs.STAFF_WEIGHTS),
					waiter=hs._weighted_pick(waiters, hs.STAFF_WEIGHTS),
					order_type=order_type,
					no_of_pax=rng.randint(1, 6),
					posting_date=date,
					posting_time=posting_time,
					items=items,
					item_prices=prices,
					currency=currency,
					mode_of_payment=mop,
				)
			except Exception as e:
				frappe.db.rollback()
				print(f"  ! order at {posting_time} in {branch} failed: {e}")
				continue
			if name:
				made += 1
			frappe.db.commit()
		out[branch] = {"date": date, "orders": made}

	kots = order_kot_seed.seed() if with_kots else None
	print({"orders": out, "kots": kots})
	return {"orders": out, "kots": kots}
