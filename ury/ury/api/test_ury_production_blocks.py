"""Tests for production block windows and demand shares.

Pure tests run without the database. DB tests use real records inside the
BatchTestCase savepoint, so nothing is committed.
"""

import datetime
import unittest

import frappe
from frappe.utils import today

from ury.ury.api import ury_production_blocks as blk
from ury.ury.api.test_ury_batch_service import BatchTestCase
from ury.ury.tests import batch_fixtures as fx


def _block(name, hour, share=0):
	return {"name": name, "due_time": datetime.time(hour, 0), "demand_share_percent": share}


class TestBlockSharesPure(unittest.TestCase):
	def test_block_windows_cover_day(self):
		blocks = [_block("b1", 11), _block("b2", 17), _block("b3", 20)]
		self.assertEqual(
			blk.block_windows(blocks),
			[("b1", 0, 1020), ("b2", 1020, 1200), ("b3", 1200, 1440)],
		)
		self.assertEqual(blk.block_windows([_block("solo", 12)]), [("solo", 0, 1440)])

	def test_split_by_windows(self):
		blocks = [_block("b1", 11), _block("b2", 17), _block("b3", 20)]
		hour_qty = {9: 2, 12: 3, 18: 5, 21: 10}
		self.assertEqual(
			blk.split_by_windows(hour_qty, blocks),
			{"b1": 5, "b2": 5, "b3": 10},
		)

	def test_shares_from_history(self):
		blocks = [_block("b1", 11, 20), _block("b2", 17, 30), _block("b3", 20, 50)]
		shares = blk.shares_from_quantities({"b1": 5, "b2": 5, "b3": 10}, blocks)
		self.assertAlmostEqual(shares["b1"], 0.25)
		self.assertAlmostEqual(shares["b2"], 0.25)
		self.assertAlmostEqual(shares["b3"], 0.5)

		# Net-negative block totals (returns) clamp to 0 before the split.
		shares = blk.shares_from_quantities({"b1": -4, "b2": 4, "b3": 4}, blocks)
		self.assertAlmostEqual(shares["b1"], 0.0)
		self.assertAlmostEqual(shares["b2"], 0.5)
		self.assertAlmostEqual(shares["b3"], 0.5)

	def test_shares_fallback_percent(self):
		blocks = [_block("b1", 11, 30), _block("b2", 17, 70)]
		shares = blk.shares_from_quantities({}, blocks)
		self.assertAlmostEqual(shares["b1"], 0.3)
		self.assertAlmostEqual(shares["b2"], 0.7)

	def test_shares_equal_split(self):
		blocks = [_block("b1", 11, 0), _block("b2", 17, 0)]
		shares = blk.shares_from_quantities({}, blocks)
		self.assertAlmostEqual(shares["b1"], 0.5)
		self.assertAlmostEqual(shares["b2"], 0.5)

	def test_shares_sum_to_one(self):
		blocks = [_block("b1", 11, 1), _block("b2", 17, 1), _block("b3", 20, 1)]
		for qty in ({}, {"b1": 1, "b2": 1, "b3": 1}):
			shares = blk.shares_from_quantities(qty, blocks)
			self.assertAlmostEqual(sum(shares.values()), 1.0, delta=1e-9)
			self.assertAlmostEqual(shares["b1"], 1 / 3, places=6)


class TestBlockSharesDatabase(BatchTestCase):
	def setUp(self):
		super().setUp()
		self.warehouse = fx.warehouse("ZZ-SHARES-TEST")
		self.department = fx.make_department("SHARES", self.warehouse)
		self.b1 = self._make_block(1, "11:00:00", 20)
		self.b2 = self._make_block(2, "17:00:00", 30)
		self.b3 = self._make_block(3, "20:00:00", 50)

	def _make_block(self, sequence, due_time, share):
		return frappe.get_doc(
			{
				"doctype": "URY Production Block",
				"department": self.department,
				"block_name": f"Shares {sequence}",
				"due_time": due_time,
				"sequence": sequence,
				"demand_share_percent": share,
				"enabled": 1,
			}
		).insert(ignore_permissions=True)

	def test_item_without_blocks_uses_first_block(self):
		item = fx.make_item("SHARE-PLAIN")
		fx.make_config(item.name, "PRE_PRODUCED", department=self.department)

		shares = blk.get_block_shares(fx.BRANCH, self.department, item.name, today())
		self.assertEqual(shares, [{"block": self.b1.name, "share": 1.0}])

	def test_item_blocks_fallback_to_percent(self):
		item = fx.make_item("SHARE-SUBSET")
		fx.make_config(
			item.name,
			"PRE_PRODUCED",
			department=self.department,
			production_blocks=[{"production_block": self.b2.name}, {"production_block": self.b3.name}],
		)

		# No sales history for a new item, so the split follows 30 : 50 of the selected blocks.
		shares = blk.get_block_shares(fx.BRANCH, self.department, item.name, today())
		self.assertEqual([row["block"] for row in shares], [self.b2.name, self.b3.name])
		self.assertAlmostEqual(shares[0]["share"], 30 / 80)
		self.assertAlmostEqual(shares[1]["share"], 50 / 80)

	def test_department_without_blocks_returns_empty(self):
		empty_department = fx.make_department("SHARES-EMPTY", self.warehouse)
		item = fx.make_item("SHARE-EMPTY")

		self.assertEqual(blk.get_department_blocks(empty_department), [])
		self.assertEqual(blk.get_block_shares(fx.BRANCH, empty_department, item.name, today()), [])
