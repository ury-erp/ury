"""Lines already on an open order keep the price they were ordered at."""

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.doctype.ury_order.ury_order import _keep_quoted_prices


def _line(item_code, key=None, rate=None):
	return frappe._dict(
		item_code=item_code,
		reservation_line_key=key,
		rate=rate,
		price_list_rate=rate,
		base_price_list_rate=rate,
	)


def _keep(priced, saved):
	previous = [{"item_code": r.item_code, "reservation_line_key": r.reservation_line_key} for r in saved]
	_keep_quoted_prices(priced, previous, saved)
	return [line["rate"] for line in priced]


class TestKeepQuotedPrices(FrappeTestCase):
	def test_saved_line_keeps_its_price_and_new_item_gets_current_price(self):
		priced = [_line("TOAST", "a", 20), _line("COFFEE", "b", 30)]
		self.assertEqual(_keep(priced, [_line("TOAST", "a", 16)]), [16, 30])
		self.assertEqual((priced[0].price_list_rate, priced[0].base_price_list_rate), (16, 16))

	def test_second_line_of_the_same_item_is_priced_now(self):
		priced = [_line("TOAST", "new", 20), _line("TOAST", "a", 20)]
		self.assertEqual(_keep(priced, [_line("TOAST", "a", 16)]), [20, 16])

	def test_line_whose_key_changed_keeps_the_price_of_the_line_it_replaced(self):
		# An edited instruction gives the line a new identity.
		priced = [_line("TOAST", "edited", 20)]
		self.assertEqual(_keep(priced, [_line("TOAST", "a", 16)]), [16])

	def test_saved_lines_of_one_item_keep_their_own_prices(self):
		priced = [_line("TOAST", "b", 25), _line("TOAST", "a", 25)]
		saved = [_line("TOAST", "a", 16), _line("TOAST", "b", 20)]
		self.assertEqual(_keep(priced, saved), [20, 16])
