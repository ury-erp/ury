"""Stage 2: every URY production path produces into a new ERPNext Batch.

Real records, rolled back after each test. Track sa-batch-production-release-1,
tests 1-7.
"""

import frappe
from frappe.utils import add_days, getdate, today

from erpnext.manufacturing.doctype.work_order.work_order import make_stock_entry as wo_make_stock_entry

from ury.ury.api import ury_batch_service as svc
from ury.ury.api.test_ury_batch_service import BatchTestCase
from ury.ury.api.ury_batch_manufacture_service import BatchManufactureError, receive_batch, start_batch
from ury.ury.api.ury_production_plan_auto_work_order import create_manufacture_entry
from ury.ury.tests import batch_fixtures as fx


class ProductionPathCase(BatchTestCase):
	def setUp(self):
		super().setUp()
		self.dept_wh = fx.warehouse("ZZ Batch Dept")
		self.unit_wh = fx.warehouse("ZZ Batch Unit")
		self.dept = fx.make_department("A", self.dept_wh)
		self.unit = fx.make_unit("A", self.dept, self.unit_wh)
		self.raw = fx.make_item("RAW")
		fx.receive(self.raw.name, 500, self.unit_wh)
		fx.receive(self.raw.name, 500, self.dept_wh)

	def fg(self, code, **kw):
		item = fx.make_item(code, **kw)
		bom = fx.make_bom(item.name, [(self.raw.name, 1)])
		return item, bom


class TestStartBatch(ProductionPathCase):
	def test_creates_batch_with_expiry_and_replay_reuses_it(self):
		item, bom = self.fg("SB", batch=True, expiry=True, shelf_life=2)
		config = fx.make_config(item.name, "PRE_PRODUCED", bom.name, self.dept, self.unit)

		first = start_batch(config.name, 4, idempotency_key="zz-batch-k1")
		self.assertEqual(len(first["batches"]), 1)
		batch = first["batches"][0]
		self.assertEqual(batch.qty, 4)
		self.assertEqual(batch.warehouse, self.dept_wh)
		mfg, exp, ref = frappe.db.get_value("Batch", batch.batch_no, ["manufacturing_date", "expiry_date", "reference_name"])
		self.assertEqual(getdate(mfg), getdate(today()))
		self.assertEqual(getdate(exp), getdate(add_days(today(), 2)))
		self.assertEqual(ref, first["stock_entry"])

		replay = start_batch(config.name, 4, idempotency_key="zz-batch-k1")
		self.assertTrue(replay["idempotent_replay"])
		self.assertEqual(replay["stock_entry"], first["stock_entry"])
		self.assertEqual(fx.batches_of(item.name), [batch.batch_no])

		second = start_batch(config.name, 2, idempotency_key="zz-batch-k2")
		self.assertNotEqual(second["batches"][0].batch_no, batch.batch_no)
		self.assertEqual(len(fx.batches_of(item.name)), 2)

	def test_batch_item_without_auto_create_fails_before_work_order(self):
		item, bom = self.fg("SBNOAUTO", batch=True, create_new_batch=False)
		config = fx.make_config(item.name, "PRE_PRODUCED", bom.name, self.dept, self.unit)
		before = frappe.db.count("Work Order", {"production_item": item.name})
		with self.assertRaises(frappe.ValidationError):
			start_batch(config.name, 4, idempotency_key="zz-batch-noauto")
		self.assertEqual(frappe.db.count("Work Order", {"production_item": item.name}), before)

	def test_batch_without_expiry_tracking_has_no_expiry(self):
		item, bom = self.fg("SBNOEXP", batch=True)
		config = fx.make_config(item.name, "PRE_PRODUCED", bom.name, self.dept, self.unit)
		result = start_batch(config.name, 3, idempotency_key="zz-batch-noexp")
		self.assertIsNone(frappe.db.get_value("Batch", result["batches"][0].batch_no, "expiry_date"))

	def test_non_batch_item_unchanged(self):
		item, bom = self.fg("SBPLAIN")
		config = fx.make_config(item.name, "PRE_PRODUCED", bom.name, self.dept, self.unit)
		result = start_batch(config.name, 3, idempotency_key="zz-batch-plain")
		self.assertEqual(result["batches"], [])
		self.assertEqual(frappe.db.get_value("Bin", {"item_code": item.name, "warehouse": self.dept_wh}, "actual_qty"), 3)


class TestReceiveBatch(ProductionPathCase):
	def test_external_receipt_creates_batch(self):
		item = fx.make_item("RB", batch=True, expiry=True, shelf_life=1)
		recv_wh = fx.warehouse("ZZ Batch Receiving")
		config = fx.make_config(
			item.name, "PRE_PRODUCED", None, self.dept, self.unit,
			sourcing_mode="EXTERNAL_RECEIPT", external_receiving_warehouse=recv_wh,
		)
		result = receive_batch(config.name, 5, idempotency_key="zz-batch-r1")
		self.assertEqual(len(result["batches"]), 1)
		self.assertEqual(result["batches"][0].qty, 5)
		self.assertEqual(getdate(result["batches"][0].expiry_date), getdate(add_days(today(), 1)))


class TestBatchRequestKey(ProductionPathCase):
	def receiving_config(self, code):
		item = fx.make_item(code)
		recv_wh = fx.warehouse("ZZ Batch Receiving")
		config = fx.make_config(
			item.name, "PRE_PRODUCED", None, self.dept, self.unit,
			sourcing_mode="EXTERNAL_RECEIPT", external_receiving_warehouse=recv_wh,
		)
		return item, recv_wh, config

	def assert_refused(self, reason_code, method, *args, **kwargs):
		with self.assertRaises(BatchManufactureError) as ctx:
			method(*args, **kwargs)
		self.assertEqual(ctx.exception.reason_code, reason_code)

	def test_receive_books_stock_once_per_key(self):
		item, recv_wh, config = self.receiving_config("RBKEY")
		for missing in (None, "", "   ", "x" * 141):
			self.assert_refused("IDEMPOTENCY_KEY_REQUIRED", receive_batch, config.name, 5, idempotency_key=missing)

		first = receive_batch(config.name, 5, idempotency_key="zz-key-1")
		replay = receive_batch(config.name, 5, idempotency_key="zz-key-1")
		self.assertTrue(replay["idempotent_replay"])
		self.assertEqual(replay["stock_entry"], first["stock_entry"])
		self.assertEqual(frappe.db.get_value("Bin", {"item_code": item.name, "warehouse": recv_wh}, "actual_qty"), 5)

		self.assert_refused("IDEMPOTENCY_KEY_REUSED", receive_batch, config.name, 50, idempotency_key="zz-key-1")
		_item, _wh, other = self.receiving_config("RBOTHER")
		self.assert_refused("IDEMPOTENCY_KEY_REUSED", receive_batch, other.name, 5, idempotency_key="zz-key-1")

	def test_receive_books_the_rate_paid(self):
		item, recv_wh, config = self.receiving_config("RBRATE")
		fx.receive(item.name, 10, recv_wh)
		known = receive_batch(config.name, 1, idempotency_key="zz-rate-0")["rate"]

		paid = known + 3
		result = receive_batch(config.name, 5, idempotency_key="zz-rate-1", rate=str(paid))
		self.assertEqual(result["rate"], paid)
		ledger = {"voucher_no": result["stock_entry"], "item_code": item.name}
		self.assertEqual(frappe.db.get_value("Stock Ledger Entry", ledger, "incoming_rate"), paid)

		self.assertTrue(receive_batch(config.name, 5, idempotency_key="zz-rate-1", rate=paid)["idempotent_replay"])
		self.assert_refused(
			"IDEMPOTENCY_KEY_REUSED", receive_batch, config.name, 5, idempotency_key="zz-rate-1", rate=paid + 1
		)
		for bad in (0, -1, "abc", "0.0000000001"):
			self.assert_refused("INVALID_RATE", receive_batch, config.name, 5, idempotency_key="zz-rate-2", rate=bad)

	def test_start_refuses_a_reused_key_before_making_a_work_order(self):
		# the Work Order needs a source warehouse for each ingredient
		self.raw.append("item_defaults", {"company": fx.company(), "default_warehouse": self.unit_wh})
		self.raw.save(ignore_permissions=True)
		item, bom = self.fg("SBKEY")
		config = fx.make_config(item.name, "PRE_PRODUCED", bom.name, self.dept, self.unit)
		self.assert_refused("IDEMPOTENCY_KEY_REQUIRED", start_batch, config.name, 3)
		start_batch(config.name, 3, idempotency_key="zz-key-2")
		self.assert_refused("IDEMPOTENCY_KEY_REUSED", start_batch, config.name, 30, idempotency_key="zz-key-2")
		self.assertEqual(frappe.db.count("Work Order", {"production_item": item.name}), 1)


class TestProductionPlanPartialProduction(ProductionPathCase):
	def test_partial_production_posts_actual_quantity_per_batch(self):
		item, bom = self.fg("PP", batch=True, expiry=True, shelf_life=2)
		wo = frappe.get_doc(
			{
				"doctype": "Work Order",
				"production_item": item.name,
				"bom_no": bom.name,
				"qty": 5,
				"company": fx.company(),
				"skip_transfer": 1,
				"source_warehouse": self.dept_wh,
				"wip_warehouse": self.dept_wh,
				"fg_warehouse": self.dept_wh,
			}
		)
		wo.insert(ignore_permissions=True)
		wo.submit()

		partial = frappe.get_doc(wo_make_stock_entry(wo.name, purpose="Manufacture", qty=2))
		partial.insert(ignore_permissions=True)
		partial.submit()

		rest = create_manufacture_entry(wo.name)
		self.assertIsNotNone(rest)
		first = svc.get_produced_batches(partial.name, item.name)
		second = svc.get_produced_batches(rest, item.name)
		self.assertEqual([b.qty for b in first], [2])
		self.assertEqual([b.qty for b in second], [3])
		self.assertNotEqual(first[0].batch_no, second[0].batch_no)
		self.assertEqual(frappe.db.get_value("Work Order", wo.name, "produced_qty"), 5)
		self.assertIsNone(create_manufacture_entry(wo.name))
		self.assertEqual(len(fx.batches_of(item.name)), 2)


class TestMtoPosting(ProductionPathCase):
	def payload(self, fg_item, qty):
		return {
			"company": fx.company(),
			"production_policy": "MADE_TO_ORDER",
			"item_code": fg_item,
			"fg_item_code": fg_item,
			"fg_qty": qty,
			"accepted_qty": qty,
			"fg_warehouse": self.unit_wh,
			"components": [{"item_code": self.raw.name, "qty": qty, "s_warehouse": self.unit_wh}],
		}

	def test_mto_manufacture_creates_batch(self):
		from ury.ury.api.ury_fulfilment_posting_service import _submit_stock_entry

		item, _bom = self.fg("MTO", batch=True, expiry=True, shelf_life=1)
		intent = frappe._dict(name="ZZ-BATCH-INTENT-1")
		se_name = _submit_stock_entry(intent, self.payload(item.name, 4))
		batches = svc.get_produced_batches(se_name, item.name)
		self.assertEqual([b.qty for b in batches], [4])
		self.assertEqual(getdate(batches[0].expiry_date), getdate(add_days(today(), 1)))

	def test_mto_misconfigured_batch_item_is_classified(self):
		from ury.ury.api.ury_fulfilment_posting_service import FulfilmentPostingError, _submit_stock_entry

		item, _bom = self.fg("MTONOAUTO", batch=True, create_new_batch=False)
		with self.assertRaises(FulfilmentPostingError) as ctx:
			_submit_stock_entry(frappe._dict(name="ZZ-BATCH-INTENT-2"), self.payload(item.name, 1))
		self.assertEqual(ctx.exception.reason_code, "BATCH_CONFIGURATION")


class TestBulkProduction(ProductionPathCase):
	def test_bulk_production_creates_batch_and_retry_does_not_duplicate(self):
		item, bom = self.fg("BULK", batch=True, expiry=True, shelf_life=2)
		doc = frappe.get_doc(
			{
				"doctype": "Bulk Production",
				"branch": fx.BRANCH,
				"company": fx.company(),
				"warehouse": self.dept_wh,
				"posting_date": today(),
				"bulk_production_items": [{"bom": bom.name, "item_name": item.name, "qty": 6}],
			}
		)
		doc.insert(ignore_permissions=True)
		doc.submit()
		doc.reload()
		self.assertEqual(len(doc.production_items), 1)
		batches = svc.get_produced_batches(doc.production_items[0].stock_entry, item.name)
		self.assertEqual([b.qty for b in batches], [6])

		doc.retry()
		doc.reload()
		self.assertEqual(len(doc.production_items), 1)
		self.assertEqual(len(fx.batches_of(item.name)), 1)

	def test_bulk_production_refuses_misconfigured_batch_item(self):
		item, bom = self.fg("BULKNOAUTO", batch=True, create_new_batch=False)
		doc = frappe.get_doc(
			{
				"doctype": "Bulk Production",
				"branch": fx.BRANCH,
				"company": fx.company(),
				"warehouse": self.dept_wh,
				"posting_date": today(),
				"bulk_production_items": [{"bom": bom.name, "item_name": item.name, "qty": 2}],
			}
		)
		with self.assertRaises(frappe.ValidationError):
			doc.insert(ignore_permissions=True)
