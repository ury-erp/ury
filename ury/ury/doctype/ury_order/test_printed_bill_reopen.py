"""Adding dishes to a printed table bill marks it not printed again."""

from unittest.mock import MagicMock, patch

from frappe.tests.utils import FrappeTestCase

from ury.ury.doctype.ury_order.ury_order import _reopen_printed_bill

MODULE = "ury.ury.doctype.ury_order.ury_order"
SENT = [{"item_code": "Biryani", "qty": 2}]


def _line(item, qty):
    return {"item": item, "qty": qty}


class TestReopenPrintedBill(FrappeTestCase):
    def _reopens(self, items, printed=1, table="T1", other_open=()):
        invoice = MagicMock(invoice_printed=printed, restaurant_table=table, custom_merged_tables=None)
        invoice.name = "INV-1"
        with patch(f"{MODULE}._invoices_holding_table", return_value=list(other_open)):
            _reopen_printed_bill(invoice, SENT, items)
        return invoice.db_set.called

    def test_new_dish_reopens(self):
        self.assertTrue(self._reopens([_line("Biryani", 2), _line("Tea", 1)]))

    def test_higher_quantity_reopens(self):
        self.assertTrue(self._reopens([_line("Biryani", 3)]))

    def test_same_quantity_on_two_lines_stays_printed(self):
        self.assertFalse(self._reopens([_line("Biryani", 1), _line("Biryani", 1)]))

    def test_reduced_order_stays_printed(self):
        self.assertFalse(self._reopens([_line("Biryani", 1)]))

    def test_takeaway_bill_stays_printed(self):
        self.assertFalse(self._reopens([_line("Biryani", 3)], table=None))

    def test_stays_printed_when_the_table_has_another_open_order(self):
        self.assertFalse(self._reopens([_line("Biryani", 3)], other_open=["INV-2"]))

    def test_unprinted_bill_is_left_alone(self):
        self.assertFalse(self._reopens([_line("Biryani", 3)], printed=0))
