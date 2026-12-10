"""Made-to-Order exact-quantity production, Production Plan links for MTO Work
Orders, and Pre-Produced target rounding. Batch rules apply to PRE_PRODUCED
only. Real records, rolled back.
"""

import frappe

from ury.ury.api.test_ury_batch_service import BatchTestCase
from ury.ury.api.ury_fulfilment_posting_service import _submit_stock_entry
from ury.ury.api.ury_reservation_service import create_reservation
from ury.ury.tests import batch_fixtures as fx


class MtoCase(BatchTestCase):
	def setUp(self):
		super().setUp()
		self.unit_wh = fx.warehouse("ZZ Batch MTO Unit")
		self.dept = fx.make_department("MTO", self.unit_wh)
		self.unit = fx.make_unit("MTO", self.dept, self.unit_wh)
		self.raw = fx.make_item("MRAW").name
		fx.receive(self.raw, 200, self.unit_wh)

	def mto_item(self, code, minimum, batch=True, **extra):
		item = fx.make_item(code, batch=batch, expiry=batch, shelf_life=2 if batch else 0).name
		bom = fx.make_bom(item, [(self.raw, 1)])
		config = fx.make_config(item, "MADE_TO_ORDER", bom.name, self.dept, self.unit, minimum=minimum, **extra)
		return item, config.name

	def order(self, item, config, qty, order_ref):
		return create_reservation(
			item_code=item, qty=qty, warehouse=self.unit_wh, branch=fx.BRANCH, company=fx.company(),
			order_ref=order_ref, policy="MADE_TO_ORDER",
			frozen_context={"availability_mode": "Stock Available", "production_configuration": config,
							"reservation_line_key": f"{order_ref}-L1"},
		)


class TestMtoExactOrderQuantity(MtoCase):
	def test_mto_produces_exact_order_quantity(self):
		"""A minimum and batch size do not change a MADE_TO_ORDER item's quantity."""
		item, config = self.mto_item("MTOEXACT", minimum=4, batch_size=4)
		result = self.order(item, config, 3, "ZZ-EXACT-1")
		self.assertNotIn("production_qty", result)
		rows = frappe.get_all(
			"URY Stock Reservation", filters={"reservation_group": result["reservation_group"]},
			fields=["component_item", "qty"],
		)
		self.assertEqual([(r.component_item, r.qty) for r in rows], [(self.raw, 3)])
		self.assertEqual(self.work_order_qty(item, config, 3), 3)

	def work_order_qty(self, item, config, kot_qty):
		"""Qty of the Work Order that create_work_orders_for_kot gives a KOT line."""
		from unittest.mock import patch

		from ury.ury.api.test_ury_mto_work_order_service import (
			_context,
			_kot_item_row,
			_make_kot_doc,
			_new_doc_recorder,
		)
		from ury.ury.api.ury_mto_work_order_service import create_work_orders_for_kot

		module = "ury.ury.api.ury_mto_work_order_service"
		bom = frappe.db.get_value("URY Item Production Configuration", config, "bom")
		kot = _make_kot_doc(rows=[_kot_item_row("row-exact", item, quantity=kot_qty)])
		get_doc_side_effect, created = _new_doc_recorder()

		def _get_doc(doctype_or_dict, name=None):
			if isinstance(doctype_or_dict, dict):
				return get_doc_side_effect(doctype_or_dict)
			return kot

		with patch(f"{module}.frappe.db.exists", return_value=True), patch(
			f"{module}.frappe.get_doc", side_effect=_get_doc
		), patch(f"{module}.frappe.get_meta") as mock_get_meta, patch(
			f"{module}.resolve_production_context", return_value=_context(bom=bom)
		), patch(
			f"{module}.frappe.db.get_value", return_value=bom
		), patch(f"{module}.frappe.db.set_value"), patch(f"{module}.frappe.db.savepoint"):
			mock_get_meta.return_value.has_field.return_value = True
			create_work_orders_for_kot("KOT-1")
		self.assertEqual(len(created), 1)
		return created[0]["qty"]


class TestPreProducedBatchRounding(BatchTestCase):
	def test_in_house_target_rounds_up_and_mto_target_does_not(self):
		from ury.ury.api.ury_production_target_compiler import SOURCING_IN_HOUSE, _TargetGraph

		dept_wh = fx.warehouse("ZZ Batch PP")
		dept = fx.make_department("PP", dept_wh)
		unit = fx.make_unit("PP", dept, dept_wh)
		raw = fx.make_item("PPRAW").name
		item = fx.make_item("GRAVY").name
		bom = fx.make_bom(item, [(raw, 1)])
		fx.make_config(item, "PRE_PRODUCED", bom.name, dept, unit, batch_size=10)

		graph = _TargetGraph(branch=fx.BRANCH)
		key = graph.ensure_target(department=dept, item_code=item, bom_no=bom.name, warehouse=dept_wh, sourcing_mode=SOURCING_IN_HOUSE)
		graph.add_edge(parent_key=("plan_row", item), child_key=key, qty=73, parent_item=None, source_type="direct_plan_row")
		self.assertEqual(graph.required_qty(key), 80)
		self.assertEqual(graph.demand_qty(key), 73)

		mto_key = graph.ensure_target(department=dept, item_code=item, bom_no=bom.name, warehouse="Other WH", sourcing_mode=SOURCING_IN_HOUSE, skip_work_order=True)
		graph.add_edge(parent_key=("plan_row", "x"), child_key=mto_key, qty=73, parent_item=None, source_type="direct_plan_row")
		self.assertEqual(graph.required_qty(mto_key), 73)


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
        from unittest.mock import patch

        self.plan(self._item, self._bom, 3, status="Completed")
        result = self.order(self._item, self._config, 3, "ZZ-PL-1")
        wo = frappe.get_doc(
            {"doctype": "Work Order", "production_item": self._item, "bom_no": self._bom, "qty": 3, "company": fx.company(),
             "fg_warehouse": self.unit_wh, "source_warehouse": self.unit_wh, "skip_transfer": 1, "use_multi_level_bom": 0,
             "production_plan": self.link(self._item, 3)[0]}
        )
        wo.flags.from_mto_kot = True
        wo.insert(ignore_permissions=True)
        wo.submit()
        self.assertIsNone(wo.production_plan)

        rows = frappe.get_all("URY Stock Reservation", filters={"reservation_group": result["reservation_group"]}, fields=["component_item", "qty", "batch_no"])
        payload = {"company": fx.company(), "branch": fx.BRANCH, "production_policy": "MADE_TO_ORDER", "item_code": self._item,
                   "fg_item_code": self._item, "fg_qty": 3, "accepted_qty": 3, "fg_warehouse": self.unit_wh, "order_ref": "ZZ-PL-1",
                   "components": [{"item_code": r.component_item, "qty": r.qty, "s_warehouse": self.unit_wh, "batch_no": r.batch_no} for r in rows]}
        with patch("ury.ury.api.ury_fulfilment_posting_service._resolve_work_order_for_item", return_value=(wo.name, self._bom)):
            self.assertTrue(_submit_stock_entry(frappe._dict(name="ZZ-INTENT-PL"), payload))
        self.assertEqual(frappe.db.get_value("Work Order", wo.name, "status"), "Completed")
