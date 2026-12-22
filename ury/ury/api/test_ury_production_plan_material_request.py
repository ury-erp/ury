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


# Batch-production helpers read Item and Production Plan from the DB, which these
# tests fake wholesale; covered by test_ury_batch_issue_and_alerts and
# test_ury_batch_preproduced_stock (track sa-batch-production-release-1).
_batch_patches = [patch(f"{MOD}.frozen_offsets", return_value={})]


def setUpModule():
	for p in _batch_patches:
		p.start()


def tearDownModule():
	for p in _batch_patches:
		p.stop()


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


def _request_row(requested, fulfilled=0.0, status="Pending", item_code="RICE", plan="MFG-PP-0001"):
	return {
		"production_plan": plan, "item_code": item_code, "status": status,
		"requested": requested, "fulfilled": fulfilled,
	}


class TestExistingPurchaseQtyByItem(FrappeTestCase):
	"""What submitted Purchase requests already answer for."""

	def _counted(self, rows, consumed=0.0, stock=0.0):
		consumed_rows = [{"production_plan": "MFG-PP-0001", "item_code": "RICE", "qty": consumed}]
		with patch(f"{MOD}._request_qty_rows", return_value=rows), \
				patch(f"{MOD}._consumed_qty_rows", return_value=consumed_rows):
			return mr_module._existing_purchase_qty_by_item(["MFG-PP-0001"], {"RICE": stock})["RICE"]

	def test_nothing_received_counts_the_requested_qty(self):
		self.assertEqual(self._counted([_request_row(100.0)]), 100.0)

	def test_received_stock_is_not_netted_twice(self):
		# All 100 arrived and sits in stock, which the shortage already nets.
		self.assertEqual(self._counted([_request_row(100.0, 100.0)], stock=100.0), 0.0)

	def test_consumed_material_is_not_requested_again(self):
		self.assertEqual(self._counted([_request_row(100.0, 100.0)], consumed=100.0), 100.0)

	def test_received_but_no_longer_in_stock_still_counts(self):
		# Used without a Work Order (sold, or produced outside the plan).
		self.assertEqual(self._counted([_request_row(100.0, 100.0)], stock=30.0), 70.0)

	def test_part_received_counts_the_qty_still_to_arrive(self):
		self.assertEqual(self._counted([_request_row(100.0, 60.0)], consumed=40.0, stock=20.0), 80.0)

	def test_stopped_request_brings_nothing_more(self):
		self.assertEqual(self._counted([_request_row(100.0, 60.0, status="Stopped")], stock=60.0), 0.0)

	def test_keys_purchase_rows_by_plan_and_item(self):
		with patch(f"{MOD}._request_qty_rows", return_value=[_request_row(4.0)]), \
				patch(f"{MOD}._consumed_qty_rows", return_value=[]):
			result = mr_module._existing_purchase_qty_by_plan_item(["MFG-PP-0001"])
		self.assertEqual(result, {("MFG-PP-0001", "RICE"): 4.0})

	def test_empty_plan_list_short_circuits_without_a_query(self):
		with patch(f"{MOD}._request_qty_rows") as mock_rows:
			self.assertEqual(mr_module._existing_purchase_qty_by_item([]), {})
			self.assertEqual(mr_module._existing_purchase_qty_by_plan_item([]), {})
			mock_rows.assert_not_called()

	def test_queries_run_against_the_database(self):
		# No rows exist for an unknown plan: the real qb queries must build,
		# execute and return empty results.
		plan = ["MFG-PP-NOT-A-PLAN"]
		for mr_type in ("Purchase", "Material Transfer"):
			self.assertEqual(mr_module.request_totals(mr_type, plan), {})
		self.assertEqual(mr_module.consumed_totals(plan, group_by_plan=True), {})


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

	def test_recorded_buffer_never_exceeds_the_netted_row(self):
		# 22 needed (20 + 2 buffer), 21 already requested: the row is 1, all of it buffer.
		result = self._run(
			_single_department(required_qty=20.0), self.plans, mode="Department", store_first=False,
			bin_qty={}, buffer_pcts=self.pcts, outstanding_by_plan_item={("MFG-PP-0001", "RICE"): 21.0},
		)
		self.assertEqual([row["qty"] for row in result["rows"]], [1.0])
		self.assertEqual(self.plan_docs["MFG-PP-0001"].mr_items[0].fields["custom_ury_buffer_qty"], 1.0)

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


def _packet_config(conversion_factor=5.0, whole=True, uom="Packet", stock_whole=False):
	return {
		"uom": uom,
		"conversion_factor": conversion_factor,
		"whole": whole,
		"stock_whole": stock_whole,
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

	def test_whole_stock_non_whole_purchase_uom_uses_whole_purchase_units(self):
		for stock_qty, factor, expected in [
			(10.0, 3.0, 4.0),  # 3.333 Box refused; 4 Box = 12 Nos
			(9.0, 3.0, 3.0),  # exact stays exact
			(10.2, 3.0, 4.0),  # stock rounds up to 11 first
			(6.0, 2.5, 4.0),  # 3 Box = 7.5 is fractional; 4 Box = 10
		]:
			with self.subTest(stock_qty=stock_qty, factor=factor):
				config = _packet_config(factor, whole=False, uom="Box", stock_whole=True)
				self.assertEqual(_to_purchase_qty(stock_qty, config), expected)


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

	def test_whole_stock_store_split_gives_whole_stock_shares(self):
		rows = [
			_readiness_row("EGG", "Main Kitchen", department_shortage=6.54, store_shortage=10.0),
			_readiness_row("EGG", "Tandoor", department_shortage=3.46, store_shortage=10.0),
		]
		config = _packet_config(3.0, whole=False, uom="Box", stock_whole=True)
		with patch(f"{MOD}._purchase_uom_config", return_value=config):
			allocations = _allocate_purchase_requirement(rows, outstanding_qty=0.0)
		qtys = [a["qty"] for a in allocations]
		self.assertTrue(all(float(q).is_integer() for q in qtys), qtys)
		self.assertEqual(sum(qtys), 12.0)  # 4 Box, rounded once for the store requirement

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

	def test_stock_uom_whole_flag_is_read_from_uom(self):
		def fake_cached_value(doctype, name, fieldname=None, as_dict=False):
			if doctype == "Item":
				return frappe._dict({"stock_uom": "Nos", "purchase_uom": "Box", "variant_of": None})
			return 1 if name == "Nos" else 0  # Nos whole-number, Box not

		with patch(f"{MOD}.frappe.get_cached_value", side_effect=fake_cached_value), \
				patch(f"{MOD}._purchase_conversion_factor", return_value=3.0):
			config = _purchase_uom_config("EGG")
		self.assertEqual((config["whole"], config["stock_whole"]), (False, True))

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

	def test_whole_stock_non_whole_purchase_uom_rounds_to_whole_boxes(self):
		cases = [(10.0, 3.0, 4.0, 12.0), (9.0, 3.0, 3.0, 9.0), (10.2, 3.0, 4.0, 12.0), (6.0, 2.5, 4.0, 10.0)]
		for stock_qty, factor, purchase_qty, stock_out in cases:
			with self.subTest(stock_qty=stock_qty, factor=factor):
				allocations = [{"item_code": "EGG", "stock_uom": "Nos", "qty": stock_qty}]
				config = _packet_config(factor, whole=False, uom="Box", stock_whole=True)
				with patch(f"{MOD}._purchase_uom_config", return_value=config):
					self.assertEqual(_apply_purchase_uom(allocations), [])
				row = allocations[0]
				self.assertEqual((row["purchase_uom"], row["purchase_qty"], row["qty"]), ("Box", purchase_qty, stock_out))

	def _uom_fake(self, item, whole_uoms):
		def fake_cached_value(doctype, name, fieldname=None, as_dict=False):
			if doctype == "Item":
				return frappe._dict(item)
			return 1 if name in whole_uoms else 0  # UOM.must_be_whole_number
		return fake_cached_value

	def test_no_purchase_uom_whole_stock_rounds_up(self):
		item = {"stock_uom": "Nos", "purchase_uom": None, "variant_of": None}
		allocations = [
			{"item_code": "EGG", "stock_uom": "Nos", "qty": 11.5},
			{"item_code": "EGG", "stock_uom": "Nos", "qty": 16.8},  # buffered F-10 case
		]
		with patch(f"{MOD}.frappe.get_cached_value", side_effect=self._uom_fake(item, {"Nos"})):
			blockers = _apply_purchase_uom(allocations)
		self.assertEqual(blockers, [])
		self.assertEqual([(a["purchase_qty"], a["qty"]) for a in allocations], [(12.0, 12.0), (17.0, 17.0)])

	def test_missing_conversion_whole_stock_rounds_up_and_blocks(self):
		item = {"stock_uom": "Nos", "purchase_uom": "Packet", "variant_of": None}
		allocations = [{"item_code": "EGG", "stock_uom": "Nos", "qty": 11.5}]
		with patch(f"{MOD}.frappe.get_cached_value", side_effect=self._uom_fake(item, {"Nos"})), \
				patch(f"{MOD}._purchase_conversion_factor", return_value=0):
			blockers = _apply_purchase_uom(allocations)
		self.assertEqual([b["type"] for b in blockers], ["purchase_uom_conversion_missing"])
		self.assertEqual((allocations[0]["purchase_qty"], allocations[0]["qty"]), (12.0, 12.0))

	def test_non_whole_stock_without_purchase_uom_is_unchanged(self):
		item = {"stock_uom": "Kg", "purchase_uom": None, "variant_of": None}
		allocations = [{"item_code": "RICE", "stock_uom": "Kg", "qty": 11.5}]
		with patch(f"{MOD}.frappe.get_cached_value", side_effect=self._uom_fake(item, {"Nos"})):
			_apply_purchase_uom(allocations)
		self.assertEqual((allocations[0]["purchase_qty"], allocations[0]["qty"]), (11.5, 11.5))

	def test_different_packet_sizes_per_item(self):
		configs = {"RICE": _packet_config(5.0), "OIL": _packet_config(12.0, uom="Case")}
		allocations = [self._allocation(23.0, "RICE"), self._allocation(13.0, "OIL")]
		with patch(f"{MOD}._purchase_uom_config", side_effect=lambda item_code: configs[item_code]):
			_apply_purchase_uom(allocations)
		self.assertEqual([(a["purchase_qty"], a["purchase_uom"], a["qty"]) for a in allocations], [(5.0, "Packet", 25.0), (2.0, "Case", 24.0)])


def _shared_warehouse_departments(warehouses, required_qty):
	"""One department per ``{department: warehouse}`` entry, each needing
	``required_qty`` of EGG (stock UOM Nos) for its own dish."""
	departments = {}
	for department, warehouse in warehouses.items():
		vector = [{"item_code": "EGG", "required_qty": required_qty, "stock_uom": "Nos"}]
		departments[department] = {
			"department": department,
			"warehouse": warehouse,
			"targets": [
				{
					"item_code": f"{department}-DISH",
					"stock_uom": "Nos",
					"component_vector": vector,
					"raw_material_vector": vector,
				}
			],
			"external_receipt_targets": [],
		}
	return departments


def _netting_from_created_mrs():
	"""Outstanding qty the next run reads: ``stock_qty`` (= ``qty`` x
	``conversion_factor``, as ERPNext computes it) of every created Purchase MR
	row, keyed by ``(production_plan, item_code)`` and by ``item_code``."""
	by_plan_item, by_item = {}, {}
	for doc in _FakeMaterialRequestDoc._created:
		for item in doc.fields["items"]:
			stock_qty = item["qty"] * item["conversion_factor"]
			key = (item["production_plan"], item["item_code"])
			by_plan_item[key] = by_plan_item.get(key, 0.0) + stock_qty
			by_item[item["item_code"]] = by_item.get(item["item_code"], 0.0) + stock_qty
	return by_plan_item, by_item


class TestSharedWarehousePacketRounding(FrappeTestCase):
	"""Two allocations of one item into one warehouse must round up once, not
	once each (two rows of 1 Nos with Box = 3 Nos is 1 Box, not 2)."""

	_run = TestGeneratePurchaseMaterialRequest._run
	CONFIG = _packet_config(3.0, whole=False, uom="Box", stock_whole=True)

	def setUp(self):
		_FakeMaterialRequestDoc._created = []
		_FakeChildRow._counter = 0
		self.plan_docs = {}
		self.plans = {"Main Kitchen": {"name": "MFG-PP-0001"}, "Tandoor": {"name": "MFG-PP-0002"}}

	def _purchased_packets(self, result):
		return sum(row["purchase_qty"] for row in result["rows"])

	def test_store_mode_two_departments_into_store_buy_one_box(self):
		departments = _shared_warehouse_departments(
			{"Main Kitchen": "Main Kitchen - WH", "Tandoor": "Tandoor - WH"}, required_qty=1.0
		)
		with patch("ury.ury.api.ury_production_readiness.frappe.db.get_value", return_value=0.0):
			result = self._run(departments, self.plans, mode="Store", uom_config=self.CONFIG)

		self.assertEqual(self._purchased_packets(result), 1.0)
		self.assertEqual(sum(row["qty"] for row in result["rows"]), 3.0)

		# Second run reads the stored stock_qty and creates nothing.
		by_plan_item, by_item = _netting_from_created_mrs()
		created_before = len(_FakeMaterialRequestDoc._created)
		with patch("ury.ury.api.ury_production_readiness.frappe.db.get_value", return_value=0.0):
			second = self._run(departments, self.plans, mode="Store", uom_config=self.CONFIG, outstanding_by_item=by_item)
		self.assertEqual(second["rows"], [])
		self.assertEqual(len(_FakeMaterialRequestDoc._created), created_before)

	def test_store_first_two_departments_share_department_warehouse_buy_one_box(self):
		departments = _shared_warehouse_departments(
			{"Main Kitchen": "SHARED - WH", "Tandoor": "SHARED - WH"}, required_qty=1.0
		)
		with patch("ury.ury.api.ury_production_readiness.frappe.db.get_value", return_value=0.0):
			result = self._run(
				departments, self.plans, mode="Department", store_first=True, uom_config=self.CONFIG
			)

		self.assertEqual(self._purchased_packets(result), 1.0)
		self.assertEqual(sum(row["qty"] for row in result["rows"]), 3.0)

	def test_bypass_two_departments_share_department_warehouse_buy_one_box(self):
		departments = _shared_warehouse_departments(
			{"Main Kitchen": "SHARED - WH", "Tandoor": "SHARED - WH"}, required_qty=1.0
		)
		with patch("ury.ury.api.ury_production_readiness.frappe.db.get_value", return_value=0.0):
			result = self._run(
				departments, self.plans, mode="Department", store_first=False, uom_config=self.CONFIG
			)

		self.assertEqual(self._purchased_packets(result), 1.0)
		self.assertEqual(sum(row["qty"] for row in result["rows"]), 3.0)
		self.assertEqual(len(_FakeMaterialRequestDoc._created), 1)
		self.assertEqual(sum(item["qty"] for item in _FakeMaterialRequestDoc._created[0].fields["items"]), 1.0)

		# Each row keeps its own plan link, and the next run nets the stored
		# stock_qty per plan, so nothing is bought again.
		by_plan_item, _ = _netting_from_created_mrs()
		created_before = len(_FakeMaterialRequestDoc._created)
		with patch("ury.ury.api.ury_production_readiness.frappe.db.get_value", return_value=0.0):
			second = self._run(
				departments, self.plans, mode="Department", store_first=False, uom_config=self.CONFIG,
				outstanding_by_plan_item=by_plan_item,
			)
		self.assertEqual(second["rows"], [])
		self.assertEqual(len(_FakeMaterialRequestDoc._created), created_before)

	def test_bypass_uneven_shares_on_one_warehouse_round_group_total_once(self):
		departments = _shared_warehouse_departments(
			{"Main Kitchen": "SHARED - WH", "Tandoor": "SHARED - WH"}, required_qty=1.0
		)
		departments["Tandoor"]["targets"][0]["component_vector"][0]["required_qty"] = 5.0
		departments["Tandoor"]["targets"][0]["raw_material_vector"][0]["required_qty"] = 5.0
		with patch("ury.ury.api.ury_production_readiness.frappe.db.get_value", return_value=0.0):
			result = self._run(
				departments, self.plans, mode="Department", store_first=False, uom_config=self.CONFIG
			)

		# 6 Nos in total is exactly 2 Box; per-row rounding would buy 3 Box.
		self.assertEqual(self._purchased_packets(result), 2.0)
		by_plan_item, _ = _netting_from_created_mrs()
		created_before = len(_FakeMaterialRequestDoc._created)
		with patch("ury.ury.api.ury_production_readiness.frappe.db.get_value", return_value=0.0):
			second = self._run(
				departments, self.plans, mode="Department", store_first=False, uom_config=self.CONFIG,
				outstanding_by_plan_item=by_plan_item,
			)
		self.assertEqual(second["rows"], [])
		self.assertEqual(len(_FakeMaterialRequestDoc._created), created_before)
