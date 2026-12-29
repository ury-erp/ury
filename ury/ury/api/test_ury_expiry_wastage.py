"""Stage 5: midnight expired-stock wastage (track sa-batch-production-release-1, tests 11-13).

Real records, rolled back.
"""

import frappe

from ury.ury.api import ury_batch_service as svc
from ury.ury.api.test_ury_batch_service import BatchTestCase
from ury.ury.api.ury_expiry_wastage import run
from ury.ury.api.ury_wastage import approve_wastage, reject_wastage, submit_wastage
from ury.ury.tests import batch_fixtures as fx


class ExpiryWastageCase(BatchTestCase):
	def setUp(self):
		super().setUp()
		self.store = fx.warehouse("Stores")
		self.wh = fx.warehouse("ZZ Batch Expiry")
		fx.make_department("EXP", self.wh)
		self.raw = fx.make_item("ERAW").name
		fx.receive(self.raw, 100, self.store)
		self.item = fx.make_item("GRAVY", batch=True, expiry=True, shelf_life=1).name
		self.expired = self.produce(5)
		self.fresh = self.produce(4)
		fx.expire_batch(self.expired)

	def produce(self, qty):
		se = fx.manufacture(self.item, qty, self.wh, [(self.raw, qty)], self.store)
		return svc.get_produced_batches(se.name, self.item)[0].batch_no

	def drafts(self):
		return frappe.get_all(
			"URY Wastage",
			filters={"warehouse": self.wh, "wastage_source": "Batch Expiry", "docstatus": 0, "status": "Draft"},
			pluck="name",
		)

	def rows(self, name):
		return [(r.batch_no, r.qty) for r in frappe.get_doc("URY Wastage", name).items]


class TestExpiryWastageJob(ExpiryWastageCase):
	def test_creates_one_draft_for_expired_batch_only(self):
		created = run()
		mine = [n for n in created if frappe.db.get_value("URY Wastage", n, "warehouse") == self.wh]
		self.assertEqual(len(mine), 1)
		doc = frappe.get_doc("URY Wastage", mine[0])
		self.assertEqual((doc.status, doc.docstatus, doc.reason_category, doc.branch), ("Draft", 0, "Expired", fx.BRANCH))
		self.assertEqual(self.rows(doc.name), [(self.expired, 5)])

	def test_rerun_does_not_duplicate(self):
		run()
		run()
		self.assertEqual(len(self.drafts()), 1)

	def test_approval_issues_exactly_the_expired_batch(self):
		run()
		draft = self.drafts()[0]
		approve_wastage(draft, actor="Administrator")
		submit_wastage(draft, actor="Administrator")
		self.assertEqual(fx.batch_qty(self.expired, self.wh), 0)
		self.assertEqual(fx.batch_qty(self.fresh, self.wh), 4)
		se = frappe.db.get_value("URY Wastage", draft, "stock_entry")
		self.assertEqual(frappe.db.get_value("Stock Entry Detail", {"parent": se}, "batch_no"), self.expired)
		self.assertEqual(run(), [])

	def test_partial_approval_raises_the_remainder_next_run(self):
		run()
		draft = frappe.get_doc("URY Wastage", self.drafts()[0])
		draft.items[0].qty = 3
		draft.save(ignore_permissions=True)
		approve_wastage(draft.name, actor="Administrator")
		submit_wastage(draft.name, actor="Administrator")
		run()
		remainder = self.drafts()
		self.assertEqual(len(remainder), 1)
		self.assertEqual(self.rows(remainder[0]), [(self.expired, 2)])

	def test_rejected_draft_suppresses_until_quantity_changes(self):
		run()
		reject_wastage(self.drafts()[0], actor="Administrator")
		run()
		self.assertEqual(self.drafts(), [])
		# Quantity changes (1 unit issued elsewhere): raised again for the new quantity.
		fx.stock_entry(
			"Material Issue",
			[{"item_code": self.item, "qty": 1, "s_warehouse": self.wh, "batch_no": self.expired, "use_serial_batch_fields": 1}],
		)
		run()
		self.assertEqual(self.rows(self.drafts()[0]), [(self.expired, 4)])

	def test_cancelled_authorized_wastage_is_raised_again(self):
		run()
		draft = self.drafts()[0]
		approve_wastage(draft, actor="Administrator")
		submit_wastage(draft, actor="Administrator")
		frappe.get_doc("URY Wastage", draft).cancel()
		self.assertEqual(fx.batch_qty(self.expired, self.wh), 5)
		run()
		self.assertEqual(self.rows(self.drafts()[0]), [(self.expired, 5)])

	def test_batch_row_must_match_item_and_stock(self):
		doc = frappe.get_doc(
			{
				"doctype": "URY Wastage", "branch": fx.BRANCH, "company": fx.company(), "warehouse": self.wh,
				"reason_category": "Expired", "items": [{"item_code": self.item, "batch_no": self.expired, "qty": 9}],
			}
		)
		with self.assertRaises(frappe.ValidationError):
			doc.insert(ignore_permissions=True)
