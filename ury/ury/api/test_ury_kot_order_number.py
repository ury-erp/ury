"""Tests for ury_kot_order_number.

Order numbers come from one locked Series counter per POS Opening Entry, plus
one for its aggregator orders. The tests insert real rows with random names;
FrappeTestCase rolls them back.

Covers:
1. Numbers run 1, 2, 3 per shift whatever the bill names are
2. Separate counters per POS profile and per aggregator orders
3. Returns take no number; a rolled-back order leaves no gap
4. New shifts start at 1; a cancelled newer shift does not reset an older one
5. create_order_series is idempotent
6. The seeding patch continues open shifts and ignores closed ones
7. The number reaches the in-memory invoice and the KOT that is built from it
8. Shifts of one branch share a counter while one of them is open
"""

import unittest
from unittest.mock import MagicMock

import frappe
from frappe.query_builder import DocType
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_to_date, now_datetime, random_string

from ury.patches.v3_64 import seed_shift_order_numbers
from ury.ury.api.ury_kot_order_number import (
	_order_series,
	create_order_series,
	ensure_series,
	set_order_number,
)


def _shift(profile, status="Open", docstatus=1, creation=None, branch=None):
	entry = frappe.get_doc(
		{
			"doctype": "POS Opening Entry",
			"name": "POS-OPEN-" + random_string(10),
			"pos_profile": profile,
			"branch": branch,
			"status": status,
			"docstatus": docstatus,
			"creation": creation or now_datetime(),
		}
	)
	entry.db_insert()
	return entry


def _invoice(profile, order_type="Dine In", is_return=0, number=None, creation=None):
	invoice = frappe.get_doc(
		{
			"doctype": "POS Invoice",
			"name": "POS-INV-" + random_string(10),
			"pos_profile": profile,
			"order_type": order_type,
			"is_return": is_return,
			"custom_ury_order_number": number,
			"creation": creation or now_datetime(),
		}
	)
	invoice.db_insert()
	return invoice


def _profile(branch=None):
	"""Insert a POS Profile row of `branch`; shifts and invoices point at it by name."""
	name = "POS-" + random_string(8)
	frappe.get_doc({"doctype": "POS Profile", "name": name, "branch": branch}).db_insert()
	return name


def _open_counter(profile):
	"""Open a shift of `profile` the way the POS opening does: submit runs create_order_series."""
	shift = _shift(profile, branch=frappe.db.get_value("POS Profile", profile, "branch"))
	create_order_series(shift)
	return shift


def _series_rows(prefix):
	series = DocType("Series")
	return frappe.qb.from_(series).where(series.name.like(prefix + "%")).select(series.name).run()


def _series_current(key):
	series = DocType("Series")
	rows = frappe.qb.from_(series).where(series.name == key).select(series.current).run()
	return rows[0][0] if rows else None


def _number(profile, order_type="Dine In"):
	"""Save a new invoice and return the number set on it."""
	invoice = _invoice(profile, order_type)
	set_order_number(invoice, "after_insert")
	return invoice.custom_ury_order_number


class TestOrderNumbering(FrappeTestCase):
	def setUp(self):
		super().setUp()
		self.profile = "POS-" + random_string(8)

	def test_numbers_run_from_one_whatever_the_bill_names(self):
		_shift(self.profile)
		numbers = [_number(self.profile) for _ in range(3)]
		self.assertEqual(numbers, ["1", "2", "3"])

	def test_profiles_count_separately(self):
		other = "POS-" + random_string(8)
		_shift(self.profile)
		_shift(other)
		self.assertEqual(_number(self.profile), "1")
		self.assertEqual(_number(other), "1")
		self.assertEqual(_number(self.profile), "2")

	def test_aggregator_orders_count_separately(self):
		_shift(self.profile)
		self.assertEqual(_number(self.profile), "1")
		self.assertEqual(_number(self.profile, "Aggregators"), "AGR - 1")
		self.assertEqual(_number(self.profile, "Aggregators"), "AGR - 2")
		self.assertEqual(_number(self.profile), "2")

	def test_return_takes_no_number(self):
		_shift(self.profile)
		return_invoice = _invoice(self.profile, is_return=1)
		set_order_number(return_invoice, "after_insert")
		self.assertIsNone(return_invoice.custom_ury_order_number)
		self.assertEqual(_number(self.profile), "1")

	def test_rolled_back_order_leaves_no_gap(self):
		_shift(self.profile)
		self.assertEqual(_number(self.profile), "1")
		frappe.db.savepoint("order_gap")
		self.assertEqual(_number(self.profile), "2")
		frappe.db.rollback(save_point="order_gap")
		self.assertEqual(_number(self.profile), "2")

	def test_new_shift_starts_at_one(self):
		first = _shift(self.profile)
		_number(self.profile)
		_number(self.profile)
		frappe.db.set_value("POS Opening Entry", first.name, "status", "Closed")
		_shift(self.profile)
		self.assertEqual(_number(self.profile), "1")

	def test_cancelled_newer_shift_lets_older_shift_continue(self):
		older = _shift(self.profile)
		self.assertEqual(_number(self.profile), "1")
		self.assertEqual(_number(self.profile), "2")
		newer = _shift(self.profile)
		frappe.db.set_value("POS Opening Entry", newer.name, "docstatus", 2)
		self.assertEqual(_number(self.profile), "3")
		self.assertIsNotNone(_series_current(_order_series(older.name)))

	def test_no_open_shift_keeps_default_numbers(self):
		self.assertEqual(_number(self.profile), "1")
		self.assertEqual(_number(self.profile, "Aggregators"), "AGR - 1")


class TestSharedCounter(FrappeTestCase):
	def setUp(self):
		super().setUp()
		self.branch = "BR-" + random_string(8)
		self.counter = _profile(self.branch)
		self.other_counter = _profile(self.branch)

	def test_counters_of_one_branch_share_numbers(self):
		first = _open_counter(self.counter)
		_open_counter(self.other_counter)
		self.assertEqual(_number(self.counter), "1")
		self.assertEqual(_number(self.other_counter), "2")
		self.assertEqual(_number(self.counter), "3")
		self.assertEqual(_number(self.other_counter, "Aggregators"), "AGR - 1")
		self.assertEqual(_number(self.counter, "Aggregators"), "AGR - 2")
		self.assertEqual(_series_current(_order_series(first.name)), 3)

	def test_reopened_counter_continues_while_another_is_open(self):
		_open_counter(self.counter)
		other = _open_counter(self.other_counter)
		self.assertEqual(_number(self.counter), "1")
		self.assertEqual(_number(self.other_counter), "2")
		frappe.db.set_value("POS Opening Entry", other.name, "status", "Closed")
		_open_counter(self.other_counter)
		self.assertEqual(_number(self.counter), "3")
		self.assertEqual(_number(self.other_counter), "4")

	def test_numbers_restart_once_all_counters_have_closed(self):
		first = _open_counter(self.counter)
		second = _open_counter(self.other_counter)
		self.assertEqual(_number(self.counter), "1")
		self.assertEqual(_number(self.other_counter), "2")
		for shift in (first, second):
			frappe.db.set_value("POS Opening Entry", shift.name, "status", "Closed")
		_open_counter(self.counter)
		self.assertEqual(_number(self.other_counter), "1")

	def test_shift_open_at_upgrade_keeps_its_own_numbers(self):
		legacy = _shift(self.counter, branch=self.branch)
		self.assertEqual(_number(self.counter), "1")
		self.assertEqual(_number(self.counter), "2")
		_open_counter(self.other_counter)
		self.assertEqual(_series_current(_order_series(legacy.name)), 2)
		self.assertEqual(_number(self.other_counter), "3")
		self.assertEqual(_number(self.counter), "4")

	def test_branches_count_separately(self):
		other_branch = _profile("BR-" + random_string(8))
		_open_counter(self.counter)
		_open_counter(other_branch)
		self.assertEqual(_number(self.counter), "1")
		self.assertEqual(_number(other_branch), "1")
		self.assertEqual(_number(self.counter), "2")


class TestCreateOrderSeries(FrappeTestCase):
	def test_is_safe_to_call_twice(self):
		"""Two first orders may arrive together, so the rows must be created once."""
		profile = "POS-" + random_string(8)
		shift = _shift(profile)
		create_order_series(shift)
		create_order_series(shift)
		self.assertEqual(len(_series_rows(f"URY-ORDER-NO-{shift.name}")), 2)

		self.assertEqual(_number(profile), "1")

	def test_ensure_series_keeps_an_existing_counter(self):
		key = "URY-ORDER-NO-" + random_string(10)
		ensure_series(key, 5)
		ensure_series(key, 0)
		self.assertEqual(_series_current(key), 5)


class TestSeedShiftOrderNumbersPatch(FrappeTestCase):
	def setUp(self):
		super().setUp()
		self.profile = "POS-" + random_string(8)
		self.closed_profile = "POS-" + random_string(8)
		start = add_to_date(now_datetime(), hours=-2)
		self.shift = _shift(self.profile, creation=start)
		_invoice(self.profile, creation=add_to_date(start, hours=-1), number="50")
		for number in ("4", "AGR - 2", "x", "7", "AGR - y", "9"):
			is_return = int(number == "9")
			order_type = "Aggregators" if number.startswith("AGR") else "Dine In"
			_invoice(self.profile, order_type, is_return=is_return, number=number)

		self.closed = _shift(self.closed_profile, status="Closed", creation=start)
		_invoice(self.closed_profile, number="30")

	def test_continues_open_shift_and_ignores_closed_ones(self):
		seed_shift_order_numbers.execute()
		seed_shift_order_numbers.execute()

		self.assertEqual(_number(self.profile), "8")
		self.assertEqual(_number(self.profile, "Aggregators"), "AGR - 3")
		self.assertIsNone(_series_current(_order_series(self.closed.name)))

	def test_never_lowers_an_existing_counter(self):
		ensure_series(_order_series(self.shift.name), 10)
		seed_shift_order_numbers.execute()
		self.assertEqual(_number(self.profile), "11")


class TestInMemoryInvoiceNumber(FrappeTestCase):
	"""The number must reach the in-memory invoice, not only the database.

	`sync_order` hands the just-inserted invoice to `kot_execute` through
	`remember_doc`; `create_kot_doc` copies `custom_ury_order_number` from that
	same object into URY KOT `order_no`. A database-only write left the first
	KOT of every new order without an order number.
	"""

	def setUp(self):
		super().setUp()
		self.profile = "POS-" + random_string(8)

	def test_first_invoice_of_shift_sets_doc_value(self):
		_shift(self.profile)
		invoice = _invoice(self.profile)
		set_order_number(invoice, "after_insert")
		self.assertEqual(invoice.custom_ury_order_number, "1")
		self.assertEqual(
			frappe.db.get_value("POS Invoice", invoice.name, "custom_ury_order_number"), "1"
		)

	def test_aggregator_sets_doc_value_with_prefix(self):
		_shift(self.profile)
		invoice = _invoice(self.profile, "Aggregators")
		set_order_number(invoice, "after_insert")
		self.assertEqual(invoice.custom_ury_order_number, "AGR - 1")

	def test_does_not_use_db_set(self):
		"""`db_set` would run the invoice's change hooks again on every order."""
		_shift(self.profile)
		invoice = _invoice(self.profile)
		invoice.db_set = MagicMock()
		set_order_number(invoice, "after_insert")
		invoice.db_set.assert_not_called()
		self.assertEqual(invoice.custom_ury_order_number, "1")

	def test_remembered_invoice_carries_number_to_kot_execute(self):
		"""The path `sync_order` -> `remember_doc` -> `request_doc` in `kot_execute`."""
		from ury.ury.api.ury_production_context import (
			production_context_memo,
			remember_doc,
			request_doc,
		)

		_shift(self.profile)
		invoice = _invoice(self.profile)
		with production_context_memo():
			set_order_number(invoice, "after_insert")
			remember_doc(invoice)
			loaded = request_doc("POS Invoice", invoice.name)
		self.assertIs(loaded, invoice)
		self.assertEqual(loaded.custom_ury_order_number, "1")


if __name__ == "__main__":
	unittest.main()
