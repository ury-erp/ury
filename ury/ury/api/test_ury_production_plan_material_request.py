# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Unit tests for per-Production-Plan Purchase Material Requests.

Same mocking style as ``test_ury_sales_plan_production_plan.py``:
``FrappeTestCase`` for the test-runner site context, with every frappe call
patched rather than requiring real Sales Plan / Production Plan / Material
Request fixtures.
"""

from contextlib import nullcontext
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api import ury_production_plan_material_request as mr_module
from ury.ury.api.ury_production_plan_material_request import (
	_allocate_purchase_requirement,
	_apply_purchase_uom,
	_distribute_packets,
	_purchase_uom_config,
	_to_purchase_qty,
	generate_purchase_material_request_for_sales_plan,
)

MOD = "ury.ury.api.ury_production_plan_material_request"


def _readiness_row(item_code, department, department_shortage, store_shortage,
                    department_warehouse="DEPT-WH", stock_uom="Kg"):
	return {
		"item_code": item_code,
		"department": department,
		"department_warehouse": department_warehouse,
		"stock_uom": stock_uom,
		"required_qty": department_shortage,
		"department_available": 0.0,
		"department_shortage": department_shortage,
		"store_available": 0.0,
		"store_shortage": store_shortage,
	}


def _bin_fake(bin_qty_by_key):
	def _fake_get_value(doctype, filters, fieldname=None):
		return bin_qty_by_key.get((filters.get("item_code"), filters.get("warehouse")), 0.0)

	return _fake_get_value


def _single_department(department="Main Kitchen", warehouse="Main Kitchen - WH", required_qty=20.0):
	return {
		department: {
			"department": department,
			"warehouse": warehouse,
			"targets": [
				{
					"item_code": "X",
					"stock_uom": "Kg",
					"component_vector": [{"item_code": "RICE", "required_qty": required_qty, "stock_uom": "Kg"}],
					"raw_material_vector": [{"item_code": "RICE", "required_qty": required_qty, "stock_uom": "Kg"}],
				}
			],
			"external_receipt_targets": [],
		}
	}


class _FakeChildRow:
	_counter = 0

	def __init__(self, fields):
		self.fields = fields
		_FakeChildRow._counter += 1
		self.name = f"mri-row-{_FakeChildRow._counter:04d}"


class _FakeProductionPlanDoc:
	def __init__(self, name):
		self.name = name
		self.flags = frappe._dict()
		self.mr_items = []
		self.saved = False

	def append(self, tablefield, fields):
		assert tablefield == "mr_items"
		row = _FakeChildRow(fields)
		self.mr_items.append(row)
		return row

	def save(self, ignore_permissions=False):
		self.saved = True


class _FakeMaterialRequestDoc:
	_created = []

	def __init__(self, fields):
		self.fields = fields
		self.name = f"MAT-MR-{len(_FakeMaterialRequestDoc._created) + 1:04d}"
		self.inserted = False
		self.submitted = False
		_FakeMaterialRequestDoc._created.append(self)

	def insert(self, ignore_permissions=False):
		self.inserted = True

	def submit(self):
		self.submitted = True


class TestAllocatePurchaseRequirement(FrappeTestCase):
	"""Pure allocation math -- no frappe calls at all."""

	def test_zero_requirement_after_outstanding_allocates_nothing(self):
		rows = [_readiness_row("RICE", "Main Kitchen", department_shortage=10.0, store_shortage=5.0)]
		self.assertEqual(_allocate_purchase_requirement(rows, outstanding_qty=5.0), [])

	def test_over_covered_by_outstanding_allocates_nothing(self):
		rows = [_readiness_row("RICE", "Main Kitchen", department_shortage=10.0, store_shortage=5.0)]
		self.assertEqual(_allocate_purchase_requirement(rows, outstanding_qty=50.0), [])

	def test_single_department_gets_full_requirement(self):
		rows = [_readiness_row("RICE", "Main Kitchen", department_shortage=10.0, store_shortage=5.0)]
		allocations = _allocate_purchase_requirement(rows, outstanding_qty=0.0)
		self.assertEqual(len(allocations), 1)
		self.assertEqual(allocations[0]["department"], "Main Kitchen")
		self.assertEqual(allocations[0]["qty"], 5.0)

	def test_two_departments_split_proportionally_and_sum_exactly(self):
		# Main Kitchen contributed 15 of the 20 total department_shortage,
		# Tandoor contributed 5. Store shortage (shared) is 12.
		rows = [
			_readiness_row("RICE", "Main Kitchen", department_shortage=15.0, store_shortage=12.0),
			_readiness_row("RICE", "Tandoor", department_shortage=5.0, store_shortage=12.0),
		]
		allocations = _allocate_purchase_requirement(rows, outstanding_qty=0.0)
		self.assertEqual(len(allocations), 2)
		total = sum(a["qty"] for a in allocations)
		self.assertEqual(total, 12.0)
		by_department = {a["department"]: a["qty"] for a in allocations}
		self.assertAlmostEqual(by_department["Main Kitchen"], 9.0)
		self.assertAlmostEqual(by_department["Tandoor"], 3.0)


class TestGeneratePurchaseMaterialRequest(FrappeTestCase):
	def setUp(self):
		_FakeMaterialRequestDoc._created = []
		_FakeChildRow._counter = 0
		self.plan_docs = {}

	def _run(self, departments, plan_by_department, outstanding_by_item=None, store_warehouse="Store WH - U",
			 mode="Store", store_first=True, outstanding_by_plan_item=None, bin_qty=None, uom_config=None,
			 buffer_pcts=None):
		outstanding_by_item = outstanding_by_item or {}
		outstanding_by_plan_item = outstanding_by_plan_item or {}
		# Store mode by default, so existing tests never read the site setting.
		bin_patch = (
			patch("ury.ury.api.ury_production_readiness.frappe.db.get_value", side_effect=_bin_fake(bin_qty))
			if bin_qty is not None
			else nullcontext()
		)

		def fake_get_doc(doctype, name=None):
			if doctype == "URY Sales Plan":
				return frappe._dict(
					name=name,
					branch="Branch A",
					company="URY Co",
					approval_snapshot="{}",
					approval_snapshot_hash="hash-1",
				)
			if doctype == "Production Plan":
				return self.plan_docs.setdefault(name, _FakeProductionPlanDoc(name))
			raise AssertionError(f"Unexpected frappe.get_doc(doctype) call: {doctype}")

		def fake_get_doc_dispatch(*args):
			if len(args) == 1 and isinstance(args[0], dict):
				return _FakeMaterialRequestDoc(args[0])
			return fake_get_doc(*args)

		live_plans = [
			{"name": row["name"], mr_module.PP_DEPARTMENT_FIELD: department}
			for department, row in plan_by_department.items()
		]

		with patch(f"{MOD}.frappe.has_permission", return_value=True), \
				patch(f"{MOD}.frappe.get_doc", side_effect=fake_get_doc_dispatch), \
				patch(f"{MOD}.compile_production_targets", return_value=(departments, [])), \
				patch(f"{MOD}.get_live_production_plans", return_value=live_plans), \
				patch(f"{MOD}.get_store_warehouse", return_value=store_warehouse), \
				patch(f"{MOD}.purchase_request_warehouse_mode", return_value=mode), \
				patch(f"{MOD}.use_store_stock_before_purchase", return_value=store_first), \
				patch(f"{MOD}._existing_purchase_qty_by_item", return_value=outstanding_by_item), \
				patch(f"{MOD}._existing_purchase_qty_by_plan_item", return_value=outstanding_by_plan_item), \
				patch(f"{MOD}._purchase_uom_config", return_value=uom_config or STOCK_CONFIG), \
				patch(f"{MOD}.get_item_buffer_percents", return_value=buffer_pcts or {}), \
				bin_patch:
			return generate_purchase_material_request_for_sales_plan("SP-0001")

	def test_department_stock_reduces_requirement_end_to_end(self):
		departments = {
			"Main Kitchen": {
				"department": "Main Kitchen",
				"warehouse": "Main Kitchen - WH",
				"targets": [
					{
						"item_code": "BIRYANI-BASE",
						"stock_uom": "Kg",
						"component_vector": [{"item_code": "RICE", "required_qty": 20.0, "stock_uom": "Kg"}],
						"raw_material_vector": [{"item_code": "RICE", "required_qty": 20.0, "stock_uom": "Kg"}],
					}
				],
				"external_receipt_targets": [],
			}
		}
		plan_by_department = {"Main Kitchen": {"name": "MFG-PP-0001"}}

		bin_qty = {("RICE", "Main Kitchen - WH"): 5.0, ("RICE", "Store WH - U"): 0.0}

		def fake_bin_get_value(doctype, filters, fieldname=None):
			return bin_qty.get((filters.get("item_code"), filters.get("warehouse")), 0.0)

		with patch("ury.ury.api.ury_production_readiness.frappe.db.get_value", side_effect=fake_bin_get_value):
			result = self._run(departments, plan_by_department)

		self.assertEqual(len(result["rows"]), 1)
		# 20 required - 5 department stock - 0 store stock - 0 outstanding = 15.
		self.assertEqual(result["rows"][0]["qty"], 15.0)
		self.assertEqual(len(result["material_requests"]), 1)
		self.assertEqual(result["material_requests"][0]["production_plan"], "MFG-PP-0001")

	def test_shared_raw_material_across_two_targets_is_one_row(self):
		departments = {
			"Main Kitchen": {
				"department": "Main Kitchen",
				"warehouse": "Main Kitchen - WH",
				"targets": [
					{
						"item_code": "LEMONADE",
						"stock_uom": "Nos",
						"component_vector": [{"item_code": "LEMON", "required_qty": 0.1, "stock_uom": "Kg"}],
						"raw_material_vector": [{"item_code": "LEMON", "required_qty": 0.1, "stock_uom": "Kg"}],
					},
					{
						"item_code": "LEMON-CAKE",
						"stock_uom": "Nos",
						"component_vector": [{"item_code": "LEMON", "required_qty": 0.1, "stock_uom": "Kg"}],
						"raw_material_vector": [{"item_code": "LEMON", "required_qty": 0.1, "stock_uom": "Kg"}],
					},
				],
				"external_receipt_targets": [],
			}
		}
		plan_by_department = {"Main Kitchen": {"name": "MFG-PP-0001"}}
		with patch("ury.ury.api.ury_production_readiness.frappe.db.get_value", return_value=0.0):
			result = self._run(departments, plan_by_department)

		self.assertEqual(len(result["rows"]), 1)
		self.assertEqual(result["rows"][0]["item_code"], "LEMON")
		self.assertEqual(result["rows"][0]["qty"], 0.2)
		self.assertEqual(len(result["material_requests"]), 1)
		mr_doc = _FakeMaterialRequestDoc._created[0]
		self.assertEqual(len(mr_doc.fields["items"]), 1)
		self.assertEqual(mr_doc.fields["items"][0]["qty"], 0.2)

	def test_two_department_plans_get_separate_purchase_mrs_without_duplicating_store_shortage(self):
		departments = {
			"Main Kitchen": {
				"department": "Main Kitchen",
				"warehouse": "Main Kitchen - WH",
				"targets": [
					{
						"item_code": "X",
						"stock_uom": "Kg",
						"component_vector": [{"item_code": "RICE", "required_qty": 10.0, "stock_uom": "Kg"}],
						"raw_material_vector": [{"item_code": "RICE", "required_qty": 10.0, "stock_uom": "Kg"}],
					}
				],
				"external_receipt_targets": [],
			},
			"Tandoor": {
				"department": "Tandoor",
				"warehouse": "Tandoor - WH",
				"targets": [
					{
						"item_code": "Y",
						"stock_uom": "Kg",
						"component_vector": [{"item_code": "RICE", "required_qty": 10.0, "stock_uom": "Kg"}],
						"raw_material_vector": [{"item_code": "RICE", "required_qty": 10.0, "stock_uom": "Kg"}],
					}
				],
				"external_receipt_targets": [],
			},
		}
		plan_by_department = {
			"Main Kitchen": {"name": "MFG-PP-MK"},
			"Tandoor": {"name": "MFG-PP-TD"},
		}
		bin_qty = {
			("RICE", "Main Kitchen - WH"): 0.0,
			("RICE", "Tandoor - WH"): 0.0,
			("RICE", "Store WH - U"): 15.0,
		}

		def fake_bin_get_value(doctype, filters, fieldname=None):
			return bin_qty.get((filters.get("item_code"), filters.get("warehouse")), 0.0)

		with patch("ury.ury.api.ury_production_readiness.frappe.db.get_value", side_effect=fake_bin_get_value):
			result = self._run(departments, plan_by_department)

		# Total demand 20, store has 15 -> shared shortfall is 5, split across
		# both departments -- never 5 each / 10 total.
		total_qty = sum(row["qty"] for row in result["rows"])
		self.assertEqual(total_qty, 5.0)
		self.assertEqual({row["production_plan"] for row in result["rows"]}, {"MFG-PP-MK", "MFG-PP-TD"})

		# One Purchase MR document per department plan.
		self.assertEqual(len(result["material_requests"]), 2)
		self.assertEqual(
			{entry["production_plan"] for entry in result["material_requests"]},
			{"MFG-PP-MK", "MFG-PP-TD"},
		)
		self.assertEqual(len(_FakeMaterialRequestDoc._created), 2)
		for mr_doc in _FakeMaterialRequestDoc._created:
			plans = {item["production_plan"] for item in mr_doc.fields["items"]}
			self.assertEqual(len(plans), 1)
			self.assertEqual(len(mr_doc.fields["items"]), 1)
			self.assertEqual(mr_doc.fields["items"][0]["item_code"], "RICE")

	def test_every_row_resolves_back_to_a_department_plan(self):
		departments = {
			"Main Kitchen": {
				"department": "Main Kitchen",
				"warehouse": "Main Kitchen - WH",
				"targets": [
					{
						"item_code": "X",
						"stock_uom": "Kg",
						"component_vector": [{"item_code": "RICE", "required_qty": 10.0, "stock_uom": "Kg"}],
						"raw_material_vector": [{"item_code": "RICE", "required_qty": 10.0, "stock_uom": "Kg"}],
					}
				],
				"external_receipt_targets": [],
			}
		}
		plan_by_department = {"Main Kitchen": {"name": "MFG-PP-0001"}}
		with patch("ury.ury.api.ury_production_readiness.frappe.db.get_value", return_value=0.0):
			result = self._run(departments, plan_by_department)

		self.assertTrue(result["rows"])
		for row in result["rows"]:
			self.assertEqual(row["production_plan"], "MFG-PP-0001")

		self.assertEqual(len(result["material_requests"]), 1)
		mr_doc = _FakeMaterialRequestDoc._created[0]
		self.assertTrue(mr_doc.submitted)
		for item in mr_doc.fields["items"]:
			self.assertEqual(item["production_plan"], "MFG-PP-0001")
			self.assertTrue(item["material_request_plan_item"])

		plan_doc = self.plan_docs["MFG-PP-0001"]
		self.assertTrue(plan_doc.saved)
		self.assertTrue(plan_doc.mr_items)

	def test_mr_items_warehouse_is_store_not_department(self):
		"""ERPNext's native Production Plan.make_material_request reads
		mr_items.warehouse straight onto the Material Request Item it
		generates. Purchase receive location must stay Store."""
		departments = {
			"Main Kitchen": {
				"department": "Main Kitchen",
				"warehouse": "Main Kitchen - WH",
				"targets": [
					{
						"item_code": "X",
						"stock_uom": "Kg",
						"component_vector": [{"item_code": "RICE", "required_qty": 10.0, "stock_uom": "Kg"}],
						"raw_material_vector": [{"item_code": "RICE", "required_qty": 10.0, "stock_uom": "Kg"}],
					}
				],
				"external_receipt_targets": [],
			}
		}
		plan_by_department = {"Main Kitchen": {"name": "MFG-PP-0001"}}
		with patch("ury.ury.api.ury_production_readiness.frappe.db.get_value", return_value=0.0):
			self._run(departments, plan_by_department, store_warehouse="Store WH - U")

		plan_doc = self.plan_docs["MFG-PP-0001"]
		self.assertTrue(plan_doc.mr_items)
		for row in plan_doc.mr_items:
			self.assertEqual(row.fields["warehouse"], "Store WH - U")
			self.assertNotEqual(row.fields["warehouse"], "Main Kitchen - WH")

		mr_doc = _FakeMaterialRequestDoc._created[0]
		for item in mr_doc.fields["items"]:
			self.assertEqual(item["warehouse"], "Store WH - U")

	def test_repeated_call_creates_no_duplicates(self):
		departments = {
			"Main Kitchen": {
				"department": "Main Kitchen",
				"warehouse": "Main Kitchen - WH",
				"targets": [
					{
						"item_code": "X",
						"stock_uom": "Kg",
						"component_vector": [{"item_code": "RICE", "required_qty": 10.0, "stock_uom": "Kg"}],
						"raw_material_vector": [{"item_code": "RICE", "required_qty": 10.0, "stock_uom": "Kg"}],
					}
				],
				"external_receipt_targets": [],
			}
		}
		plan_by_department = {"Main Kitchen": {"name": "MFG-PP-0001"}}
		with patch("ury.ury.api.ury_production_readiness.frappe.db.get_value", return_value=0.0):
			result = self._run(departments, plan_by_department, outstanding_by_item={"RICE": 10.0})

		self.assertEqual(result["rows"], [])
		self.assertEqual(result["material_requests"], [])
		self.assertEqual(_FakeMaterialRequestDoc._created, [])

	def test_raised_requirement_creates_supplementary_request(self):
		departments = {
			"Main Kitchen": {
				"department": "Main Kitchen",
				"warehouse": "Main Kitchen - WH",
				"targets": [
					{
						"item_code": "X",
						"stock_uom": "Kg",
						"component_vector": [{"item_code": "RICE", "required_qty": 30.0, "stock_uom": "Kg"}],
						"raw_material_vector": [{"item_code": "RICE", "required_qty": 30.0, "stock_uom": "Kg"}],
					}
				],
				"external_receipt_targets": [],
			}
		}
		plan_by_department = {"Main Kitchen": {"name": "MFG-PP-0001"}}
		with patch("ury.ury.api.ury_production_readiness.frappe.db.get_value", return_value=0.0):
			result = self._run(departments, plan_by_department, outstanding_by_item={"RICE": 10.0})

		self.assertEqual(len(result["rows"]), 1)
		self.assertEqual(result["rows"][0]["qty"], 20.0)
		self.assertEqual(len(result["material_requests"]), 1)
		self.assertEqual(len(_FakeMaterialRequestDoc._created), 1)

	def test_packet_item_creates_packet_rows_on_plan_and_material_request(self):
		departments = {
			"Main Kitchen": {
				"department": "Main Kitchen",
				"warehouse": "Main Kitchen - WH",
				"targets": [
					{
						"item_code": "X",
						"stock_uom": "Kg",
						"component_vector": [{"item_code": "RICE", "required_qty": 23.0, "stock_uom": "Kg"}],
						"raw_material_vector": [{"item_code": "RICE", "required_qty": 23.0, "stock_uom": "Kg"}],
					}
				],
				"external_receipt_targets": [],
			}
		}
		plan_by_department = {"Main Kitchen": {"name": "MFG-PP-0001"}}
		with patch("ury.ury.api.ury_production_readiness.frappe.db.get_value", return_value=0.0):
			result = self._run(departments, plan_by_department, uom_config=_packet_config(5.0))

		row = result["rows"][0]
		self.assertEqual((row["qty"], row["purchase_qty"], row["purchase_uom"], row["conversion_factor"]), (25.0, 5.0, "Packet", 5.0))
		mr_item = _FakeMaterialRequestDoc._created[0].fields["items"][0]
		self.assertEqual((mr_item["qty"], mr_item["uom"], mr_item["conversion_factor"]), (5.0, "Packet", 5.0))
		plan_row = self.plan_docs["MFG-PP-0001"].mr_items[0].fields
		self.assertEqual((plan_row["quantity"], plan_row["uom"], plan_row["conversion_factor"]), (5.0, "Packet", 5.0))

	def test_generated_material_request_is_submitted_not_draft(self):
		departments = {
			"Bakery": {
				"department": "Bakery",
				"warehouse": "Bakery - WH",
				"targets": [
					{
						"item_code": "BREAD",
						"stock_uom": "Kg",
						"component_vector": [{"item_code": "FLOUR", "required_qty": 5.0, "stock_uom": "Kg"}],
						"raw_material_vector": [{"item_code": "FLOUR", "required_qty": 5.0, "stock_uom": "Kg"}],
					}
				],
				"external_receipt_targets": [],
			}
		}
		plan_by_department = {"Bakery": {"name": "MFG-PP-BAKERY"}}
		with patch("ury.ury.api.ury_production_readiness.frappe.db.get_value", return_value=0.0):
			self._run(departments, plan_by_department)

		mr_doc = _FakeMaterialRequestDoc._created[0]
		self.assertTrue(mr_doc.inserted)
		self.assertTrue(mr_doc.submitted)
		self.assertEqual(mr_doc.fields["material_request_type"], "Purchase")

	def test_external_receipt_demand_appears_in_purchase_requirement(self):
		"""D19: an EXTERNAL_RECEIPT target has no component_vector at all --
		its own demand must still reach the Purchase requirement here."""
		departments = {
			"Bakery": {
				"department": "Bakery",
				"warehouse": "Bakery - WH",
				"targets": [],
				"external_receipt_targets": [
					{"item_code": "IMPORTED-CHEESE", "required_qty": 8.0, "stock_uom": "Kg"}
				],
			}
		}
		plan_by_department = {"Bakery": {"name": "MFG-PP-BAKERY"}}
		with patch("ury.ury.api.ury_production_readiness.frappe.db.get_value", return_value=0.0):
			result = self._run(departments, plan_by_department)

		self.assertEqual(len(result["rows"]), 1)
		self.assertEqual(result["rows"][0]["item_code"], "IMPORTED-CHEESE")
		self.assertEqual(result["rows"][0]["qty"], 8.0)
		self.assertEqual(len(result["material_requests"]), 1)

	def test_missing_department_plan_is_reported_not_silently_dropped(self):
		departments = {
			"Main Kitchen": {
				"department": "Main Kitchen",
				"warehouse": "Main Kitchen - WH",
				"targets": [
					{
						"item_code": "X",
						"stock_uom": "Kg",
						"component_vector": [{"item_code": "RICE", "required_qty": 10.0, "stock_uom": "Kg"}],
						"raw_material_vector": [{"item_code": "RICE", "required_qty": 10.0, "stock_uom": "Kg"}],
					}
				],
				"external_receipt_targets": [],
			}
		}
		with patch("ury.ury.api.ury_production_readiness.frappe.db.get_value", return_value=0.0):
			result = self._run(departments, plan_by_department={})

		self.assertEqual(result["material_requests"], [])
		self.assertTrue(
			any(b["type"] == "department_plan_missing_for_purchase_request" for b in result["blockers"])
		)


class TestExistingPurchaseQtyByItem(FrappeTestCase):
	"""Netting helpers are frappe.qb now; assert behaviour, not SQL text."""

	def test_empty_plan_list_short_circuits_without_a_query(self):
		with patch(f"{MOD}._purchase_qty_rows") as mock_rows:
			self.assertEqual(mr_module._existing_purchase_qty_by_item([]), {})
			self.assertEqual(mr_module._existing_purchase_qty_by_plan_item([]), {})
			mock_rows.assert_not_called()

	def test_sums_purchase_rows_per_item(self):
		with patch(f"{MOD}._purchase_qty_rows", return_value=[{"item_code": "RICE", "qty": 12.0}]) as mock_rows:
			result = mr_module._existing_purchase_qty_by_item(["MFG-PP-0001"])
		self.assertEqual(result, {"RICE": 12.0})
		mock_rows.assert_called_once_with(["MFG-PP-0001"], group_by_plan=False)

	def test_keys_purchase_rows_by_plan_and_item(self):
		rows = [{"production_plan": "MFG-PP-0001", "item_code": "RICE", "qty": 4.0}]
		with patch(f"{MOD}._purchase_qty_rows", return_value=rows) as mock_rows:
			result = mr_module._existing_purchase_qty_by_plan_item(["MFG-PP-0001"])
		self.assertEqual(result, {("MFG-PP-0001", "RICE"): 4.0})
		mock_rows.assert_called_once_with(["MFG-PP-0001"], group_by_plan=True)

	def test_department_purchase_qty_filters_on_department_warehouse(self):
		with patch(f"{MOD}._purchase_qty_rows", return_value=[{"item_code": "RICE", "qty": 7.0}]) as mock_rows:
			result = mr_module.department_purchase_qty_by_item("MFG-PP-0001", "Main Kitchen - WH")
		self.assertEqual(result, {"RICE": 7.0})
		mock_rows.assert_called_once_with(["MFG-PP-0001"], group_by_plan=False, warehouse="Main Kitchen - WH")

	def test_department_purchase_qty_without_plan_or_warehouse_is_empty(self):
		with patch(f"{MOD}._purchase_qty_rows") as mock_rows:
			self.assertEqual(mr_module.department_purchase_qty_by_item("", "Main Kitchen - WH"), {})
			self.assertEqual(mr_module.department_purchase_qty_by_item("MFG-PP-0001", None), {})
			mock_rows.assert_not_called()

	def test_queries_run_against_the_database(self):
		# No Purchase rows exist for an unknown plan: the real qb query must
		# build, execute and return an empty mapping.
		plan = ["MFG-PP-NOT-A-PLAN"]
		self.assertEqual(mr_module._existing_purchase_qty_by_item(plan), {})
		self.assertEqual(mr_module._existing_purchase_qty_by_plan_item(plan), {})
		self.assertEqual(mr_module.department_purchase_qty_by_item(plan[0], "Main Kitchen - WH"), {})


class TestDepartmentWarehouseModes(FrappeTestCase):
	"""Part B: Department purchase modes. Store mode is covered above."""

	_run = TestGeneratePurchaseMaterialRequest._run

	def setUp(self):
		_FakeMaterialRequestDoc._created = []
		_FakeChildRow._counter = 0
		self.plan_docs = {}
		self.plans = {"Main Kitchen": {"name": "MFG-PP-0001"}}

	def test_department_store_first_uses_department_warehouse_with_store_quantities(self):
		departments = _single_department(required_qty=20.0)
		# Department holds 10 of 20 required; Store holds nothing.
		bin_qty = {("RICE", "Main Kitchen - WH"): 10.0, ("RICE", "Store WH - U"): 0.0}

		store_result = self._run(departments, self.plans, bin_qty=bin_qty, mode="Store")
		store_qty = [row["qty"] for row in store_result["rows"]]
		self.assertEqual(store_qty, [10.0])

		_FakeMaterialRequestDoc._created = []
		self.plan_docs = {}
		dept_result = self._run(departments, self.plans, bin_qty=bin_qty, mode="Department", store_first=True)

		self.assertEqual([row["qty"] for row in dept_result["rows"]], store_qty)
		self.assertEqual(len(dept_result["material_requests"]), 1)
		mr_doc = _FakeMaterialRequestDoc._created[0]
		for item in mr_doc.fields["items"]:
			self.assertEqual(item["warehouse"], "Main Kitchen - WH")
		plan_doc = self.plan_docs["MFG-PP-0001"]
		self.assertTrue(plan_doc.mr_items)
		for row in plan_doc.mr_items:
			self.assertEqual(row.fields["warehouse"], "Main Kitchen - WH")

	def test_department_bypass_nets_only_own_plan_purchase_and_ignores_store(self):
		departments = _single_department(required_qty=20.0)
		# Department holds 5 of 20 (shortage 15). Store holds 100 and must be ignored.
		bin_qty = {("RICE", "Main Kitchen - WH"): 5.0, ("RICE", "Store WH - U"): 100.0}
		result = self._run(
			departments, self.plans, mode="Department", store_first=False, bin_qty=bin_qty,
			outstanding_by_plan_item={("MFG-PP-0001", "RICE"): 4.0, ("MFG-PP-OTHER", "RICE"): 50.0},
		)

		# 15 department shortage - 4 outstanding on this plan = 11.
		self.assertEqual(len(result["rows"]), 1)
		self.assertEqual(result["rows"][0]["qty"], 11.0)
		self.assertEqual(result["rows"][0]["production_plan"], "MFG-PP-0001")
		mr_doc = _FakeMaterialRequestDoc._created[0]
		self.assertEqual(mr_doc.fields["items"][0]["qty"], 11.0)
		self.assertEqual(mr_doc.fields["items"][0]["warehouse"], "Main Kitchen - WH")
		for row in self.plan_docs["MFG-PP-0001"].mr_items:
			self.assertEqual(row.fields["warehouse"], "Main Kitchen - WH")

	def test_department_bypass_repeat_call_creates_nothing(self):
		departments = _single_department(required_qty=20.0)
		bin_qty = {("RICE", "Main Kitchen - WH"): 5.0, ("RICE", "Store WH - U"): 100.0}
		result = self._run(
			departments, self.plans, mode="Department", store_first=False, bin_qty=bin_qty,
			outstanding_by_plan_item={("MFG-PP-0001", "RICE"): 15.0},
		)
		self.assertEqual(result["rows"], [])
		self.assertEqual(result["material_requests"], [])
		self.assertEqual(_FakeMaterialRequestDoc._created, [])

	def test_department_bypass_ignores_missing_store_warehouse(self):
		departments = _single_department(required_qty=20.0)
		bin_qty = {("RICE", "Main Kitchen - WH"): 0.0}
		with patch("ury.ury.api.ury_production_readiness.get_store_warehouse", return_value=None):
			result = self._run(
				departments, self.plans, store_warehouse=None, mode="Department", store_first=False,
				bin_qty=bin_qty,
			)
		self.assertFalse(any(b["type"] == "store_warehouse_not_configured" for b in result["blockers"]))
		self.assertEqual(result["rows"][0]["qty"], 20.0)
		self.assertEqual(len(result["material_requests"]), 1)

	def test_department_without_warehouse_is_blocked_not_purchased(self):
		departments = _single_department(warehouse=None, required_qty=20.0)
		for mode, store_first in (("Department", True), ("Department", False)):
			_FakeMaterialRequestDoc._created = []
			result = self._run(
				departments, self.plans, mode=mode, store_first=store_first, bin_qty={},
				outstanding_by_plan_item={},
			)
			self.assertEqual(result["rows"], [])
			self.assertEqual(result["material_requests"], [])
			self.assertEqual(_FakeMaterialRequestDoc._created, [])
			blockers = [b for b in result["blockers"] if b["type"] == "department_warehouse_missing"]
			self.assertEqual(len(blockers), 1)
			self.assertEqual(blockers[0]["item_code"], "RICE")
			self.assertEqual(blockers[0]["department"], "Main Kitchen")


class TestBufferStockPurchase(FrappeTestCase):
	"""Item Buffer Stock % on Purchase Material Requests (Store, Department, packets)."""

	_run = TestGeneratePurchaseMaterialRequest._run

	def setUp(self):
		_FakeMaterialRequestDoc._created = []
		_FakeChildRow._counter = 0
		self.plan_docs = {}
		self.plans = {"Main Kitchen": {"name": "MFG-PP-0001"}}
		self.pcts = {"RICE": 10.0}

	def test_store_mode_adds_buffer_to_requirement(self):
		bin_qty = {("RICE", "Main Kitchen - WH"): 5.0, ("RICE", "Store WH - U"): 2.0}
		result = self._run(_single_department(required_qty=20.0), self.plans, bin_qty=bin_qty, buffer_pcts=self.pcts)
		# shortage 15 + buffer 2 (10% of 20) - store 2 = 15.
		self.assertEqual(result["rows"][0]["qty"], 15.0)
		plan_row = self.plan_docs["MFG-PP-0001"].mr_items[0].fields
		self.assertEqual(plan_row["custom_ury_base_demand_qty"], 20.0)
		self.assertEqual(plan_row["custom_ury_buffer_qty"], 2.0)
		self.assertEqual(plan_row["quantity"], 15.0)
		mr_item = _FakeMaterialRequestDoc._created[0].fields["items"][0]
		self.assertEqual(mr_item["custom_ury_buffer_qty"], 2.0)

	def test_store_mode_buffer_with_no_stock_anywhere(self):
		result = self._run(_single_department(required_qty=20.0), self.plans, bin_qty={}, buffer_pcts=self.pcts)
		self.assertEqual(result["rows"][0]["qty"], 22.0)

	def test_store_mode_split_across_departments_includes_buffer(self):
		rows = [
			_readiness_row("RICE", "Main Kitchen", department_shortage=15.0, store_shortage=20.0),
			_readiness_row("RICE", "Tandoor", department_shortage=5.0, store_shortage=20.0),
		]
		allocations = _allocate_purchase_requirement(rows, 0.0, buffer_pct=10.0)
		# 20 shortage + 2 buffer, split 16.5 / 5.5 by shortage + buffer weights.
		self.assertAlmostEqual(sum(a["qty"] for a in allocations), 22.0)
		self.assertAlmostEqual(sum(a["buffer_qty"] for a in allocations), 2.0)
		by_department = {a["department"]: a for a in allocations}
		self.assertAlmostEqual(by_department["Main Kitchen"]["qty"], 16.5)
		self.assertAlmostEqual(by_department["Tandoor"]["buffer_qty"], 0.5)

	def test_department_surplus_covering_its_buffer_buys_nothing(self):
		# demand 10, department stock 12, 20% -> buffer 2 is covered by the surplus.
		bin_qty = {("RICE", "Main Kitchen - WH"): 12.0, ("RICE", "Store WH - U"): 0.0}
		result = self._run(
			_single_department(required_qty=10.0), self.plans, bin_qty=bin_qty, buffer_pcts={"RICE": 20.0}
		)
		self.assertEqual(result["rows"], [])
		self.assertEqual(_FakeMaterialRequestDoc._created, [])

	def test_two_departments_one_surplus_one_short(self):
		surplus = dict(
			_readiness_row("RICE", "Main Kitchen", department_shortage=0.0, store_shortage=9.0),
			required_qty=10.0, department_available=12.0, store_available=3.0,
		)
		short = dict(
			_readiness_row("RICE", "Tandoor", department_shortage=10.0, store_shortage=9.0),
			required_qty=10.0, department_available=0.0, store_available=3.0,
		)
		allocations = _allocate_purchase_requirement([surplus, short], 0.0, buffer_pct=20.0)
		# Tandoor buffered shortage 12; Main Kitchen's surplus covers its own buffer; Store has 3.
		self.assertEqual(len(allocations), 1)
		self.assertEqual(allocations[0]["department"], "Tandoor")
		self.assertAlmostEqual(allocations[0]["qty"], 9.0)
		self.assertAlmostEqual(allocations[0]["buffer_qty"], 2.0)

	def test_department_bypass_adds_buffer_per_row(self):
		bin_qty = {("RICE", "Main Kitchen - WH"): 5.0, ("RICE", "Store WH - U"): 100.0}
		result = self._run(
			_single_department(required_qty=20.0), self.plans, mode="Department", store_first=False,
			bin_qty=bin_qty, buffer_pcts=self.pcts, outstanding_by_plan_item={("MFG-PP-0001", "RICE"): 4.0},
		)
		# max(0, 20 + 2 - 5) - 4 outstanding = 13.
		self.assertEqual(result["rows"][0]["qty"], 13.0)
		plan_row = self.plan_docs["MFG-PP-0001"].mr_items[0].fields
		self.assertEqual(plan_row["custom_ury_buffer_qty"], 2.0)

	def test_buffer_is_applied_before_packet_rounding(self):
		result = self._run(
			_single_department(required_qty=20.0), self.plans, bin_qty={}, buffer_pcts=self.pcts,
			uom_config=_packet_config(5.0),
		)
		# 22 Kg -> 5 packets (25 Kg); without buffer it would be 4 packets (20 Kg).
		self.assertEqual(result["rows"][0]["purchase_qty"], 5.0)
		self.assertEqual(result["rows"][0]["qty"], 25.0)
		self.assertEqual(self.plan_docs["MFG-PP-0001"].mr_items[0].fields["custom_ury_buffer_qty"], 2.0)

	def test_stock_covering_demand_plus_buffer_creates_nothing(self):
		bin_qty = {("RICE", "Main Kitchen - WH"): 5.0, ("RICE", "Store WH - U"): 17.0}
		result = self._run(_single_department(required_qty=20.0), self.plans, bin_qty=bin_qty, buffer_pcts=self.pcts)
		self.assertEqual(result["rows"], [])
		self.assertEqual(_FakeMaterialRequestDoc._created, [])

	def test_department_stock_covering_demand_plus_buffer_creates_nothing(self):
		bin_qty = {("RICE", "Main Kitchen - WH"): 22.0}
		result = self._run(
			_single_department(required_qty=20.0), self.plans, mode="Department", store_first=False,
			bin_qty=bin_qty, buffer_pcts=self.pcts,
		)
		self.assertEqual(result["rows"], [])
		self.assertEqual(_FakeMaterialRequestDoc._created, [])

	def test_zero_or_unset_percent_is_unchanged(self):
		bin_qty = {("RICE", "Main Kitchen - WH"): 5.0}
		for pcts in ({}, {"RICE": 0.0}):
			_FakeMaterialRequestDoc._created = []
			self.plan_docs = {}
			result = self._run(_single_department(required_qty=20.0), self.plans, bin_qty=bin_qty, buffer_pcts=pcts)
			self.assertEqual(result["rows"][0]["qty"], 15.0)
			self.assertEqual(self.plan_docs["MFG-PP-0001"].mr_items[0].fields["custom_ury_buffer_qty"], 0.0)

	def test_rerun_with_buffer_is_idempotent(self):
		# First run requested 22 (20 + 2 buffer); the re-run sees that outstanding.
		result = self._run(
			_single_department(required_qty=20.0), self.plans, bin_qty={}, buffer_pcts=self.pcts,
			outstanding_by_item={"RICE": 22.0},
		)
		self.assertEqual(result["rows"], [])
		self.assertEqual(_FakeMaterialRequestDoc._created, [])

	def test_rerun_bypass_with_buffer_is_idempotent(self):
		result = self._run(
			_single_department(required_qty=20.0), self.plans, mode="Department", store_first=False,
			bin_qty={}, buffer_pcts=self.pcts, outstanding_by_plan_item={("MFG-PP-0001", "RICE"): 22.0},
		)
		self.assertEqual(result["rows"], [])
		self.assertEqual(_FakeMaterialRequestDoc._created, [])

	def test_readiness_output_is_not_changed_by_buffer(self):
		from ury.ury.api.ury_production_readiness import compute_readiness

		bin_qty = {("RICE", "Main Kitchen - WH"): 5.0, ("RICE", "Store WH - U"): 2.0}
		with patch("ury.ury.api.ury_production_readiness.frappe.db.get_value", side_effect=_bin_fake(bin_qty)):
			before = compute_readiness(_single_department(required_qty=20.0), store_warehouse="Store WH - U")
			self._run(_single_department(required_qty=20.0), self.plans, bin_qty=bin_qty, buffer_pcts=self.pcts)
			after = compute_readiness(_single_department(required_qty=20.0), store_warehouse="Store WH - U")
		self.assertEqual(before, after)
		self.assertEqual(after["rows"][0]["required_qty"], 20.0)
		self.assertEqual(after["rows"][0]["department_shortage"], 15.0)


if __name__ == "__main__":
	import unittest

	unittest.main()


def _packet_config(conversion_factor=5.0, whole=True, uom="Packet"):
	return {
		"uom": uom,
		"conversion_factor": conversion_factor,
		"whole": whole,
		"missing": False,
		"purchase_uom": uom,
	}


STOCK_CONFIG = {"uom": "Kg", "conversion_factor": 1.0, "whole": False, "missing": False, "purchase_uom": None}


class TestPurchaseUomConfig(FrappeTestCase):
	def _config(self, item, conversion=None, whole=True):
		def fake_cached_value(doctype, name, fieldname=None, as_dict=False):
			if doctype == "Item":
				if item is None:
					raise frappe.DoesNotExistError
				return frappe._dict(item)
			return 1 if whole else 0  # UOM.must_be_whole_number

		with patch(f"{MOD}.frappe.get_cached_value", side_effect=fake_cached_value), \
				patch(f"{MOD}._purchase_conversion_factor", return_value=conversion or 0):
			return _purchase_uom_config("RICE")

	def test_unknown_item_falls_back_to_stock(self):
		config = self._config(None)
		self.assertEqual((config["conversion_factor"], config["whole"], config["missing"]), (1.0, False, False))

	def test_no_purchase_uom_keeps_stock_uom(self):
		config = self._config({"stock_uom": "Kg", "purchase_uom": None, "variant_of": None})
		self.assertEqual((config["uom"], config["conversion_factor"], config["whole"]), ("Kg", 1.0, False))

	def test_purchase_uom_equal_to_stock_uom_is_not_packet_purchasing(self):
		config = self._config({"stock_uom": "Kg", "purchase_uom": "Kg", "variant_of": None})
		self.assertEqual((config["uom"], config["conversion_factor"]), ("Kg", 1.0))

	def test_valid_packet_config(self):
		config = self._config({"stock_uom": "Kg", "purchase_uom": "Packet", "variant_of": None}, conversion=5.0)
		self.assertEqual((config["uom"], config["conversion_factor"], config["whole"]), ("Packet", 5.0, True))
		self.assertFalse(config["missing"])

	def test_non_whole_purchase_uom_is_not_rounded(self):
		config = self._config({"stock_uom": "Kg", "purchase_uom": "Box", "variant_of": None}, conversion=5.0, whole=False)
		self.assertEqual((config["uom"], config["whole"]), ("Box", False))

	def test_missing_conversion_falls_back_and_is_flagged(self):
		config = self._config({"stock_uom": "Kg", "purchase_uom": "Packet", "variant_of": None}, conversion=0)
		self.assertTrue(config["missing"])
		self.assertEqual((config["uom"], config["conversion_factor"], config["whole"]), ("Kg", 1.0, False))


class TestToPurchaseQty(FrappeTestCase):
	def test_rounding_table(self):
		for stock_qty, factor, expected in [
			(23.0, 5.0, 5.0),  # non-exact
			(25.0, 5.0, 5.0),  # exact multiple
			(0.2, 5.0, 1.0),  # very small
			(0.3, 0.1, 3.0),  # float noise must not buy an extra packet
			(2.0, 5.0, 1.0),  # supplementary delta
		]:
			with self.subTest(stock_qty=stock_qty, factor=factor):
				self.assertEqual(_to_purchase_qty(stock_qty, _packet_config(factor)), expected)

	def test_non_whole_uom_converts_without_rounding(self):
		self.assertAlmostEqual(_to_purchase_qty(23.0, _packet_config(5.0, whole=False, uom="Box")), 4.6)


class TestDistributePackets(FrappeTestCase):
	def test_sums_exactly_and_uses_largest_remainder(self):
		self.assertEqual(_distribute_packets(5.0, [11.5, 11.5]), [3.0, 2.0])

	def test_proportional_whole_packets(self):
		self.assertEqual(_distribute_packets(10.0, [15.0, 5.0]), [8.0, 2.0])

	def test_department_with_negligible_share_gets_no_packet(self):
		self.assertEqual(_distribute_packets(1.0, [9.0, 1.0]), [1.0, 0.0])

	def test_zero_total(self):
		self.assertEqual(_distribute_packets(0.0, [1.0, 1.0]), [0.0, 0.0])


class TestPacketAllocation(FrappeTestCase):
	def test_store_mode_rounds_once_then_distributes_whole_packets(self):
		rows = [
			_readiness_row("RICE", "Main Kitchen", department_shortage=11.5, store_shortage=23.0),
			_readiness_row("RICE", "Tandoor", department_shortage=11.5, store_shortage=23.0),
		]
		with patch(f"{MOD}._purchase_uom_config", return_value=_packet_config(5.0)):
			allocations = _allocate_purchase_requirement(rows, outstanding_qty=0.0)
		self.assertEqual([a["qty"] for a in allocations], [15.0, 10.0])  # 3 + 2 packets = 25 Kg, not 30
		self.assertEqual(sum(a["qty"] for a in allocations), 25.0)

	def test_store_mode_supplementary_delta_nets_stock_qty(self):
		rows = [_readiness_row("RICE", "Main Kitchen", department_shortage=27.0, store_shortage=27.0)]
		with patch(f"{MOD}._purchase_uom_config", return_value=_packet_config(5.0)):
			allocations = _allocate_purchase_requirement(rows, outstanding_qty=25.0)
		self.assertEqual([a["qty"] for a in allocations], [5.0])

	def test_item_without_packet_config_keeps_stock_split(self):
		rows = [_readiness_row("RICE", "Main Kitchen", department_shortage=23.0, store_shortage=23.0)]
		with patch(f"{MOD}._purchase_uom_config", return_value=STOCK_CONFIG):
			allocations = _allocate_purchase_requirement(rows, outstanding_qty=0.0)
		self.assertEqual([a["qty"] for a in allocations], [23.0])


class TestApplyPurchaseUom(FrappeTestCase):
	def _allocation(self, qty, item_code="RICE"):
		return {"item_code": item_code, "stock_uom": "Kg", "qty": qty}

	def test_whole_packet_row_rounds_up_and_keeps_stock_qty(self):
		allocations = [self._allocation(23.0)]
		with patch(f"{MOD}._purchase_uom_config", return_value=_packet_config(5.0)):
			blockers = _apply_purchase_uom(allocations)
		row = allocations[0]
		self.assertEqual(blockers, [])
		self.assertEqual((row["purchase_qty"], row["purchase_uom"], row["conversion_factor"], row["qty"]), (5.0, "Packet", 5.0, 25.0))

	def test_exact_multiple_is_unchanged(self):
		allocations = [self._allocation(25.0)]
		with patch(f"{MOD}._purchase_uom_config", return_value=_packet_config(5.0)):
			_apply_purchase_uom(allocations)
		self.assertEqual((allocations[0]["purchase_qty"], allocations[0]["qty"]), (5.0, 25.0))

	def test_no_packet_config_stays_in_stock_uom(self):
		allocations = [self._allocation(23.0)]
		with patch(f"{MOD}._purchase_uom_config", return_value=STOCK_CONFIG):
			_apply_purchase_uom(allocations)
		row = allocations[0]
		self.assertEqual((row["purchase_qty"], row["purchase_uom"], row["conversion_factor"], row["qty"]), (23.0, "Kg", 1.0, 23.0))

	def test_non_whole_uom_converts_but_keeps_exact_stock_qty(self):
		allocations = [self._allocation(23.0)]
		with patch(f"{MOD}._purchase_uom_config", return_value=_packet_config(5.0, whole=False, uom="Box")):
			_apply_purchase_uom(allocations)
		row = allocations[0]
		self.assertAlmostEqual(row["purchase_qty"], 4.6)
		self.assertEqual((row["purchase_uom"], row["qty"]), ("Box", 23.0))

	def test_missing_conversion_blocks_once_per_item_and_uses_stock_uom(self):
		config = {**STOCK_CONFIG, "missing": True, "purchase_uom": "Packet"}
		allocations = [self._allocation(2.0), self._allocation(3.0)]
		with patch(f"{MOD}._purchase_uom_config", return_value=config):
			blockers = _apply_purchase_uom(allocations)
		self.assertEqual([b["type"] for b in blockers], ["purchase_uom_conversion_missing"])
		self.assertEqual([(a["purchase_uom"], a["purchase_qty"]) for a in allocations], [("Kg", 2.0), ("Kg", 3.0)])

	def test_different_packet_sizes_per_item(self):
		configs = {"RICE": _packet_config(5.0), "OIL": _packet_config(12.0, uom="Case")}
		allocations = [self._allocation(23.0, "RICE"), self._allocation(13.0, "OIL")]
		with patch(f"{MOD}._purchase_uom_config", side_effect=lambda item_code: configs[item_code]):
			_apply_purchase_uom(allocations)
		self.assertEqual([(a["purchase_qty"], a["purchase_uom"], a["qty"]) for a in allocations], [(5.0, "Packet", 25.0), (2.0, "Case", 24.0)])
