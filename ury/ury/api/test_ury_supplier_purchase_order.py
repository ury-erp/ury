# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Unit tests for supplier-wise draft Purchase Orders.

Pure-function tests cover pending quantity, supplier eligibility and grouping.
Integration-style tests run ``generate_supplier_purchase_orders_now`` with every
database and ERPNext touchpoint patched, so no real fixtures are required.
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api import ury_supplier_purchase_order as spo
from ury.ury.api.ury_supplier_purchase_order import (
	REASON_NO_DEFAULT_SUPPLIER,
	REASON_SUPPLIER_DISABLED,
	REASON_SUPPLIER_ON_HOLD,
	REASON_PO_CREATION_FAILED,
	generate_supplier_purchase_orders,
	create_draft_purchase_orders_for_material_requests,
	enqueue_draft_purchase_orders_for_material_requests,
	generate_supplier_purchase_orders_now,
	group_key,
	enqueue_supplier_purchase_orders,
	pending_qty_for_row,
	run_supplier_purchase_order_job,
	schedule_date_for_row,
	supplier_block_reason,
)

MOD = "ury.ury.api.ury_supplier_purchase_order"
TODAY = "2026-11-30"


def _row(name, item_code, stock_qty=10.0, ordered_qty=0.0, received_qty=0.0,
         conversion_factor=1.0, schedule_date=None):
	return frappe._dict(
		name=name,
		item_code=item_code,
		stock_qty=stock_qty,
		ordered_qty=ordered_qty,
		received_qty=received_qty,
		conversion_factor=conversion_factor,
		schedule_date=schedule_date,
		production_plan="PP-1",
	)


def _mr(name, rows, company="URY Co"):
	# SimpleNamespace, not frappe._dict: _dict.items is the dict method, which shadows the child table.
	return SimpleNamespace(name=name, company=company, items=rows)


def _supplier(disabled=0, on_hold=0, hold_type=None, release_date=None):
	return frappe._dict(disabled=disabled, on_hold=on_hold, hold_type=hold_type, release_date=release_date)


class _FakePO:
	def __init__(self, name, items, fail_insert=None):
		self.name = name
		self.items = items
		self.schedule_date = None
		self.fail_insert = fail_insert
		self.inserted = False
		self.insert_args = None
		self.submitted = False

	def insert(self, *args, **kwargs):
		self.insert_args = (args, kwargs)
		if self.fail_insert:
			raise self.fail_insert
		self.inserted = True

	def submit(self):
		self.submitted = True


class TestPendingQty(FrappeTestCase):
	def test_nothing_ordered_is_full_stock_qty(self):
		self.assertEqual(pending_qty_for_row(_row("R1", "RICE", stock_qty=10)), 10.0)

	def test_draft_po_qty_is_subtracted(self):
		self.assertEqual(pending_qty_for_row(_row("R1", "RICE", stock_qty=10), draft_po_stock_qty=4), 6.0)

	def test_submitted_partial_order_leaves_remainder(self):
		self.assertEqual(pending_qty_for_row(_row("R1", "RICE", stock_qty=10, ordered_qty=3)), 7.0)

	def test_submitted_and_draft_combined(self):
		row = _row("R1", "RICE", stock_qty=10, ordered_qty=3)
		self.assertEqual(pending_qty_for_row(row, draft_po_stock_qty=2), 5.0)

	def test_received_qty_larger_than_ordered_is_used(self):
		row = _row("R1", "RICE", stock_qty=10, ordered_qty=2, received_qty=6)
		self.assertEqual(pending_qty_for_row(row), 4.0)

	def test_fully_ordered_is_zero(self):
		self.assertEqual(pending_qty_for_row(_row("R1", "RICE", stock_qty=10, ordered_qty=10)), 0.0)

	def test_over_ordered_is_zero_not_negative(self):
		self.assertEqual(pending_qty_for_row(_row("R1", "RICE", stock_qty=10), draft_po_stock_qty=12), 0.0)

	def test_conversion_factor_converts_to_mr_uom(self):
		row = _row("R1", "RICE", stock_qty=10, conversion_factor=2)
		self.assertEqual(pending_qty_for_row(row), 5.0)


class TestSupplierBlockReason(FrappeTestCase):
	def test_missing_supplier_is_not_found(self):
		self.assertEqual(supplier_block_reason(None, TODAY), "supplier_not_found")

	def test_active_supplier_is_eligible(self):
		self.assertIsNone(supplier_block_reason(_supplier(), TODAY))

	def test_disabled_supplier_is_blocked(self):
		self.assertEqual(supplier_block_reason(_supplier(disabled=1), TODAY), REASON_SUPPLIER_DISABLED)

	def test_hold_all_without_release_date_is_blocked(self):
		info = _supplier(on_hold=1, hold_type="All")
		self.assertEqual(supplier_block_reason(info, TODAY), REASON_SUPPLIER_ON_HOLD)

	def test_hold_invoices_is_blocked(self):
		info = _supplier(on_hold=1, hold_type="Invoices")
		self.assertEqual(supplier_block_reason(info, TODAY), REASON_SUPPLIER_ON_HOLD)

	def test_hold_with_empty_type_is_blocked(self):
		info = _supplier(on_hold=1, hold_type="")
		self.assertEqual(supplier_block_reason(info, TODAY), REASON_SUPPLIER_ON_HOLD)

	def test_payments_only_hold_is_eligible(self):
		info = _supplier(on_hold=1, hold_type="Payments")
		self.assertIsNone(supplier_block_reason(info, TODAY))

	def test_hold_with_future_release_date_is_blocked(self):
		info = _supplier(on_hold=1, hold_type="All", release_date="2026-12-31")
		self.assertEqual(supplier_block_reason(info, TODAY), REASON_SUPPLIER_ON_HOLD)

	def test_hold_with_past_release_date_is_eligible(self):
		info = _supplier(on_hold=1, hold_type="All", release_date="2026-11-01")
		self.assertIsNone(supplier_block_reason(info, TODAY))

	def test_hold_released_today_is_eligible(self):
		info = _supplier(on_hold=1, hold_type="All", release_date=TODAY)
		self.assertIsNone(supplier_block_reason(info, TODAY))


class TestGrouping(FrappeTestCase):
	def test_past_schedule_date_becomes_today(self):
		self.assertEqual(str(schedule_date_for_row("2026-01-05", TODAY)), TODAY)

	def test_empty_schedule_date_becomes_today(self):
		self.assertEqual(str(schedule_date_for_row(None, TODAY)), TODAY)

	def test_future_schedule_date_is_kept(self):
		self.assertEqual(str(schedule_date_for_row("2026-12-10", TODAY)), "2026-12-10")

	def test_group_key_separates_supplier_currency_and_date(self):
		a = group_key("SUP-A", "INR", "2026-12-10")
		self.assertNotEqual(a, group_key("SUP-B", "INR", "2026-12-10"))
		self.assertNotEqual(a, group_key("SUP-A", "USD", "2026-12-10"))
		self.assertNotEqual(a, group_key("SUP-A", "INR", "2026-12-11"))
		self.assertEqual(a, group_key("SUP-A", "INR", "2026-12-10"))


class _RunHarness:
	"""Patches every DB and ERPNext touchpoint used by ``generate_supplier_purchase_orders_now``."""

	def __init__(self, test, mrs, defaults, suppliers=None, drafts=None, fail_for=None,
	             permitted=True, plan_mr_names=None):
		self.test = test
		self.mrs = {mr.name: mr for mr in mrs}
		self.defaults = defaults
		self.suppliers = suppliers if suppliers is not None else {}
		self.drafts = drafts or {}
		self.fail_for = fail_for or {}
		self.permitted = permitted
		self.plan_mr_names = plan_mr_names if plan_mr_names is not None else list(self.mrs)
		self.made_pos = []
		self.comments = []

	def _make_purchase_order(self, source_name, args=None):
		mr = self.mrs[source_name]
		wanted = set(args["filtered_children"])
		items = [
			frappe._dict(name=f"PO-ITEM-{row.name}", material_request_item=row.name,
			             item_code=row.item_code, schedule_date=row.schedule_date)
			for row in mr.items if row.name in wanted
		]
		self.test.assertEqual(set(args["requested_qty"]), wanted)
		po = _FakePO(f"PO-{len(self.made_pos) + 1:03d}", items,
		             fail_insert=self.fail_for.get(args["supplier"]))
		self.made_pos.append((source_name, args, po))
		return po

	def start(self):
		t = self.test
		patches = {
			"has_permission": patch(f"{MOD}.frappe.has_permission", return_value=self.permitted),
			"sources": patch(f"{MOD}._source_material_request_names", return_value=self.plan_mr_names_sorted()),
			"lock": patch(f"{MOD}._lock_material_request"),
			"load": patch(f"{MOD}._load_material_request", side_effect=lambda name: self.mrs[name]),
			"drafts": patch(f"{MOD}._draft_po_stock_qty_by_row", side_effect=lambda names: {
				k: v for k, v in self.drafts.items() if k in names}),
			"default": patch(f"{MOD}.get_default_supplier_for_item",
			                 side_effect=lambda item_code, company: self.defaults.get(item_code)),
			"supplier": patch(f"{MOD}._supplier_info", side_effect=lambda s, ctx: self.suppliers.get(s)),
			"currency": patch(f"{MOD}.get_party_account_currency", return_value="INR"),
			"make": patch(f"{MOD}.make_purchase_order", side_effect=self._make_purchase_order),
			"savepoint": patch("frappe.db.savepoint"),
			"rollback": patch("frappe.db.rollback"),
			"log_error": patch(f"{MOD}.frappe.log_error"),
		}
		self.m = {}
		for key, p in patches.items():
			self.m[key] = p.start()
			t.addCleanup(p.stop)
		return self

	def plan_mr_names_sorted(self):
		return sorted(self.plan_mr_names)

	def run(self, sales_plan="SP-1"):
		self.start()
		return generate_supplier_purchase_orders_now(sales_plan)


class TestGenerateSupplierPurchaseOrders(FrappeTestCase):
	def _suppliers(self):
		return {"SUP-A": _supplier(), "SUP-B": _supplier()}

	def test_permission_denied_creates_nothing(self):
		mr = _mr("MR-1", [_row("R1", "RICE")])
		harness = _RunHarness(self, [mr], {"RICE": "SUP-A"}, self._suppliers(), permitted=False)
		result = harness.run()

		self.assertEqual(result["exceptions"][0]["type"], "no_purchase_order_permission")
		self.assertEqual(result["purchase_orders"], [])
		self.assertEqual(harness.made_pos, [])
		harness.m["sources"].assert_not_called()

	def test_same_supplier_items_make_one_po_with_both_rows(self):
		mr = _mr("MR-1", [_row("R1", "RICE", stock_qty=10), _row("R2", "DAL", stock_qty=4)])
		harness = _RunHarness(self, [mr], {"RICE": "SUP-A", "DAL": "SUP-A"}, self._suppliers())
		result = harness.run()

		self.assertEqual(len(result["purchase_orders"]), 1)
		self.assertEqual(result["purchase_orders"][0]["items"], 2)
		self.assertEqual(result["purchase_orders"][0]["material_request"], "MR-1")
		_, args, po = harness.made_pos[0]
		self.assertEqual(args["supplier"], "SUP-A")
		self.assertEqual(sorted(args["filtered_children"]), ["R1", "R2"])
		self.assertEqual(args["requested_qty"], {"R1": 10.0, "R2": 4.0})
		self.assertEqual([i.material_request_item for i in po.items], ["R1", "R2"])

	def test_mixed_suppliers_on_one_mr_make_separate_pos(self):
		mr = _mr("MR-1", [_row("R1", "RICE"), _row("R2", "DAL")])
		harness = _RunHarness(self, [mr], {"RICE": "SUP-A", "DAL": "SUP-B"}, self._suppliers())
		result = harness.run()

		self.assertEqual(len(result["purchase_orders"]), 2)
		suppliers = sorted(args["supplier"] for _, args, _ in harness.made_pos)
		self.assertEqual(suppliers, ["SUP-A", "SUP-B"])

	def test_two_department_mrs_with_same_supplier_are_not_merged(self):
		mr1 = _mr("MR-1", [_row("R1", "RICE")])
		mr2 = _mr("MR-2", [_row("R2", "RICE")])
		harness = _RunHarness(self, [mr1, mr2], {"RICE": "SUP-A"}, self._suppliers())
		result = harness.run()

		self.assertEqual(len(result["purchase_orders"]), 2)
		self.assertEqual(sorted(p["material_request"] for p in result["purchase_orders"]), ["MR-1", "MR-2"])

	def test_different_schedule_dates_make_separate_pos_and_past_becomes_today(self):
		today = spo.getdate(spo.nowdate())
		future = str(today.replace(year=today.year + 1))
		mr = _mr("MR-1", [
			_row("R1", "RICE", schedule_date=future),
			_row("R2", "DAL", schedule_date="2020-01-01"),
		])
		harness = _RunHarness(self, [mr], {"RICE": "SUP-A", "DAL": "SUP-A"}, self._suppliers())
		result = harness.run()

		self.assertEqual(len(result["purchase_orders"]), 2)
		dal_po = next(po for src, args, po in harness.made_pos if args["filtered_children"] == ["R2"])
		self.assertEqual(str(dal_po.items[0].schedule_date), str(today))
		self.assertEqual(str(dal_po.schedule_date), str(today))

	def test_missing_default_supplier_blocks_whole_mr_and_other_mr_proceeds(self):
		mr1 = _mr("MR-1", [_row("R1", "RICE"), _row("R2", "NOSUP")])
		mr2 = _mr("MR-2", [_row("R3", "RICE")])
		harness = _RunHarness(self, [mr1, mr2], {"RICE": "SUP-A"}, self._suppliers())
		result = harness.run()

		self.assertEqual(len(result["blocked"]), 1)
		blocked = result["blocked"][0]
		self.assertEqual(blocked["material_request"], "MR-1")
		self.assertEqual(blocked["items"][0]["item_code"], "NOSUP")
		self.assertEqual(blocked["items"][0]["reason"], REASON_NO_DEFAULT_SUPPLIER)
		self.assertIn("no default supplier", blocked["items"][0]["message"])
		# MR-1 had a valid RICE row too, but no PO may be created for it
		self.assertEqual([p["material_request"] for p in result["purchase_orders"]], ["MR-2"])

	def test_disabled_supplier_blocks_mr(self):
		suppliers = {"SUP-A": _supplier(disabled=1)}
		mr = _mr("MR-1", [_row("R1", "RICE")])
		result = _RunHarness(self, [mr], {"RICE": "SUP-A"}, suppliers).run()

		self.assertEqual(result["purchase_orders"], [])
		self.assertEqual(result["blocked"][0]["items"][0]["reason"], REASON_SUPPLIER_DISABLED)

	def test_on_hold_supplier_blocks_mr_and_payments_hold_does_not(self):
		mr = _mr("MR-1", [_row("R1", "RICE")])
		held = _RunHarness(self, [mr], {"RICE": "SUP-A"},
		                   {"SUP-A": _supplier(on_hold=1, hold_type="All")}).run()
		self.assertEqual(held["blocked"][0]["items"][0]["reason"], REASON_SUPPLIER_ON_HOLD)

		payments = _RunHarness(self, [_mr("MR-2", [_row("R2", "RICE")])], {"RICE": "SUP-A"},
		                       {"SUP-A": _supplier(on_hold=1, hold_type="Payments")}).run()
		self.assertEqual(len(payments["purchase_orders"]), 1)
		self.assertEqual(payments["blocked"], [])

	def test_fully_ordered_row_is_skipped(self):
		mr = _mr("MR-1", [_row("R1", "RICE", stock_qty=10, ordered_qty=10)])
		harness = _RunHarness(self, [mr], {"RICE": "SUP-A"}, self._suppliers())
		result = harness.run()

		self.assertEqual(result["purchase_orders"], [])
		self.assertEqual(harness.made_pos, [])
		self.assertEqual(result["blocked"], [])

	def test_draft_and_ordered_qty_request_only_remainder(self):
		mr = _mr("MR-1", [_row("R1", "RICE", stock_qty=10, ordered_qty=3)])
		harness = _RunHarness(self, [mr], {"RICE": "SUP-A"}, self._suppliers(), drafts={"R1": 2})
		result = harness.run()

		self.assertEqual(len(result["purchase_orders"]), 1)
		self.assertEqual(harness.made_pos[0][1]["requested_qty"], {"R1": 5.0})

	def test_rerun_with_existing_draft_creates_nothing(self):
		mr = _mr("MR-1", [_row("R1", "RICE", stock_qty=10)])
		harness = _RunHarness(self, [mr], {"RICE": "SUP-A"}, self._suppliers(), drafts={"R1": 10})
		result = harness.run()

		self.assertEqual(result["purchase_orders"], [])
		self.assertEqual(harness.made_pos, [])

	def test_insert_failure_is_rolled_back_and_other_groups_continue(self):
		mr = _mr("MR-1", [_row("R1", "RICE"), _row("R2", "DAL")])
		suppliers = self._suppliers()
		harness = _RunHarness(self, [mr], {"RICE": "SUP-A", "DAL": "SUP-B"}, suppliers,
		                      fail_for={"SUP-A": ValueError("boom")})
		result = harness.run()

		harness.m["rollback"].assert_called_once_with(save_point=spo.SAVEPOINT_NAME)
		harness.m["log_error"].assert_called()
		self.assertEqual(len(result["failures"]), 1)
		self.assertEqual(result["failures"][0]["supplier"], "SUP-A")
		self.assertEqual(result["failures"][0]["items"][0]["reason"], REASON_PO_CREATION_FAILED)
		self.assertEqual([p["supplier"] for p in result["purchase_orders"]], ["SUP-B"])

	def test_purchase_orders_are_inserted_without_ignore_permissions_and_never_submitted(self):
		mr = _mr("MR-1", [_row("R1", "RICE")])
		harness = _RunHarness(self, [mr], {"RICE": "SUP-A"}, self._suppliers())
		harness.run()

		_, _, po = harness.made_pos[0]
		self.assertTrue(po.inserted)
		self.assertEqual(po.insert_args, ((), {}))
		self.assertFalse(po.submitted)

	def test_one_mr_exception_does_not_stop_other_mrs(self):
		mr1 = _mr("MR-1", [_row("R1", "RICE")])
		mr2 = _mr("MR-2", [_row("R2", "RICE")])
		harness = _RunHarness(self, [mr1, mr2], {"RICE": "SUP-A"}, self._suppliers())
		harness.start()
		original = harness.m["load"].side_effect

		def load(name):
			if name == "MR-1":
				raise RuntimeError("broken MR")
			return original(name)

		harness.m["load"].side_effect = load
		result = generate_supplier_purchase_orders_now("SP-1")

		self.assertEqual(result["exceptions"][0]["message"], "broken MR")
		self.assertEqual([p["material_request"] for p in result["purchase_orders"]], ["MR-2"])

	def test_source_query_uses_only_sales_plan_mrs(self):
		harness = _RunHarness(self, [], {}, {}, plan_mr_names=[])
		result = harness.run()
		self.assertEqual(result["purchase_orders"], [])
		harness.m["sources"].assert_called_once()


class TestCommentsAndReporting(FrappeTestCase):
	def test_duplicate_comment_is_suppressed(self):
		text = spo._comment_text(["NOSUP: Item NOSUP has no default supplier."])
		with patch(f"{MOD}._latest_supplier_comment", return_value=text), \
				patch(f"{MOD}.frappe.get_doc") as get_doc:
			self.assertFalse(spo._add_comment_once("MR-1", text))
			get_doc.assert_not_called()

	def test_changed_error_set_adds_comment(self):
		text = spo._comment_text(["NOSUP: changed"])
		mr_doc = MagicMock()
		with patch(f"{MOD}._latest_supplier_comment", return_value="URY Supplier Purchase Orders:old"), \
				patch(f"{MOD}.frappe.get_doc", return_value=mr_doc):
			self.assertTrue(spo._add_comment_once("MR-1", text))
		mr_doc.add_comment.assert_called_once_with("Comment", text)

	def test_comment_lines_group_blocked_and_failed_items_by_mr(self):
		result = spo._empty_result("SP-1")
		result["blocked"].append({"material_request": "MR-1", "items": [
			spo._item_entry(_row("R1", "NOSUP"), None, REASON_NO_DEFAULT_SUPPLIER, "no supplier"),
		]})
		lines = spo._comment_lines_by_material_request(result)
		self.assertEqual(lines, {"MR-1": ["NOSUP: no supplier"]})

	def test_report_notifies_only_with_triggered_user(self):
		result = spo._empty_result("SP-1")
		result["exceptions"].append({"type": "no_purchase_order_permission", "message": "no perms"})
		with patch(f"{MOD}._notify_user") as notify, patch(f"{MOD}._add_comment_once"):
			spo._report("SP-1", result, None)
			notify.assert_not_called()
			spo._report("SP-1", result, "buyer@example.com")
			notify.assert_called_once_with("SP-1", result, "buyer@example.com")

	def test_report_never_raises(self):
		result = spo._empty_result("SP-1")
		result["exceptions"].append({"type": "x", "message": "y"})
		with patch(f"{MOD}._notify_user", side_effect=RuntimeError("down")), \
				patch(f"{MOD}.frappe.log_error") as log_error:
			spo._report("SP-1", result, "buyer@example.com")
			log_error.assert_called()

	def test_job_runs_core_then_report(self):
		with patch(f"{MOD}.generate_supplier_purchase_orders_now", return_value={"sales_plan": "SP-1"}) as now, \
				patch(f"{MOD}._report") as report:
			result = run_supplier_purchase_order_job("SP-1", triggered_by="buyer@example.com")
		now.assert_called_once_with("SP-1")
		report.assert_called_once_with("SP-1", {"sales_plan": "SP-1"}, "buyer@example.com")
		self.assertEqual(result, {"sales_plan": "SP-1"})


class TestEnqueue(FrappeTestCase):
	def test_enqueue_uses_job_id_deduplicate_and_after_commit(self):
		with patch(f"{MOD}.frappe.enqueue") as enqueue:
			self.assertTrue(enqueue_supplier_purchase_orders("SP-1"))
		enqueue.assert_called_once()
		args, kwargs = enqueue.call_args
		self.assertEqual(args[0], spo.JOB_METHOD)
		self.assertEqual(kwargs["job_id"], "ury_supplier_po::SP-1")
		self.assertTrue(kwargs["deduplicate"])
		self.assertTrue(kwargs["enqueue_after_commit"])
		self.assertEqual(kwargs["queue"], "default")
		self.assertEqual(kwargs["sales_plan"], "SP-1")

	def test_enqueue_never_raises(self):
		with patch(f"{MOD}.frappe.enqueue", side_effect=RuntimeError("redis down")), \
				patch(f"{MOD}.frappe.log_error") as log_error:
			self.assertFalse(enqueue_supplier_purchase_orders("SP-1"))
		log_error.assert_called_once()

	def test_manual_endpoint_checks_read_permission_and_queues(self):
		with patch(f"{MOD}.frappe.has_permission") as has_permission, \
				patch(f"{MOD}.enqueue_supplier_purchase_orders", return_value=True) as enqueue:
			result = generate_supplier_purchase_orders("SP-1")
		has_permission.assert_called_once_with("URY Sales Plan", "read", "SP-1", throw=True)
		enqueue.assert_called_once_with("SP-1")
		self.assertEqual(result, {"queued": True})


class TestCoreWithOverrides(FrappeTestCase):
	"""``create_draft_purchase_orders_for_material_requests`` called directly."""

	def _suppliers(self):
		return {"SUP-A": _supplier(), "SUP-B": _supplier(), "SUP-HOLD": _supplier(on_hold=1, hold_type="All")}

	def _run(self, harness, mr_names, overrides=None, context=None):
		harness.start()
		return create_draft_purchase_orders_for_material_requests(mr_names, overrides, context)

	def test_override_supplier_replaces_default_for_row(self):
		mr = _mr("MR-1", [_row("R1", "RICE"), _row("R2", "DAL")])
		harness = _RunHarness(self, [mr], {"RICE": "SUP-A", "DAL": "SUP-A"}, self._suppliers())
		result = self._run(harness, ["MR-1"], {"R2": "SUP-B"})

		by_supplier = {args["supplier"]: args["filtered_children"] for _, args, _ in harness.made_pos}
		self.assertEqual(by_supplier, {"SUP-A": ["R1"], "SUP-B": ["R2"]})
		self.assertEqual(len(result["purchase_orders"]), 2)

	def test_override_supplier_on_hold_is_blocked(self):
		mr = _mr("MR-1", [_row("R1", "RICE")])
		harness = _RunHarness(self, [mr], {"RICE": "SUP-A"}, self._suppliers())
		result = self._run(harness, ["MR-1"], {"R1": "SUP-HOLD"})

		self.assertEqual(harness.made_pos, [])
		self.assertEqual(result["blocked"][0]["material_request"], "MR-1")
		item = result["blocked"][0]["items"][0]
		self.assertEqual(item["supplier"], "SUP-HOLD")
		self.assertEqual(item["reason"], REASON_SUPPLIER_ON_HOLD)

	def test_direct_call_returns_same_structure_as_sales_plan_path(self):
		mr = _mr("MR-1", [_row("R1", "RICE")])
		harness = _RunHarness(self, [mr], {"RICE": "SUP-A"}, self._suppliers())
		result = self._run(harness, ["MR-1"], context={"sales_plan": "SP-1"})

		self.assertEqual(set(result), {"sales_plan", "purchase_orders", "blocked", "failures", "exceptions"})
		self.assertEqual(result["sales_plan"], "SP-1")
		self.assertEqual(result["purchase_orders"][0]["material_request"], "MR-1")
		self.assertEqual(result["purchase_orders"][0]["supplier"], "SUP-A")
		harness.m["sources"].assert_not_called()

	def test_second_call_creates_no_duplicate_po(self):
		mr = _mr("MR-1", [_row("R1", "RICE", stock_qty=10)])
		harness = _RunHarness(self, [mr], {"RICE": "SUP-A"}, self._suppliers())
		first = self._run(harness, ["MR-1"])
		self.assertEqual(len(first["purchase_orders"]), 1)

		# The first run left a draft PO covering the full quantity.
		harness.drafts["R1"] = 10
		second = create_draft_purchase_orders_for_material_requests(["MR-1"])
		self.assertEqual(second["purchase_orders"], [])
		self.assertEqual(len(harness.made_pos), 1)
		self.assertFalse(any(po.submitted for _, _, po in harness.made_pos))

	def test_enqueue_for_material_requests_uses_job_key_and_after_commit(self):
		with patch(f"{MOD}.frappe.enqueue") as enqueue:
			self.assertTrue(enqueue_draft_purchase_orders_for_material_requests(
				["MR-1"], {"R1": "SUP-B"}, job_key="RUN-1"))
		args, kwargs = enqueue.call_args
		self.assertEqual(args[0], spo.MR_JOB_METHOD)
		self.assertEqual(kwargs["job_id"], "ury_supplier_po_mr::RUN-1")
		self.assertTrue(kwargs["deduplicate"])
		self.assertTrue(kwargs["enqueue_after_commit"])
		self.assertEqual(kwargs["mr_names"], ["MR-1"])
		self.assertEqual(kwargs["supplier_overrides"], {"R1": "SUP-B"})
