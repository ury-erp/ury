"""Stage 3: batch-level reservation, availability, MTO consumption and POS batch.

Track sa-batch-production-release-1, tests 8-10. Real records; rolled back,
except the concurrency test, which must commit and cleans up after itself.
"""

import threading
import unittest

import frappe
from frappe.utils import add_days, today

from ury.ury.api import ury_batch_service as svc
from ury.ury.api.test_ury_batch_service import BatchTestCase
from ury.ury.api.ury_batch_pos import assign_reserved_batches
from ury.ury.api.ury_inventory_projection import get_allocatable_qty
from ury.ury.api.ury_reservation_service import create_reservation
from ury.ury.tests import batch_fixtures as fx

STOCK_AVAILABLE = {"availability_mode": "Stock Available"}


def reserve(item, qty, wh, order_ref, policy="PRE_PRODUCED"):
	return create_reservation(
		item_code=item, qty=qty, warehouse=wh, branch=fx.BRANCH, company=fx.company(),
		order_ref=order_ref, policy=policy, frozen_context=dict(STOCK_AVAILABLE),
	)


def rows_of(group):
	return frappe.get_all(
		"URY Stock Reservation", filters={"reservation_group": group},
		fields=["component_item", "batch_no", "qty"], order_by="creation asc",
	)


class BatchStockCase(BatchTestCase):
	def setUp(self):
		super().setUp()
		self.store = fx.warehouse("Stores")
		self.fg_wh = fx.warehouse("ZZ Batch FG")
		self.raw = fx.make_item("RAW")
		fx.receive(self.raw.name, 200, self.store)

	def produce(self, item, qty, expiry_in_days=None):
		se = fx.manufacture(item, qty, self.fg_wh, [(self.raw.name, qty)], self.store)
		batch = svc.get_produced_batches(se.name, item)[0].batch_no
		if expiry_in_days is not None:
			frappe.db.set_value("Batch", batch, "expiry_date", add_days(today(), expiry_in_days))
		return batch


class TestBatchReservation(BatchStockCase):
	def test_fefo_split_and_no_double_allocation(self):
		item = fx.make_item("RES", batch=True, expiry=True, shelf_life=5).name
		late = self.produce(item, 3, expiry_in_days=4)
		early = self.produce(item, 2, expiry_in_days=1)

		first = reserve(item, 4, self.fg_wh, "ZZ-ORDER-1")
		self.assertEqual(
			[(r.batch_no, r.qty) for r in rows_of(first["reservation_group"])], [(early, 2), (late, 2)]
		)
		second = reserve(item, 1, self.fg_wh, "ZZ-ORDER-2")
		self.assertEqual([(r.batch_no, r.qty) for r in rows_of(second["reservation_group"])], [(late, 1)])
		with self.assertRaises(frappe.ValidationError):
			reserve(item, 1, self.fg_wh, "ZZ-ORDER-3")

	def test_expired_batch_is_not_reserved_or_available(self):
		item = fx.make_item("EXPRES", batch=True, expiry=True, shelf_life=5).name
		expired = self.produce(item, 5)
		fresh = self.produce(item, 2)
		fx.expire_batch(expired)
		self.assertEqual(get_allocatable_qty(item, self.fg_wh, fx.company())["allocatable_qty"], 2)
		with self.assertRaises(frappe.ValidationError):
			reserve(item, 3, self.fg_wh, "ZZ-ORDER-4")
		group = reserve(item, 2, self.fg_wh, "ZZ-ORDER-5")["reservation_group"]
		self.assertEqual([r.batch_no for r in rows_of(group)], [fresh])
		self.assertEqual(get_allocatable_qty(item, self.fg_wh, fx.company())["allocatable_qty"], 0)

	def test_non_batch_item_keeps_one_row_without_batch(self):
		item = fx.make_item("PLAINRES").name
		fx.receive(item, 5, self.fg_wh)
		group = reserve(item, 3, self.fg_wh, "ZZ-ORDER-6")["reservation_group"]
		self.assertEqual([(r.batch_no, r.qty) for r in rows_of(group)], [(None, 3)])


class TestBatchPreservedThroughConsumption(BatchStockCase):
	def test_mto_consumes_the_reserved_component_batch(self):
		from ury.ury.api.ury_fulfilment_posting_service import _submit_stock_entry

		comp = fx.make_item("COMP", batch=True, expiry=True, shelf_life=5).name
		# Created first (FIFO would take it) but expires last; FEFO reserves the other one.
		old_late = self.produce(comp, 5, expiry_in_days=4)
		new_early = self.produce(comp, 5, expiry_in_days=1)
		dish = fx.make_item("DISH").name
		fx.make_bom(dish, [(comp, 1)])

		group = reserve(dish, 3, self.fg_wh, "ZZ-ORDER-7", policy="MADE_TO_ORDER")["reservation_group"]
		rows = rows_of(group)
		self.assertEqual([(r.batch_no, r.qty) for r in rows], [(new_early, 3)])

		payload = {
			"company": fx.company(), "production_policy": "MADE_TO_ORDER", "item_code": dish, "fg_item_code": dish,
			"fg_qty": 3, "accepted_qty": 3, "fg_warehouse": self.fg_wh,
			"components": [{"item_code": r.component_item, "qty": r.qty, "s_warehouse": self.fg_wh, "batch_no": r.batch_no} for r in rows],
		}
		se = _submit_stock_entry(frappe._dict(name="ZZ-BATCH-INTENT-7"), payload)
		self.assertEqual(fx.batch_qty(new_early, self.fg_wh), 2)
		self.assertEqual(fx.batch_qty(old_late, self.fg_wh), 5)
		self.assertTrue(se)


class TestPosBatchAssignment(BatchStockCase):
	def pos_doc(self, name, item, qty):
		doc = frappe.new_doc("POS Invoice")
		doc.name = name
		doc.append("items", {"item_code": item, "qty": qty, "stock_qty": qty, "warehouse": self.fg_wh})
		return doc

	def test_row_gets_reserved_batch_not_fifo(self):
		item = fx.make_item("POSRES", batch=True, expiry=True, shelf_life=5).name
		fifo_first = self.produce(item, 4, expiry_in_days=4)
		fefo_first = self.produce(item, 4, expiry_in_days=1)
		reserve(item, 2, self.fg_wh, "ZZ-POS-1")
		doc = self.pos_doc("ZZ-POS-1", item, 2)
		doc.items[0].batch_no = fifo_first  # what ERPNext's FIFO auto-pick would have set
		assign_reserved_batches(doc)
		self.assertEqual(doc.items[0].batch_no, fefo_first)
		self.assertEqual(doc.items[0].use_serial_batch_fields, 1)

	def test_expired_reservation_is_repicked(self):
		item = fx.make_item("POSEXP", batch=True, expiry=True, shelf_life=5).name
		reserved = self.produce(item, 2, expiry_in_days=1)
		other = self.produce(item, 3, expiry_in_days=3)
		reserve(item, 2, self.fg_wh, "ZZ-POS-2")
		fx.expire_batch(reserved)
		doc = self.pos_doc("ZZ-POS-2", item, 2)
		assign_reserved_batches(doc)
		self.assertEqual(doc.items[0].batch_no, other)

	def test_multi_batch_line_is_left_for_consolidation(self):
		item = fx.make_item("POSMULTI", batch=True, expiry=True, shelf_life=5).name
		self.produce(item, 2, expiry_in_days=1)
		self.produce(item, 2, expiry_in_days=2)
		reserve(item, 3, self.fg_wh, "ZZ-POS-3")
		doc = self.pos_doc("ZZ-POS-3", item, 3)
		doc.items[0].batch_no = "SOMETHING"
		assign_reserved_batches(doc)
		self.assertIsNone(doc.items[0].batch_no)

	def test_cashier_can_submit_pos_invoice_with_batch_item(self):
		item = fx.make_item("POSSUB", batch=True, expiry=True, shelf_life=5).name
		profile = frappe.db.get_value("POS Profile", {"branch": fx.BRANCH}, "name")
		pos_wh = frappe.db.get_value("POS Profile", profile, "warehouse")
		se = fx.manufacture(item, 3, pos_wh, [(self.raw.name, 3)], self.store)
		batch = svc.get_produced_batches(se.name, item)[0].batch_no
		cashier = frappe.db.get_value("POS Opening Entry", {"pos_profile": profile, "status": "Open", "docstatus": 1}, "user")
		if not cashier:
			self.skipTest("No open POS Opening Entry for profile URY on this site")
		customer = frappe.get_doc(
			{"doctype": "Customer", "customer_name": "ZZ Batch Test Customer", "customer_type": "Individual",
			 "mobile_no": "9999999999", "mobile_number": "9999999999"}
		).insert(ignore_permissions=True)
		mop = frappe.db.get_value("POS Payment Method", {"parent": profile}, "mode_of_payment")
		frappe.set_user(cashier)
		inv = frappe.get_doc(
			{"doctype": "POS Invoice", "pos_profile": profile, "customer": customer.name, "company": fx.company(),
			 "branch": fx.BRANCH, "is_pos": 1,
			 "items": [{"item_code": item, "qty": 2, "rate": 10, "warehouse": pos_wh}],
			 "payments": [{"mode_of_payment": mop, "amount": 20}]}
		)
		inv.insert(ignore_permissions=True)
		inv.submit()
		inv.reload()
		self.assertEqual(inv.items[0].batch_no, batch)
		self.assertTrue(inv.items[0].serial_and_batch_bundle)


class TestConcurrentBatchReservation(unittest.TestCase):
	"""Two real connections reserve the same batch at once: exactly one wins.

	Commits its fixtures (a concurrency test cannot share one transaction) and
	removes everything it created in tearDown.
	"""

	def setUp(self):
		frappe.set_user("Administrator")
		# This test commits, so the Stock Settings flag it needs is restored in tearDown.
		self._batch_flag = frappe.db.get_single_value("Stock Settings", "enable_serial_and_batch_no_for_item")
		frappe.db.set_single_value("Stock Settings", "enable_serial_and_batch_no_for_item", 1)
		self.store = fx.warehouse("Stores")
		self.fg_wh = fx.warehouse("ZZ Batch FG")
		self.raw = fx.make_item("CRAW").name
		self.item = fx.make_item("CONC", batch=True, expiry=True, shelf_life=5).name
		self.entries = [fx.receive(self.raw, 10, self.store).name]
		self.entries.append(fx.manufacture(self.item, 3, self.fg_wh, [(self.raw, 3)], self.store).name)
		frappe.db.commit()

	def tearDown(self):
		frappe.db.rollback()
		frappe.set_user("Administrator")
		frappe.db.delete("URY Stock Reservation", {"component_item": self.item})
		for name in reversed(self.entries):
			doc = frappe.get_doc("Stock Entry", name)
			if doc.docstatus == 1:
				doc.cancel()
			frappe.delete_doc("Stock Entry", name, force=1, ignore_permissions=True)
		for bundle in frappe.get_all("Serial and Batch Bundle", filters={"item_code": self.item}, pluck="name"):
			frappe.delete_doc("Serial and Batch Bundle", bundle, force=1, ignore_permissions=True)
		for batch in fx.batches_of(self.item):
			frappe.delete_doc("Batch", batch, force=1, ignore_permissions=True)
		frappe.db.delete("Stock Ledger Entry", {"item_code": ["in", [self.item, self.raw]]})
		frappe.db.delete("Bin", {"item_code": ["in", [self.item, self.raw]]})
		for item in (self.item, self.raw):
			frappe.delete_doc("Item", item, force=1, ignore_permissions=True)
		frappe.db.set_single_value("Stock Settings", "enable_serial_and_batch_no_for_item", self._batch_flag or 0)
		frappe.db.commit()

	def test_only_one_of_two_concurrent_reservations_succeeds(self):
		site = frappe.local.site
		barrier = threading.Barrier(2)
		results = []

		def worker(order_ref):
			frappe.init(site=site, sites_path=frappe.local.sites_path if hasattr(frappe.local, "sites_path") else ".")
			frappe.connect()
			frappe.set_user("Administrator")
			try:
				frappe.db.sql("select 1")  # pin a read view before the lock, like a real request
				barrier.wait()
				reserve(self.item, 3, self.fg_wh, order_ref)
				frappe.db.commit()
				results.append("ok")
			except frappe.ValidationError:
				frappe.db.rollback()
				results.append("rejected")
			finally:
				frappe.destroy()

		threads = [threading.Thread(target=worker, args=(f"ZZ-CONC-{i}",)) for i in range(2)]
		for t in threads:
			t.start()
		for t in threads:
			t.join(120)
		self.assertEqual(sorted(results), ["ok", "rejected"])
		reserved = frappe.get_all(
			"URY Stock Reservation", filters={"component_item": self.item, "status": "Reserved"}, pluck="qty"
		)
		self.assertEqual(sum(reserved), 3)
