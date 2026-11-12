"""Stage 4: Minimum Production Qty for MTO (finished stock first, surplus reused)
and Pre-Produced target rounding. Track sa-batch-production-release-1.
Real records, rolled back.
"""

import frappe

from ury.ury.api import ury_batch_service as svc
from ury.ury.api.test_ury_batch_service import BatchTestCase
from ury.ury.api.ury_fulfilment_posting_service import (
	FulfilmentPostingError,
	_hold_produced_for_order,
	_reservation_rows,
	_submit_stock_entry,
)
from ury.ury.api.ury_reservation_service import create_reservation, fulfil_reservation_if_pending
from ury.ury.tests import batch_fixtures as fx


class MtoCase(BatchTestCase):
	def setUp(self):
		super().setUp()
		self.unit_wh = fx.warehouse("ZZ Batch MTO Unit")
		self.dept = fx.make_department("MTO", self.unit_wh)
		self.unit = fx.make_unit("MTO", self.dept, self.unit_wh)
		self.raw = fx.make_item("MRAW").name
		fx.receive(self.raw, 200, self.unit_wh)

	def mto_item(self, code, minimum, batch=True):
		item = fx.make_item(code, batch=batch, expiry=batch, shelf_life=2 if batch else 0).name
		bom = fx.make_bom(item, [(self.raw, 1)])
		config = fx.make_config(item, "MADE_TO_ORDER", bom.name, self.dept, self.unit, minimum=minimum)
		return item, config.name

	def order(self, item, config, qty, order_ref):
		return create_reservation(
			item_code=item, qty=qty, warehouse=self.unit_wh, branch=fx.BRANCH, company=fx.company(),
			order_ref=order_ref, policy="MADE_TO_ORDER",
			frozen_context={"availability_mode": "Stock Available", "production_configuration": config,
							"reservation_line_key": f"{order_ref}-L1"},
		)

	def post_production(self, item, order_ref, result, qty):
		"""What READY posting does: Manufacture the rounded qty, hold the order's share."""
		rows = frappe.get_all(
			"URY Stock Reservation", filters={"reservation_group": result["reservation_group"]},
			fields=["component_item", "qty", "batch_no"],
		)
		payload = {
			"company": fx.company(), "branch": fx.BRANCH, "production_policy": "MADE_TO_ORDER",
			"item_code": item, "fg_item_code": item, "fg_qty": result["production_qty"], "accepted_qty": qty,
			"fg_warehouse": self.unit_wh, "order_ref": order_ref, "reservation_line_key": f"{order_ref}-L1",
			"mto_sale_hold_qty": qty - result["fg_from_stock"],
			"components": [{"item_code": r.component_item, "qty": r.qty, "s_warehouse": self.unit_wh, "batch_no": r.batch_no} for r in rows],
		}
		intent = frappe._dict(name=f"ZZ-INTENT-{order_ref}")
		se = _submit_stock_entry(intent, payload)
		_hold_produced_for_order(intent, payload, se)
		fulfil_reservation_if_pending(result["reservation_group"])

	def sell(self, item, order_ref):
		"""What the consolidated sale does: issue the held finished goods, close the holds."""
		holds = frappe.get_all(
			"URY Stock Reservation",
			filters={"order_ref": order_ref, "component_item": item, "status": "Reserved"},
			fields=["batch_no", "qty", "reservation_group"],
		)
		rows = [
			{"item_code": item, "qty": h.qty, "s_warehouse": self.unit_wh, "batch_no": h.batch_no, "use_serial_batch_fields": 1}
			for h in holds
		]
		if rows:
			fx.stock_entry("Material Issue", rows)
		for group in {h.reservation_group for h in holds}:
			fulfil_reservation_if_pending(group)

	def usable(self, item):
		return svc.get_usable_qty(item, self.unit_wh)


class TestMtoMinimumGoldenSequence(MtoCase):
	def test_madhooth_orders_3_1_1_3_5(self):
		item, config = self.mto_item("MADHOOTH", minimum=4)
		expected = [(3, 4, 1), (1, 0, 0), (1, 4, 3), (3, 0, 0), (5, 8, 3)]
		for i, (qty, produced, closing) in enumerate(expected, start=1):
			order_ref = f"ZZ-MAD-{i}"
			result = self.order(item, config, qty, order_ref)
			self.assertEqual(result["production_qty"], produced, f"order {i} production")
			if produced:
				self.post_production(item, order_ref, result, qty)
			else:
				with self.assertRaises(FulfilmentPostingError) as ctx:
					_reservation_rows(order_ref, item, fx.BRANCH, fx.company(), reservation_line_key=f"{order_ref}-L1")
				self.assertEqual(ctx.exception.reason_code, "NO_PRODUCTION_REQUIRED")
			self.sell(item, order_ref)
			self.assertEqual(self.usable(item), closing, f"order {i} closing stock")

	def test_surplus_is_not_taken_by_another_order_before_the_sale(self):
		item, config = self.mto_item("HOLD", minimum=4)
		first = self.order(item, config, 3, "ZZ-HOLD-1")
		self.post_production(item, "ZZ-HOLD-1", first, 3)
		# 4 produced, 3 held for order 1 until its sale: only 1 is free.
		second = self.order(item, config, 2, "ZZ-HOLD-2")
		self.assertEqual(second["fg_from_stock"], 1)
		self.assertEqual(second["production_qty"], 4)

	def test_item_without_minimum_produces_exact_order(self):
		item, config = self.mto_item("NOMIN", minimum=0, batch=False)
		result = self.order(item, config, 3, "ZZ-NOMIN-1")
		self.assertNotIn("production_qty", result)
		rows = frappe.get_all("URY Stock Reservation", filters={"reservation_group": result["reservation_group"]}, fields=["component_item", "qty"])
		self.assertEqual([(r.component_item, r.qty) for r in rows], [(self.raw, 3)])

	def test_expired_surplus_is_not_used(self):
		item, config = self.mto_item("EXPSUR", minimum=4)
		first = self.order(item, config, 1, "ZZ-EXP-1")
		self.post_production(item, "ZZ-EXP-1", first, 1)
		self.sell(item, "ZZ-EXP-1")
		self.assertEqual(self.usable(item), 3)
		for batch in fx.batches_of(item):
			fx.expire_batch(batch)
		second = self.order(item, config, 2, "ZZ-EXP-2")
		self.assertEqual(second["fg_from_stock"], 0)
		self.assertEqual(second["production_qty"], 4)

	def test_availability_counts_usable_finished_stock(self):
		from ury.ury.api.ury_availability import _fill_made_to_order
		from ury.ury.api.ury_production_context import resolve_production_context

		item, config = self.mto_item("AVAIL", minimum=4)
		first = self.order(item, config, 1, "ZZ-AV-1")
		self.post_production(item, "ZZ-AV-1", first, 1)
		self.sell(item, "ZZ-AV-1")
		ctx = resolve_production_context(item, fx.BRANCH, company=fx.company())
		response = {}
		_fill_made_to_order(response, item, fx.BRANCH, fx.company(), self.dept, self.unit_wh, config=ctx)
		self.assertEqual(response["finished_stock_qty"], 3)


class TestPreProducedMinimumRounding(BatchTestCase):
	def test_in_house_target_rounds_up_and_mto_target_does_not(self):
		from ury.ury.api.ury_production_target_compiler import SOURCING_IN_HOUSE, _TargetGraph

		dept_wh = fx.warehouse("ZZ Batch PP")
		dept = fx.make_department("PP", dept_wh)
		unit = fx.make_unit("PP", dept, dept_wh)
		raw = fx.make_item("PPRAW").name
		item = fx.make_item("GRAVY").name
		bom = fx.make_bom(item, [(raw, 1)])
		fx.make_config(item, "PRE_PRODUCED", bom.name, dept, unit, minimum=10)

		graph = _TargetGraph(branch=fx.BRANCH)
		key = graph.ensure_target(department=dept, item_code=item, bom_no=bom.name, warehouse=dept_wh, sourcing_mode=SOURCING_IN_HOUSE)
		graph.add_edge(parent_key=("plan_row", item), child_key=key, qty=73, parent_item=None, source_type="direct_plan_row")
		self.assertEqual(graph.required_qty(key), 80)
		self.assertEqual(graph.demand_qty(key), 73)

		mto_key = graph.ensure_target(department=dept, item_code=item, bom_no=bom.name, warehouse="Other WH", sourcing_mode=SOURCING_IN_HOUSE, skip_work_order=True)
		graph.add_edge(parent_key=("plan_row", "x"), child_key=mto_key, qty=73, parent_item=None, source_type="direct_plan_row")
		self.assertEqual(graph.required_qty(mto_key), 73)


class TestWorkOrderFollowsProductionPlan(MtoCase):
	"""The Work Order must carry the planned production quantity.

	Regression: with a Minimum Production Qty the Work Order was sized to the
	order, so (a) a rounded Manufacture entry exceeded it and ERPNext refused
	the entry, and (b) an order covered by finished stock still got a Work Order
	that never completed.
	"""

	def kot_qty(self, order_ref, qty):
		from unittest.mock import patch

		item_doc = frappe._dict(parent=f"ZZ-KOT-{order_ref}", reservation_line_key=f"{order_ref}-L1")
		return [
			patch(
				"ury.ury.api.ury_fulfilment_posting_service._kot_item_doc",
				return_value=(item_doc, self._item, qty),
			),
			patch("ury.ury.api.ury_fulfilment_posting_service._kot_order_ref", return_value=order_ref),
		]

	def planned(self, order_ref, qty):
		from ury.ury.api.ury_fulfilment_posting_service import mto_work_order_qty

		patches = self.kot_qty(order_ref, qty)
		for p in patches:
			p.start()
		try:
			return mto_work_order_qty("ZZ-KOT-ITEM")
		finally:
			for p in patches:
				p.stop()

	def work_order(self, item, bom, qty):
		wo = frappe.get_doc(
			{"doctype": "Work Order", "production_item": item, "bom_no": bom, "qty": qty, "company": fx.company(),
			 "fg_warehouse": self.unit_wh, "source_warehouse": self.unit_wh, "skip_transfer": 1, "use_multi_level_bom": 0}
		)
		wo.flags.from_mto_kot = True
		wo.insert(ignore_permissions=True)
		wo.submit()
		return wo

	def post(self, item, bom, wo, order_ref, result, qty):
		from unittest.mock import patch

		rows = frappe.get_all("URY Stock Reservation", filters={"reservation_group": result["reservation_group"]}, fields=["component_item", "qty", "batch_no"])
		payload = {
			"company": fx.company(), "branch": fx.BRANCH, "production_policy": "MADE_TO_ORDER", "item_code": item,
			"fg_item_code": item, "fg_qty": result["production_qty"], "accepted_qty": qty, "fg_warehouse": self.unit_wh,
			"order_ref": order_ref, "components": [{"item_code": r.component_item, "qty": r.qty, "s_warehouse": self.unit_wh, "batch_no": r.batch_no} for r in rows],
		}
		with patch("ury.ury.api.ury_fulfilment_posting_service._resolve_work_order_for_item", return_value=(wo.name, bom)):
			return _submit_stock_entry(frappe._dict(name=f"ZZ-INTENT-{order_ref}"), payload)

	def setUp(self):
		super().setUp()
		self._item, self._config = self.mto_item("WOPLAN", minimum=4)
		self._bom = frappe.db.get_value("URY Item Production Configuration", self._config, "bom")

	def test_work_order_sized_to_order_cannot_take_the_rounded_entry(self):
		"""The failure being fixed: a WO of 3 refuses a Manufacture entry of 4."""
		result = self.order(self._item, self._config, 3, "ZZ-WO-1")
		wo = self.work_order(self._item, self._bom, 3)
		with self.assertRaises(frappe.ValidationError):
			self.post(self._item, self._bom, wo, "ZZ-WO-1", result, 3)

	def test_work_order_follows_rounded_production_and_completes(self):
		result = self.order(self._item, self._config, 3, "ZZ-WO-2")
		qty = self.planned("ZZ-WO-2", 3)
		self.assertEqual(qty, 4)
		wo = self.work_order(self._item, self._bom, qty)
		se = self.post(self._item, self._bom, wo, "ZZ-WO-2", result, 3)
		self.assertTrue(se)
		self.assertEqual(frappe.db.get_value("Work Order", wo.name, ["produced_qty", "status"]), (4, "Completed"))

	def test_no_work_order_when_finished_stock_covers_the_order(self):
		first = self.order(self._item, self._config, 3, "ZZ-WO-3")
		wo = self.work_order(self._item, self._bom, self.planned("ZZ-WO-3", 3))
		self.post(self._item, self._bom, wo, "ZZ-WO-3", first, 3)
		self.sell(self._item, "ZZ-WO-3")
		self.order(self._item, self._config, 1, "ZZ-WO-4")  # 1 left from the batch of 4
		self.assertEqual(self.planned("ZZ-WO-4", 1), 0.0)

	def test_item_without_minimum_keeps_order_quantity(self):
		item, config = self.mto_item("WONOMIN", minimum=0, batch=False)
		self._item = item
		self.order(item, config, 3, "ZZ-WO-5")
		self.assertIsNone(self.planned("ZZ-WO-5", 3))

	def test_kot_item_gets_its_share_of_a_shared_group(self):
		self.order(self._item, self._config, 5, "ZZ-WO-6")  # one group: 5 ordered, 8 produced
		self.assertAlmostEqual(self.planned("ZZ-WO-6", 3), 4.8)
		self.assertAlmostEqual(self.planned("ZZ-WO-6", 2), 3.2)

	def test_billing_gate_accepts_order_covered_by_finished_stock(self):
		"""Without this, an order served from finished stock could never be billed."""
		from unittest.mock import patch

		from ury.ury.api.ury_feature_flags import _covered_by_finished_stock

		first = self.order(self._item, self._config, 3, "ZZ-WO-7")
		wo = self.work_order(self._item, self._bom, self.planned("ZZ-WO-7", 3))
		self.post(self._item, self._bom, wo, "ZZ-WO-7", first, 3)
		self.sell(self._item, "ZZ-WO-7")
		self.order(self._item, self._config, 1, "ZZ-WO-8")
		for order_ref, qty, expected in (("ZZ-WO-8", 1, True), ("ZZ-WO-6", 3, False)):
			patches = self.kot_qty(order_ref, qty)
			for p in patches:
				p.start()
			try:
				self.assertEqual(_covered_by_finished_stock("ZZ-KOT-ITEM"), expected, order_ref)
			finally:
				for p in patches:
					p.stop()


class TestPlanLinkSkipsFinishedPlans(MtoCase):
    """A finished or full Production Plan takes no more Work Orders: the order is
    produced unlinked, with its own Manufacture entry."""

    def plan(self, item, bom, qty, status=None):
        plan = frappe.get_doc(
            {"doctype": "Production Plan", "company": fx.company(), "posting_date": frappe.utils.today(),
             "po_items": [{"item_code": item, "bom_no": bom, "planned_qty": qty, "planned_start_date": frappe.utils.today(),
                           "warehouse": self.unit_wh, "custom_ury_no_work_order": 1}]}
        )
        plan.insert(ignore_permissions=True)
        plan.submit()
        if status:
            frappe.db.set_value("Production Plan", plan.name, "status", status)
        return plan

    def link(self, item, qty):
        from ury.ury.api.ury_mto_work_order_service import _resolve_production_plan_link

        return _resolve_production_plan_link(item, fx.BRANCH, fx.company(), allow_no_work_order_row=True, qty=qty)

    def setUp(self):
        super().setUp()
        self._item, self._config = self.mto_item("PLANLINK", minimum=4)
        self._bom = frappe.db.get_value("URY Item Production Configuration", self._config, "bom")

    def test_open_plan_with_room_is_linked(self):
        plan = self.plan(self._item, self._bom, 10)
        self.assertEqual(self.link(self._item, 4)[0], plan.name)

    def test_completed_plan_is_not_linked(self):
        self.plan(self._item, self._bom, 10, status="Completed")
        self.assertEqual(self.link(self._item, 4), (None, None))

    def test_plan_row_without_room_is_not_linked(self):
        self.plan(self._item, self._bom, 3)
        self.assertEqual(self.link(self._item, 4), (None, None))
        self.assertIsNotNone(self.link(self._item, 3)[0])

    def test_unlinked_work_order_completes_with_its_manufacture_entry(self):
        self.plan(self._item, self._bom, 3, status="Completed")
        result = self.order(self._item, self._config, 3, "ZZ-PL-1")
        qty = result["production_qty"]
        wo = frappe.get_doc(
            {"doctype": "Work Order", "production_item": self._item, "bom_no": self._bom, "qty": qty, "company": fx.company(),
             "fg_warehouse": self.unit_wh, "source_warehouse": self.unit_wh, "skip_transfer": 1, "use_multi_level_bom": 0,
             "production_plan": self.link(self._item, qty)[0]}
        )
        wo.flags.from_mto_kot = True
        wo.insert(ignore_permissions=True)
        wo.submit()
        self.assertIsNone(wo.production_plan)
        from ury.ury.api.ury_fulfilment_posting_service import _hold_produced_for_order, _submit_stock_entry
        from unittest.mock import patch

        rows = frappe.get_all("URY Stock Reservation", filters={"reservation_group": result["reservation_group"]}, fields=["component_item", "qty", "batch_no"])
        payload = {"company": fx.company(), "branch": fx.BRANCH, "production_policy": "MADE_TO_ORDER", "item_code": self._item,
                   "fg_item_code": self._item, "fg_qty": qty, "accepted_qty": 3, "fg_warehouse": self.unit_wh, "order_ref": "ZZ-PL-1",
                   "components": [{"item_code": r.component_item, "qty": r.qty, "s_warehouse": self.unit_wh, "batch_no": r.batch_no} for r in rows]}
        with patch("ury.ury.api.ury_fulfilment_posting_service._resolve_work_order_for_item", return_value=(wo.name, self._bom)):
            self.assertTrue(_submit_stock_entry(frappe._dict(name="ZZ-INTENT-PL"), payload))
        self.assertEqual(frappe.db.get_value("Work Order", wo.name, "status"), "Completed")
