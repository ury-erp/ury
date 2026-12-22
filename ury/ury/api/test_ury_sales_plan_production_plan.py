# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from unittest.mock import call, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api.ury_sales_plan_production_plan import (
	create_department_production_plans,
	create_or_get_department_production_plans,
	get_department_production_plan,
	get_live_production_plans,
	get_production_plan_states,
	open_department_production_plan,
)

MOD = "ury.ury.api.ury_sales_plan_production_plan"


class _FakeSalesPlanDoc(dict):
	def __init__(self, **kwargs):
		super().__init__(**kwargs)
		self.name = kwargs.get("name", "SP-0001")
		self.docstatus = kwargs.get("docstatus", 1)

	def set(self, key, value):
		self[key] = value


def _target(department, item_code, warehouse, required_qty=10, bom_no="BOM-1", stock_uom="Nos"):
	return {
		"item_code": item_code,
		"bom_no": bom_no,
		"required_qty": required_qty,
		"stock_uom": stock_uom,
		"department": department,
		"warehouse": warehouse,
		"sourcing_mode": "IN_HOUSE",
		"component_vector": [],
		"depends_on": [],
		"sources": [],
	}


DEPARTMENTS_TWO = {
	"Main Kitchen": {
		"department": "Main Kitchen",
		"warehouse": "Main Kitchen - WH",
		"targets": [_target("Main Kitchen", "BIRYANI-BASE", "Main Kitchen - WH")],
		"external_receipt_targets": [],
	},
	"Bakery": {
		"department": "Bakery",
		"warehouse": "Bakery - WH",
		"targets": [_target("Bakery", "BREAD-DOUGH", "Bakery - WH")],
		"external_receipt_targets": [],
	},
}


def _sales_plan_doc(**overrides):
	defaults = dict(
		name="SP-0001",
		status="Locked for Production",
		branch="Branch A",
		company="URY Co",
		plan_date="2026-09-21",
		approval_snapshot="{}",
		approval_snapshot_hash="hash-1",
	)
	defaults.update(overrides)
	return _FakeSalesPlanDoc(**defaults)


class TestCreateOrGetDepartmentProductionPlans(FrappeTestCase):
	"""Material Request generation (``_generate_material_requests``) is
	patched out in every test here whose subject is plan creation itself --
	it now runs for real at the end of ``create_or_get_department_production_plans``
	(see that function and its module docstring), and these are mocked unit
	tests that never set up fake Material Request machinery. Generation is
	exercised on its own in ``test_ury_production_plan_material_request.py``
	/ ``test_ury_production_transfer.py``, and against real records in
	``test_ury_production_plan_integration.py``."""

	def setUp(self):
		# Stock measurement and block lookups hit the database; these tests
		# are about plan creation only, with no blocks configured.
		for target, value in (
			(f"{MOD}.measure_offsets", {}),
			(f"{MOD}.frozen_offsets", {}),
			(f"{MOD}.get_department_blocks", []),
		):
			patcher = patch(target, return_value=value)
			patcher.start()
			self.addCleanup(patcher.stop)

	@patch(f"{MOD}._generate_material_requests", return_value={"purchases": [], "transfers": [], "errors": []})
	@patch(f"{MOD}.frappe.get_doc")
	@patch(f"{MOD}.compile_production_targets", return_value=(DEPARTMENTS_TWO, []))
	@patch(f"{MOD}.frappe.get_all", return_value=[])
	@patch(f"{MOD}.frappe.db.get_value", return_value="SP-0001")
	def test_creates_one_plan_per_department(self, mock_lock, mock_get_all, mock_compile, mock_get_doc, mock_generate_mr):
		created_docs = []

		def _make_doc(plan_dict):
			doc = frappe._dict(dict(plan_dict))
			doc.name = f"MFG-PP-{plan_dict['custom_ury_department']}"
			doc.insert = lambda: None
			doc.submit = lambda: None
			created_docs.append(doc)
			return doc

		mock_get_doc.side_effect = _make_doc

		doc = _sales_plan_doc()
		result = create_or_get_department_production_plans(doc, submit=False)

		self.assertEqual(result["sales_plan"], "SP-0001")
		departments_created = {row["department"] for row in result["production_plans"]}
		self.assertEqual(departments_created, {"Main Kitchen", "Bakery"})
		self.assertTrue(all(row["created"] for row in result["production_plans"]))
		self.assertEqual(len(created_docs), 2)

		# Row lock is taken before anything else.
		mock_lock.assert_called_once_with("URY Sales Plan", "SP-0001", "name", for_update=True)

		# Draft plans (submit=False) defer Material Request generation to their
		# own submit (on_submit_generate_material_requests), so nothing runs here.
		mock_generate_mr.assert_not_called()
		self.assertTrue(all(row["docstatus"] == 0 for row in result["production_plans"]))
		self.assertEqual(result["material_requests"], {"purchases": [], "transfers": [], "errors": []})

	@patch(f"{MOD}._generate_material_requests", return_value={"purchases": [], "transfers": [], "errors": []})
	@patch(f"{MOD}.frappe.get_doc")
	@patch(f"{MOD}.compile_production_targets", return_value=(DEPARTMENTS_TWO, []))
	@patch(f"{MOD}.frappe.get_all", return_value=[])
	@patch(f"{MOD}.frappe.db.get_value", return_value="SP-0001")
	def test_submitted_plans_generate_material_requests_once(self, mock_lock, mock_get_all, mock_compile, mock_get_doc, mock_generate_mr):
		def _make_doc(plan_dict):
			doc = frappe._dict(dict(plan_dict))
			doc.name = f"MFG-PP-{plan_dict['custom_ury_department']}"
			doc.flags = frappe._dict()
			doc.insert = lambda: None
			doc.submit = lambda: None
			return doc

		mock_get_doc.side_effect = _make_doc

		result = create_or_get_department_production_plans(_sales_plan_doc(), submit=True)

		# Generation runs once over the whole batch, and its return value is
		# surfaced on the response.
		mock_generate_mr.assert_called_once_with("SP-0001", result["production_plans"])
		self.assertTrue(all(row["docstatus"] == 1 for row in result["production_plans"]))
		self.assertEqual(result["material_requests"], {"purchases": [], "transfers": [], "errors": []})

	@patch(f"{MOD}._generate_material_requests", return_value={"purchases": [], "transfers": [], "errors": []})
	@patch(f"{MOD}.frappe.get_doc")
	@patch(f"{MOD}.compile_production_targets", return_value=(DEPARTMENTS_TWO, []))
	@patch(f"{MOD}.frappe.db.get_value", return_value="SP-0001")
	def test_idempotent_skips_department_with_matching_hash(self, mock_lock, mock_compile, mock_get_doc, mock_generate_mr):
		# Main Kitchen already has a live plan at the current hash; Bakery does not.
		with patch(
			f"{MOD}.frappe.get_all",
			return_value=[
				{
					"name": "MFG-PP-EXISTING",
					"docstatus": 1,
					"custom_ury_department": "Main Kitchen",
					"custom_ury_snapshot_hash": "hash-1",
					"custom_ury_production_state": "Ready for Production",
				}
			],
		):
			doc = _sales_plan_doc(approval_snapshot_hash="hash-1")
			result = create_or_get_department_production_plans(doc, submit=False)

		by_department = {row["department"]: row for row in result["production_plans"]}
		self.assertFalse(by_department["Main Kitchen"]["created"])
		self.assertEqual(by_department["Main Kitchen"]["production_plan"], "MFG-PP-EXISTING")
		self.assertTrue(by_department["Bakery"]["created"])
		# Only the genuinely new department plan is ever inserted.
		mock_get_doc.assert_called_once()

	@patch(f"{MOD}.frappe.get_all", return_value=[])
	@patch(f"{MOD}.frappe.db.get_value", return_value="SP-0001")
	def test_throws_without_frozen_snapshot(self, mock_lock, mock_get_all):
		doc = _sales_plan_doc(approval_snapshot=None)
		with self.assertRaises(frappe.ValidationError):
			create_or_get_department_production_plans(doc, submit=False)

	@patch(f"{MOD}._generate_material_requests", return_value={"purchases": [], "transfers": [], "errors": []})
	@patch(f"{MOD}.frappe.get_doc")
	@patch(
		f"{MOD}.compile_production_targets",
		return_value=(
			{
				"Main Kitchen": {
					"department": "Main Kitchen",
					"warehouse": "Main Kitchen - WH",
					"targets": [],
					"external_receipt_targets": [],
				}
			},
			[],
		),
	)
	@patch(f"{MOD}.frappe.get_all", return_value=[])
	@patch(f"{MOD}.frappe.db.get_value", return_value="SP-0001")
	def test_empty_department_produces_no_plan(self, mock_lock, mock_get_all, mock_compile, mock_get_doc, mock_generate_mr):
		doc = _sales_plan_doc()
		result = create_or_get_department_production_plans(doc, submit=False)
		self.assertEqual(result["production_plans"], [])
		mock_get_doc.assert_not_called()
		# Nothing submitted, so no Material Request generation.
		mock_generate_mr.assert_not_called()

	@patch(f"{MOD}._generate_material_requests", return_value={"purchases": [], "transfers": [], "errors": []})
	@patch(f"{MOD}.frappe.get_doc")
	@patch(f"{MOD}.compile_production_targets", return_value=(DEPARTMENTS_TWO, []))
	@patch(f"{MOD}.frappe.get_all", return_value=[])
	@patch(f"{MOD}.frappe.db.get_value", return_value="SP-0001")
	def test_include_exploded_items_survives_onto_po_items(self, mock_lock, mock_get_all, mock_compile, mock_get_doc, mock_generate_mr):
		"""D2 / the wiring point Agent 2 flagged: include_exploded_items must
		reach every Production Plan Item row, or ERPNext silently explodes
		pre-produced sub-assemblies into raw materials."""
		captured = {}

		def _make_doc(plan_dict):
			captured.setdefault(plan_dict["custom_ury_department"], plan_dict)
			doc = frappe._dict(dict(plan_dict))
			doc.name = f"MFG-PP-{plan_dict['custom_ury_department']}"
			doc.insert = lambda: None
			doc.submit = lambda: None
			return doc

		mock_get_doc.side_effect = _make_doc

		doc = _sales_plan_doc()
		create_or_get_department_production_plans(doc, submit=False)

		for plan_dict in captured.values():
			self.assertTrue(plan_dict["po_items"], "expected at least one po_items row")
			for row in plan_dict["po_items"]:
				self.assertEqual(row["include_exploded_items"], 0)

	@patch(f"{MOD}._generate_material_requests", return_value={"purchases": [], "transfers": [], "errors": []})
	@patch(f"{MOD}.frappe.get_doc")
	@patch(f"{MOD}.compile_production_targets", return_value=(DEPARTMENTS_TWO, []))
	@patch(f"{MOD}.frappe.get_all", return_value=[])
	@patch(f"{MOD}.frappe.db.get_value", return_value="SP-0001")
	def test_submit_true_submits_every_created_plan(self, mock_lock, mock_get_all, mock_compile, mock_get_doc, mock_generate_mr):
		docs = []

		def _make_doc(plan_dict):
			doc = frappe._dict(dict(plan_dict))
			doc.name = f"MFG-PP-{plan_dict['custom_ury_department']}"
			doc.flags = frappe._dict()
			doc.insert = lambda: None
			doc.submit = lambda d=doc: docs.append(d)
			return doc

		mock_get_doc.side_effect = _make_doc

		doc = _sales_plan_doc()
		create_or_get_department_production_plans(doc, submit=True)
		self.assertEqual(len(docs), 2)
		# The on_submit hook must not generate per plan; the batch call does.
		self.assertTrue(all(d.flags.ury_defer_material_requests for d in docs))

	@patch(f"{MOD}._generate_material_requests", return_value={"purchases": [], "transfers": [], "errors": []})
	@patch(f"{MOD}.frappe.get_doc")
	@patch(f"{MOD}.compile_production_targets", return_value=(DEPARTMENTS_TWO, []))
	@patch(f"{MOD}.frappe.get_all", return_value=[])
	@patch(f"{MOD}.frappe.db.get_value", return_value="SP-0001")
	def test_never_writes_deprecated_sales_plan_link_field(self, mock_lock, mock_get_all, mock_compile, mock_get_doc, mock_generate_mr):
		"""D11: URY Sales Plan.custom_ury_production_plan is no longer written."""
		mock_get_doc.side_effect = lambda plan_dict: frappe._dict(
			dict(plan_dict, name="MFG-PP-1", insert=lambda: None, submit=lambda: None)
		)
		doc = _sales_plan_doc()
		create_or_get_department_production_plans(doc, submit=False)
		self.assertNotIn("custom_ury_production_plan", doc)


class TestGetLiveProductionPlans(FrappeTestCase):
	@patch(f"{MOD}.frappe.get_all", return_value=[{"name": "MFG-PP-1", "docstatus": 1}])
	def test_get_live_production_plans(self, mock_get_all):
		rows = get_live_production_plans("SP-0001")
		self.assertEqual(rows[0]["name"], "MFG-PP-1")

	@patch(f"{MOD}.frappe.get_all", return_value=[{"name": "MFG-PP-1", "docstatus": 0}])
	def test_get_department_production_plan(self, mock_get_all):
		row = get_department_production_plan("SP-0001", "Main Kitchen")
		self.assertEqual(row["name"], "MFG-PP-1")

	@patch(f"{MOD}.frappe.get_all", return_value=[])
	def test_get_department_production_plan_none(self, mock_get_all):
		self.assertIsNone(get_department_production_plan("SP-0001", "Bakery"))


class TestGetProductionPlanStates(FrappeTestCase):
	@patch(f"{MOD}.frappe.has_permission", return_value=True)
	@patch(f"{MOD}.frappe.get_doc")
	@patch(f"{MOD}.get_live_production_plans", return_value=[])
	def test_ineligible_status(self, mock_live, mock_get_doc, mock_perm):
		mock_get_doc.return_value = _FakeSalesPlanDoc(status="Approved")
		state = get_production_plan_states("SP-0001")
		self.assertFalse(state["eligible"])
		self.assertEqual(state["production_plans"], [])

	@patch(f"{MOD}.frappe.has_permission", return_value=True)
	@patch(f"{MOD}.frappe.get_doc")
	@patch(
		f"{MOD}.get_live_production_plans",
		return_value=[
			{
				"name": "MFG-PP-1",
				"docstatus": 1,
				"custom_ury_department": "Main Kitchen",
				"custom_ury_snapshot_hash": "old",
				"custom_ury_production_state": "Ready for Production",
			}
		],
	)
	def test_stale_when_hash_mismatch(self, mock_live, mock_get_doc, mock_perm):
		mock_get_doc.return_value = _FakeSalesPlanDoc(
			status="Locked for Production", approval_snapshot_hash="new"
		)
		state = get_production_plan_states("SP-0001")
		self.assertTrue(state["eligible"])
		self.assertEqual(state["production_plans"][0]["link_state"], "stale")

	@patch(f"{MOD}.frappe.has_permission", return_value=True)
	@patch(f"{MOD}.frappe.get_doc")
	@patch(
		f"{MOD}.get_live_production_plans",
		return_value=[
			{
				"name": "MFG-PP-1",
				"docstatus": 1,
				"custom_ury_department": "Main Kitchen",
				"custom_ury_snapshot_hash": "same",
				"custom_ury_production_state": "Ready for Production",
			}
		],
	)
	def test_live_when_hash_matches(self, mock_live, mock_get_doc, mock_perm):
		mock_get_doc.return_value = _FakeSalesPlanDoc(
			status="Locked for Production", approval_snapshot_hash="same"
		)
		state = get_production_plan_states("SP-0001")
		self.assertEqual(state["production_plans"][0]["link_state"], "live")


class TestCreateDepartmentProductionPlans(FrappeTestCase):
	@patch(f"{MOD}.frappe.has_permission", return_value=True)
	@patch(f"{MOD}.frappe.get_doc")
	def test_not_locked_throws(self, mock_get_doc, mock_perm):
		mock_get_doc.return_value = _FakeSalesPlanDoc(status="Approved")
		with self.assertRaises(frappe.ValidationError):
			create_department_production_plans("SP-0001")

	@patch(f"{MOD}.create_or_get_department_production_plans", return_value={"sales_plan": "SP-0001", "production_plans": [], "blockers": []})
	@patch(f"{MOD}.frappe.has_permission", return_value=True)
	@patch(f"{MOD}.frappe.get_doc")
	def test_locked_delegates_and_creates_drafts(self, mock_get_doc, mock_perm, mock_create):
		"""Manual creation leaves plans in Draft so quantities can be edited
		(Chef UI, track sa-chef-ui-production-queue D6)."""
		mock_get_doc.return_value = _FakeSalesPlanDoc(status="Locked for Production")
		create_department_production_plans("SP-0001")
		mock_create.assert_called_once()
		self.assertEqual(mock_create.call_args.kwargs.get("submit"), False)


class TestOpenDepartmentProductionPlan(FrappeTestCase):
	@patch(f"{MOD}.frappe.has_permission", return_value=True)
	@patch(f"{MOD}.get_department_production_plan", return_value=None)
	def test_throws_when_missing(self, mock_get, mock_perm):
		with self.assertRaises(frappe.ValidationError):
			open_department_production_plan("SP-0001", "Main Kitchen")

	@patch(f"{MOD}.frappe.has_permission", return_value=True)
	@patch(f"{MOD}.get_department_production_plan", return_value={"name": "MFG-PP-1", "docstatus": 1})
	def test_returns_existing(self, mock_get, mock_perm):
		result = open_department_production_plan("SP-0001", "Main Kitchen")
		self.assertEqual(result, {"name": "MFG-PP-1", "docstatus": 1, "department": "Main Kitchen"})


class TestCreationNetsSubAssemblies(FrappeTestCase):
	"""A sub-assembly row is its parents' demand minus the stock already in the
	department warehouse; a fully covered one gets no row (ERPNext needs > 0)."""

	def _bucket(self):
		nested = [{"parent_item": "BIRYANI", "required_qty": 8.0, "source_type": "nested_dependency"}]
		direct = [{"parent_item": None, "required_qty": 10.0, "source_type": "direct_plan_row"}]
		return {
			"warehouse": "Kitchen - WH",
			"targets": [
				{
					"item_code": "BASE", "bom_no": "BOM-BASE", "required_qty": 8.0, "stock_uom": "Kg",
					"warehouse": "Kitchen - WH", "department": "Kitchen", "sources": nested,
					"component_vector": [], "raw_material_vector": [],
				},
				{
					"item_code": "BIRYANI", "bom_no": "BOM-BIRYANI", "required_qty": 10.0, "stock_uom": "Nos",
					"warehouse": "Kitchen - WH", "department": "Kitchen", "sources": direct,
					"component_vector": [{"item_code": "BASE", "required_qty": 8.0}], "raw_material_vector": [],
				},
			],
		}

	def _rows(self, stock):
		from ury.ury.api.ury_sales_plan_production_plan import _build_department_plan_dict

		with patch(f"{MOD}.get_warehouse_stock", return_value=stock):
			plan = _build_department_plan_dict(_sales_plan_doc(), "Kitchen", self._bucket(), "hash-1")
		return {row["item_code"]: row["planned_qty"] for row in plan["po_items"]}

	def test_sub_assembly_is_demand_minus_stock(self):
		self.assertEqual(self._rows({"BASE": 3.0}), {"BASE": 5.0, "BIRYANI": 10.0})

	def test_no_stock_keeps_the_full_demand(self):
		self.assertEqual(self._rows({}), {"BASE": 8.0, "BIRYANI": 10.0})

	def test_fully_covered_sub_assembly_gets_no_row(self):
		self.assertEqual(self._rows({"BASE": 40.0}), {"BIRYANI": 10.0})


class TestGenerateMaterialRequestsOrchestration(FrappeTestCase):
	"""``_generate_material_requests`` ordering per Purchase Request Warehouse
	mode, and queuing of the supplier-wise Purchase Order job."""

	SETTINGS = "ury.ury.api.ury_production_settings"
	PURCHASE = "ury.ury.api.ury_production_plan_material_request.generate_purchase_material_request_for_sales_plan"
	TRANSFER = "ury.ury.api.ury_production_transfer.generate_transfer_material_request_for_production_plan"
	ENQUEUE = "ury.ury.api.ury_supplier_purchase_order.enqueue_supplier_purchase_orders"
	RESULTS = [{"department": "Main Kitchen", "production_plan": "PP-1"}]

	def _run(self, mode, po_enabled):
		from ury.ury.api.ury_sales_plan_production_plan import _generate_material_requests

		order = []
		with patch(f"{self.SETTINGS}.purchase_request_warehouse_mode", return_value=mode), patch(
			f"{self.SETTINGS}.auto_supplier_wise_purchase_order_enabled", return_value=po_enabled
		), patch(
			self.PURCHASE,
			side_effect=lambda sp: order.append("purchase") or {"material_requests": [{"material_request": "MR-P"}]},
		), patch(
			self.TRANSFER, side_effect=lambda pp: order.append("transfer") or {"material_request": "MR-T"}
		), patch(self.ENQUEUE, return_value=True) as enqueue:
			result = _generate_material_requests("SP-0001", self.RESULTS)
		return order, result, enqueue

	def test_store_mode_keeps_transfer_then_purchase(self):
		order, result, enqueue = self._run("Store", po_enabled=False)
		self.assertEqual(order, ["transfer", "purchase"])
		self.assertNotIn("purchase_orders_queued", result)
		enqueue.assert_not_called()

	def test_department_mode_runs_purchase_before_transfer(self):
		order, result, _ = self._run("Department", po_enabled=False)
		self.assertEqual(order, ["purchase", "transfer"])
		self.assertEqual(result["purchases"], [{"material_request": "MR-P"}])
		self.assertEqual(result["transfers"], [{"department": "Main Kitchen", "material_request": "MR-T"}])

	def test_enabled_setting_queues_supplier_purchase_order_job(self):
		_, result, enqueue = self._run("Store", po_enabled=True)
		enqueue.assert_called_once_with("SP-0001")
		self.assertTrue(result["purchase_orders_queued"])
