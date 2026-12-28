"""Pre-Produced: usable prepared stock measured at Production Plan creation.

User decision 2026-11-11, track sa-batch-production-release-1. Real records,
rolled back.
"""

import json

import frappe
from frappe.utils import add_days, today

from ury.ury.api import ury_production_stock_offset as offsets
from ury.ury.api.test_ury_batch_service import BatchTestCase
from ury.ury.api.ury_production_target_compiler import compile_production_targets
from ury.ury.tests import batch_fixtures as fx


class PreProducedCase(BatchTestCase):
	def setUp(self):
		super().setUp()
		self.wh = fx.warehouse("ZZ Batch Kitchen")
		self.dept = fx.make_department("KIT", self.wh)
		self.unit = fx.make_unit("KIT", self.dept, self.wh)
		self.raw = fx.make_item("KRAW").name
		fx.receive(self.raw, 500, self.wh)

	def gravy(self, code="GRAVY", batch=False, batch_size=10):
		# Batch Size 10 with no cut: demand rounds up to a whole batch. Minimum stays 0.
		item = fx.make_item(code, batch=batch, expiry=batch, shelf_life=2 if batch else 0).name
		bom = fx.make_bom(item, [(self.raw, 1)]).name
		fx.make_config(item, "PRE_PRODUCED", bom, self.dept, self.unit, batch_size=batch_size, production_cut=0)
		return item, bom

	def snapshot(self, item, bom, qty):
		return {
			"branch": fx.BRANCH, "company": fx.company(), "plan_date": str(add_days(today(), 1)),
			"items": [{"item_code": item, "qty": qty, "stock_uom": "Nos", "department": self.dept,
					   "production_unit": self.unit, "production_policy": "PRE_PRODUCED", "bom": bom}],
		}

	def required(self, departments, item):
		for bucket in departments.values():
			for target in bucket.get("targets") or []:
				if target["item_code"] == item:
					return target["required_qty"]
		return 0


class TestStockSubtraction(PreProducedCase):
	def test_approved_83_usable_10_batch_10_produces_80(self):
		item, bom = self.gravy()
		fx.manufacture(item, 10, self.wh, [(self.raw, 10)], self.wh)
		snap = self.snapshot(item, bom, 83)
		discovered, _ = compile_production_targets(snap, fx.BRANCH, fx.company())
		self.assertEqual(self.required(discovered, item), 90)  # no stock subtracted
		measured = offsets.measure_offsets(discovered, fx.company())
		self.assertEqual(measured, {(item, self.wh): 10})
		departments, _ = compile_production_targets(snap, fx.BRANCH, fx.company(), stock_offsets=measured)
		self.assertEqual(self.required(departments, item), 80)

	def test_stock_covers_demand_gives_no_target(self):
		item, bom = self.gravy("COVERED")
		fx.manufacture(item, 70, self.wh, [(self.raw, 70)], self.wh)
		snap = self.snapshot(item, bom, 60)
		measured = offsets.measure_offsets(compile_production_targets(snap, fx.BRANCH, fx.company())[0], fx.company())
		departments, _ = compile_production_targets(snap, fx.BRANCH, fx.company(), stock_offsets=measured)
		self.assertEqual(self.required(departments, item), 0)

	def test_expired_and_reserved_stock_do_not_count(self):
		from ury.ury.api import ury_batch_service as svc
		from ury.ury.api.ury_reservation_service import create_reservation

		item, bom = self.gravy("BATCHGRAVY", batch=True)
		old = svc.get_produced_batches(fx.manufacture(item, 6, self.wh, [(self.raw, 6)], self.wh).name)[0].batch_no
		fx.manufacture(item, 10, self.wh, [(self.raw, 10)], self.wh)
		fx.expire_batch(old)
		create_reservation(
			item_code=item, qty=3, warehouse=self.wh, branch=fx.BRANCH, company=fx.company(),
			order_ref="ZZ-PP-ORDER", policy="PRE_PRODUCED", frozen_context={"availability_mode": "Stock Available"},
		)
		self.assertEqual(offsets.measure_usable_stock(item, self.wh, fx.company()), 7)


class TestFrozenAtPlanCreation(PreProducedCase):
	def make_sales_plan(self, snap):
		plan = frappe.get_doc(
			{"doctype": "URY Sales Plan", "branch": fx.BRANCH, "company": fx.company(),
			 "plan_date": snap["plan_date"], "items": []}
		)
		plan.flags.ignore_validate = True
		plan.flags.ignore_mandatory = True
		plan.db_insert()
		encoded = json.dumps(snap, sort_keys=True)
		frappe.db.set_value("URY Sales Plan", plan.name, {"approval_snapshot": encoded, "approval_snapshot_hash": "zz-hash"})
		return frappe.get_doc("URY Sales Plan", plan.name)

	def test_plan_freezes_stock_and_later_compiles_reuse_it(self):
		from ury.ury.api.ury_sales_plan_production_plan import create_or_get_department_production_plans

		item, bom = self.gravy("FROZEN")
		fx.manufacture(item, 10, self.wh, [(self.raw, 10)], self.wh)
		sales_plan = self.make_sales_plan(self.snapshot(item, bom, 83))

		result = create_or_get_department_production_plans(sales_plan, submit=False)
		plan_name = result["production_plans"][0]["production_plan"]
		plan = frappe.get_doc("Production Plan", plan_name)
		self.assertEqual(plan.po_items[0].planned_qty, 80)
		self.assertEqual(offsets.decode(plan.get(offsets.FIELD)), {(item, self.wh): 10})

		# Stock changes after creation do not move the plan's quantities.
		fx.manufacture(item, 20, self.wh, [(self.raw, 20)], self.wh)
		frozen = offsets.frozen_offsets(sales_plan.name, "zz-hash")
		departments, _ = compile_production_targets(sales_plan.approval_snapshot, fx.BRANCH, fx.company(), stock_offsets=frozen)
		self.assertEqual(self.required(departments, item), 80)
