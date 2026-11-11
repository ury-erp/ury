import unittest

from ury.ury.api.ury_batch_calc import issue_request_qty, net_demand, production_qty, round_up_to_multiple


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
