import unittest

import frappe
from ury.ury.api.ury_batch_calc import (
	issue_request_qty,
	net_demand,
	production_qty,
	round_up_to_multiple,
	size_production,
	split_whole_number_nets,
	validate_batch_rules,
)


class TestMinimumProductionQty(unittest.TestCase):
	def test_rounding_table_minimum_four(self):
		for net, expected in [(1, 4), (3, 4), (4, 4), (5, 8), (8, 8), (9, 12)]:
			self.assertEqual(production_qty(net, 0, 4), expected, f"net {net}")

	def test_unset_minimum_produces_exact_net_demand(self):
		self.assertEqual(production_qty(5, 0, 0), 5)
		self.assertEqual(production_qty(5, 0, None), 5)
		self.assertEqual(production_qty(7.25, 0, ""), 7.25)

	def test_usable_stock_is_subtracted_first(self):
		self.assertEqual(production_qty(83, 10, 10), 80)
		self.assertEqual(production_qty(60, 70, 10), 0)
		self.assertEqual(net_demand(3, 5), 0)

	def test_mto_golden_sequence(self):
		"""Madhooth, minimum 4: orders 3,1,1,3,5 -> produced 4,0,4,0,8; closing 1,0,3,0,3."""
		stock = 0.0
		produced_seq, closing_seq = [], []
		for order in [3, 1, 1, 3, 5]:
			produced = production_qty(order, stock, 4)
			stock = stock + produced - order
			produced_seq.append(produced)
			closing_seq.append(stock)
		self.assertEqual(produced_seq, [4, 0, 4, 0, 8])
		self.assertEqual(closing_seq, [1, 0, 3, 0, 3])

	def test_decimal_safe_rounding(self):
		self.assertEqual(round_up_to_multiple(0.3, 0.1), 0.3)
		self.assertEqual(round_up_to_multiple(7.8, 5), 10)
		self.assertEqual(round_up_to_multiple(0, 4), 0)
		self.assertEqual(round_up_to_multiple(-2, 4), 0)

	def test_issue_request(self):
		self.assertEqual(issue_request_qty(7.8, 0, 5), 10)
		self.assertEqual(issue_request_qty(7.8, 2.8, 5), 5)
		self.assertEqual(issue_request_qty(7.8, 0, 0), 7.8)


class TestSizeProduction(unittest.TestCase):
	def test_size_production_examples(self):
		expected = {0: 0, 2: 0, 3: 0, 4: 20, 5: 20, 10: 20, 13: 20, 14: 20, 25: 30, 33: 30, 34: 40}
		for demand, final in expected.items():
			result = size_production(demand, 0, 0, 10, 3, 20)
			self.assertEqual(result["final_qty"], final, f"demand {demand}")
		self.assertTrue(size_production(5, 0, 0, 10, 3, 20)["minimum_applied"])
		self.assertFalse(size_production(25, 0, 0, 10, 3, 20)["minimum_applied"])

	def test_size_production_carry_and_stock(self):
		result = size_production(10, 4, 6, 5, 0, 0)
		self.assertEqual(result["net_qty"], 8)
		self.assertEqual(result["rounded_qty"], 10)
		self.assertEqual(result["final_qty"], 10)
		result = size_production(3, 0, 5, 5, 0, 0)
		self.assertEqual(result["net_qty"], 0)
		self.assertEqual(result["rounded_qty"], 0)
		self.assertEqual(result["final_qty"], 0)

	def test_size_production_no_batch(self):
		self.assertEqual(size_production(7.3, 0, 0, 0, 0, 0)["final_qty"], 7.3)
		self.assertEqual(size_production(7.3, 0, 0, 0, 0, 0, whole_number=True)["final_qty"], 8)

	def test_size_production_minimum_only(self):
		result = size_production(2, 0, 0, 0, 0, 6)
		self.assertEqual(result["final_qty"], 6)
		self.assertTrue(result["minimum_applied"])
		result = size_production(0, 0, 0, 0, 0, 6)
		self.assertEqual(result["final_qty"], 0)
		self.assertFalse(result["minimum_applied"])

	def test_size_production_decimal(self):
		self.assertEqual(size_production(7.81, 0, 0, 0.1, 0, 0)["final_qty"], 7.9)


class TestValidateBatchRules(unittest.TestCase):
	def test_validate_batch_rules(self):
		with self.assertRaises(frappe.ValidationError):
			validate_batch_rules(-10, 3, 20)
		with self.assertRaises(frappe.ValidationError):
			validate_batch_rules(10, -3, 20)
		with self.assertRaises(frappe.ValidationError):
			validate_batch_rules(0, 3, 20)
		with self.assertRaises(frappe.ValidationError):
			validate_batch_rules(10, 10, 20)
		with self.assertRaises(frappe.ValidationError):
			validate_batch_rules(2.5, 0, 0, whole_number=True)
		validate_batch_rules(10, 3, 20)
		validate_batch_rules(10, 3, 20, whole_number=True)


class TestSplitWholeNumberNets(unittest.TestCase):
	def test_day_total_stays_whole_across_blocks(self):
		# 23 split 60/40: each block ceils alone (14 + 10 = 24); the excess comes off the last block.
		self.assertEqual(split_whole_number_nets([13.8, 9.2]), [14.0, 9.0])

	def test_equal_split_of_whole_total_is_unchanged(self):
		self.assertEqual(split_whole_number_nets([1, 1, 1]), [1.0, 1.0, 1.0])

	def test_excess_larger_than_last_block_walks_back(self):
		# 1 over two blocks: 0.5 + 0.5 ceils to 1 + 1; the last block gives its unit back.
		self.assertEqual(split_whole_number_nets([0.5, 0.5]), [1.0, 0.0])
		# Three blocks of 0.4 each: total 1.2 ceils to 2; ceils give 1 + 1 + 1 = 3, excess 1.
		self.assertEqual(split_whole_number_nets([0.4, 0.4, 0.4]), [1.0, 1.0, 0.0])

	def test_excess_taken_from_earlier_block_when_last_is_empty(self):
		# Last block has no qty, so the excess comes off the previous block with qty.
		self.assertEqual(split_whole_number_nets([13.8, 9.2, 0]), [14.0, 9.0, 0.0])
		self.assertEqual(split_whole_number_nets([0.5, 0.5, 0]), [1.0, 0.0, 0.0])

	def test_zero_and_negative_blocks_are_empty(self):
		self.assertEqual(split_whole_number_nets([-2, 0]), [0.0, 0.0])
		self.assertEqual(split_whole_number_nets([]), [])

	def test_whole_blocks_pass_through(self):
		self.assertEqual(split_whole_number_nets([4, 6]), [4.0, 6.0])
