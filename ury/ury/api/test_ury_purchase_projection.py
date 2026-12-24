# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Tests for the interval purchasing projection engine.

Item.custom_ury_buffer_stock_percent is not guaranteed to be migrated, so the
buffer read is mocked. Consumption netting is tested on the pure helper plus a
mocked query layer.
"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api import ury_purchase_projection as pp

STOCK_ONLY = {"uom": "Kg", "conversion_factor": 1.0, "whole": False, "missing": False, "purchase_uom": None}
PACKET_5KG = {"uom": "Packet", "conversion_factor": 5.0, "whole": True, "missing": False, "purchase_uom": "Packet"}
MISSING = {"uom": "Kg", "conversion_factor": 1.0, "whole": False, "missing": True, "purchase_uom": "Packet"}


def suggest(**overrides):
	args = dict(
		avg_daily_consumption=2,
		interval_days=7,
		lead_time_days=2,
		buffer_percent=10,
		projected_available=5,
		min_order_qty=0,
		fallback_qty=0,
		purchase_uom_config=STOCK_ONLY,
	)
	args.update(overrides)
	return pp.compute_suggestion(**args)


class TestComputeSuggestion(FrappeTestCase):
	def test_basic_numbers(self):
		r = suggest()
		self.assertEqual(r["coverage_days"], 9)
		self.assertAlmostEqual(r["forecast_qty"], 18)
		self.assertAlmostEqual(r["buffer_qty"], 1.8)
		self.assertAlmostEqual(r["target_qty"], 19.8)
		self.assertAlmostEqual(r["net_qty"], 14.8)
		self.assertAlmostEqual(r["suggested_qty"], 14.8)
		self.assertIsNone(r["blocker"])
		self.assertIsNone(r["reason"])

	def test_zero_consumption(self):
		r = suggest(avg_daily_consumption=0, projected_available=0)
		self.assertEqual(r["suggested_qty"], 0)
		self.assertEqual(r["reason"], pp.REASON_NO_CONSUMPTION)

	def test_stock_above_target(self):
		r = suggest(projected_available=50, min_order_qty=10)
		self.assertEqual(r["net_qty"], 0)
		self.assertEqual(r["suggested_qty"], 0)
		self.assertFalse(r["min_order_applied"])
		self.assertEqual(r["reason"], pp.REASON_STOCK_COVERS)

	def test_min_order_qty_applied(self):
		r = suggest(min_order_qty=20)
		self.assertTrue(r["min_order_applied"])
		self.assertAlmostEqual(r["suggested_qty"], 20)

	def test_fallback_is_the_expected_need_without_consumption(self):
		# 10 Packets of 5 = 50 expected, +10% buffer, less 20 in stock = 35 -> 7 Packets.
		r = suggest(avg_daily_consumption=0, fallback_qty=10, projected_available=20, purchase_uom_config=PACKET_5KG)
		self.assertAlmostEqual(r["forecast_qty"], 50)
		self.assertAlmostEqual(r["buffer_qty"], 5)
		self.assertAlmostEqual(r["suggested_qty"], 7)

	def test_fallback_not_rebought_while_stock_covers_it(self):
		r = suggest(avg_daily_consumption=0, fallback_qty=10, projected_available=11)
		self.assertEqual(r["suggested_qty"], 0)
		self.assertEqual(r["reason"], pp.REASON_STOCK_COVERS)

	def test_fallback_ignored_when_there_is_consumption(self):
		self.assertAlmostEqual(suggest(fallback_qty=500)["forecast_qty"], 18)

	def test_min_order_qty_applies_to_fallback(self):
		r = suggest(avg_daily_consumption=0, fallback_qty=1, projected_available=0, min_order_qty=20)
		self.assertAlmostEqual(r["suggested_qty"], 20)

	def test_whole_packet_ceil(self):
		r = suggest(purchase_uom_config=PACKET_5KG)
		self.assertAlmostEqual(r["suggested_qty"], 3)
		self.assertAlmostEqual(r["stock_qty_after_rounding"], 15)
		self.assertEqual(r["purchase_uom"], "Packet")

	def test_missing_conversion_blocker(self):
		for config in (MISSING, None):
			r = suggest(purchase_uom_config=config)
			self.assertEqual(r["blocker"], "purchase_uom_conversion_missing")
			self.assertAlmostEqual(r["suggested_qty"], 14.8)
			self.assertTrue(r["reason"])

	def test_buffer_zero(self):
		r = suggest(buffer_percent=0)
		self.assertEqual(r["buffer_qty"], 0)
		self.assertAlmostEqual(r["target_qty"], 18)
		self.assertAlmostEqual(r["net_qty"], 13)


class TestConsumptionNetting(FrappeTestCase):
	def test_net_consumption(self):
		out = {
			("Stock Entry", "SE-1", "A"): 10.0,  # transfer inside scope
			("Stock Entry", "SE-2", "A"): 4.0,  # transfer out of scope
			("Stock Entry", "SE-3", "B"): 6.0,  # manufacture raw material
			("Sales Invoice", "SI-1", "A"): 3.0,
			("Stock Entry", "SE-4", "A"): 2.0,  # more in than out
		}
		inc = {("Stock Entry", "SE-1", "A"): 10.0, ("Stock Entry", "SE-4", "A"): 5.0}
		self.assertEqual(pp._net_consumption(out, inc), {"A": 7.0, "B": 6.0})

	def test_avg_daily_consumption_uses_both_queries(self):
		calls = []

		def fake(item_codes, scope, start, end, outgoing):
			calls.append(outgoing)
			if outgoing:
				return {("Stock Entry", "SE-1", "A"): 10.0, ("Stock Entry", "SE-2", "A"): 14.0}
			return {("Stock Entry", "SE-1", "A"): 10.0}

		with patch.object(pp, "_scope_voucher_qty", side_effect=fake):
			r = pp.get_avg_daily_consumption(["A", "B"], ["W1"], 7, "2026-12-10")
		self.assertEqual(calls, [True, False])
		self.assertAlmostEqual(r["A"], 2.0)
		self.assertEqual(r["B"], 0.0)

	def test_empty_inputs_run_no_query(self):
		with patch.object(pp, "_scope_voucher_qty") as q:
			self.assertEqual(pp.get_avg_daily_consumption([], ["W1"], 7, "2026-12-10"), {})
			self.assertEqual(pp.get_avg_daily_consumption(["A"], [], 7, "2026-12-10"), {"A": 0.0})
			q.assert_not_called()

	def test_reconciliation_excluded_by_constant(self):
		self.assertIn("Stock Reconciliation", pp.EXCLUDED_VOUCHER_TYPES)

	def test_supplier_returns_excluded_by_constant(self):
		self.assertIn("Purchase Receipt", pp.EXCLUDED_VOUCHER_TYPES)
		self.assertIn("Purchase Invoice", pp.EXCLUDED_VOUCHER_TYPES)

	def test_real_query_runs_read_only(self):
		wh = frappe.db.get_value("Warehouse", {"is_group": 0}, "name")
		if not wh:
			self.skipTest("no warehouse")
		r = pp.get_avg_daily_consumption(["__no_such_item__"], [wh], 28, "2026-12-10")
		self.assertEqual(r, {"__no_such_item__": 0.0})


class TestProjectedAvailable(FrappeTestCase):
	def test_no_inputs(self):
		self.assertEqual(pp.get_projected_available([], ["W"]), {})
		self.assertEqual(pp.get_projected_available(["A"], [])["A"]["projected_available"], 0)

	def test_real_bins_read_only(self):
		row = frappe.db.get_value("Bin", {}, ["item_code", "warehouse"], as_dict=True)
		if not row:
			self.skipTest("no Bin rows")
		r = pp.get_projected_available([row.item_code, "__none__"], [row.warehouse])
		self.assertEqual(r["__none__"]["projected_available"], 0)
		entry = r[row.item_code]
		self.assertAlmostEqual(entry["projected_available"], entry["projected_qty"] - entry["ury_reserved_qty"])

	def test_reservations_subtracted(self):
		with patch.object(pp, "active_ury_reservation_qty_by_item", return_value={"A": 4}):
			r = pp.get_projected_available(["A"], ["W"])
		self.assertEqual(r["A"]["ury_reserved_qty"], 4)
		self.assertEqual(r["A"]["projected_available"], -4)


class TestBuildProjection(FrappeTestCase):
	def _schedule(self, item_codes):
		rows = [
			frappe._dict(item_code=c, supplier="S", uom=None, fallback_qty=0, lead_time_days=2, item_group="G")
			for c in item_codes
		]
		doc = frappe._dict(
			items=rows,
			stock_scope_warehouses=[frappe._dict(warehouse="W1")],
			warehouse="W1",
			company="C",
			consumption_lookback_days=28,
		)
		doc.interval_days_for = lambda row=None: 7
		return doc

	def _run(self, item_codes, consumption, available):
		items = [
			{"name": c, "item_name": c, "item_group": g, "stock_uom": "Kg", "min_order_qty": 0}
			for c, g in item_codes.items()
		]
		counts = {"get_all": 0}

		def get_all(*a, **k):
			counts["get_all"] += 1
			return items

		with (
			patch.object(frappe, "get_all", side_effect=get_all),
			patch.object(pp, "get_item_buffer_percents", return_value={}),
			patch.object(pp, "get_avg_daily_consumption", return_value=consumption) as cons,
			patch.object(pp, "get_projected_available", return_value=available) as avail,
			patch.object(pp, "_purchase_uom_config", return_value=STOCK_ONLY),
		):
			result = pp.build_projection(self._schedule(list(item_codes)), "2026-12-10")
		return result, counts, cons, avail

	def test_sorting_reasons_and_constant_queries(self):
		groups = {"B-item": "Z", "A-item": "Y", "C-item": "Y"}
		stock = lambda v: {"actual_qty": v, "projected_qty": v, "ury_reserved_qty": 0, "projected_available": v}
		result, counts, cons, avail = self._run(
			groups,
			{"A-item": 2.0, "B-item": 0.0, "C-item": 1.0},
			{"A-item": stock(0), "B-item": stock(0), "C-item": stock(500)},
		)
		self.assertEqual([r["item_code"] for r in result], ["A-item", "C-item", "B-item"])
		by = {r["item_code"]: r for r in result}
		self.assertGreater(by["A-item"]["suggested_qty"], 0)
		self.assertEqual(by["C-item"]["reason"], pp.REASON_STOCK_COVERS)
		self.assertEqual(by["B-item"]["reason"], pp.REASON_NO_CONSUMPTION)
		# one Item query and one call each of the batched helpers, regardless of rows
		self.assertEqual(counts["get_all"], 1)
		cons.assert_called_once()
		avail.assert_called_once()

	def test_empty_rows(self):
		self.assertEqual(pp.build_projection(self._schedule([]), "2026-12-10"), [])
