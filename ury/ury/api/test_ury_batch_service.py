import unittest

import frappe
from frappe.utils import add_days, getdate, today

from ury.ury.api import ury_batch_service as svc
from ury.ury.tests import batch_fixtures as fx


class BatchTestCase(unittest.TestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.savepoint("batch_test")
		# ERPNext refuses Has Batch No unless this Stock Settings flag is on; sites differ.
		# Set inside the test transaction, so it is rolled back with everything else.
		frappe.db.set_single_value("Stock Settings", "enable_serial_and_batch_no_for_item", 1)

	def tearDown(self):
		frappe.db.rollback(save_point="batch_test")
		frappe.clear_cache()


class TestValidateBatchConfig(BatchTestCase):
	def test_non_batch_item_passes(self):
		item = fx.make_item("PLAIN")
		svc.validate_batch_config(item.name)

	def test_batch_item_without_auto_create_is_refused(self):
		item = fx.make_item("NOAUTO", batch=True, create_new_batch=False)
		with self.assertRaises(frappe.ValidationError):
			svc.validate_batch_config(item.name)

	def test_expiry_item_with_shelf_life_passes(self):
		item = fx.make_item("EXP", batch=True, expiry=True, shelf_life=2)
		svc.validate_batch_config(item.name)

	def test_expiry_without_shelf_life_is_refused(self):
		item = fx.make_item("EXPNOSHELF", batch=True, expiry=False)
		frappe.db.set_value("Item", item.name, {"has_expiry_date": 1, "shelf_life_in_days": 0})
		frappe.clear_document_cache("Item", item.name)
		with self.assertRaises(frappe.ValidationError):
			svc.validate_batch_config(item.name)


class TestBatchBalancesAndFefo(BatchTestCase):
	def setUp(self):
		super().setUp()
		self.store = fx.warehouse("Stores")
		self.fg = fx.warehouse("Finished Goods")
		self.raw = fx.make_item("RAW")
		self.item = fx.make_item("FG", batch=True, expiry=True, shelf_life=3)
		fx.receive(self.raw.name, 100, self.store)
		self.b_old = svc.get_produced_batches(
			fx.manufacture(self.item.name, 4, self.fg, [(self.raw.name, 4)], self.store).name
		)[0].batch_no
		self.b_new = svc.get_produced_batches(
			fx.manufacture(self.item.name, 3, self.fg, [(self.raw.name, 3)], self.store).name
		)[0].batch_no
		# make the first batch expire earlier than the second, but still in the future
		frappe.db.set_value("Batch", self.b_old, "expiry_date", add_days(today(), 1))

	def test_produced_batch_has_expiry_from_shelf_life(self):
		mfg, exp = frappe.db.get_value("Batch", self.b_new, ["manufacturing_date", "expiry_date"])
		self.assertEqual(getdate(mfg), getdate(today()))
		self.assertEqual(getdate(exp), getdate(add_days(today(), 3)))

	def test_balances_are_fefo(self):
		rows = svc.get_batch_balances(self.item.name, self.fg)
		self.assertEqual([r.batch_no for r in rows], [self.b_old, self.b_new])
		self.assertEqual([r.qty for r in rows], [4, 3])

	def test_expired_batch_excluded_unless_requested(self):
		fx.expire_batch(self.b_old)
		self.assertEqual([r.batch_no for r in svc.get_batch_balances(self.item.name, self.fg)], [self.b_new])
		self.assertEqual(len(svc.get_batch_balances(self.item.name, self.fg, include_expired=True)), 2)
		self.assertEqual(svc.get_usable_qty(self.item.name, self.fg), 3)

	def test_reserved_quantity_is_deducted(self):
		usable = svc.get_usable_batches(self.item.name, self.fg, reserved_by_batch={self.b_old: 4, self.b_new: 1})
		self.assertEqual([(r.batch_no, r.qty) for r in usable], [(self.b_new, 2)])

	def test_allocate_fefo_splits_across_batches(self):
		usable = svc.get_usable_batches(self.item.name, self.fg)
		allocations, shortfall = svc.allocate_fefo(usable, 6)
		self.assertEqual([(a.batch_no, a.qty) for a in allocations], [(self.b_old, 4), (self.b_new, 2)])
		self.assertEqual(shortfall, 0)
		_, shortfall = svc.allocate_fefo(usable, 9)
		self.assertEqual(shortfall, 2)
