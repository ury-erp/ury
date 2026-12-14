"""Table occupancy release guard and exact-match invoice lookup.

Mock-based: frappe.get_all, frappe.db.set_value and the realtime publish are
patched, so no database is needed.
"""

import unittest
from unittest.mock import patch

import frappe

from ury.ury.doctype.ury_order.ury_order import (
	TABLE_OCCUPANCY_RELEASE_FIELDS,
	TABLE_RELEASE_FIELDS,
	_invoices_holding_table,
	release_tables_without_open_order,
)
from ury.ury.hooks.ury_pos_invoice import release_merged_tables, table_status_delete

ORDER = "ury.ury.doctype.ury_order.ury_order"
HOOK = "ury.ury.hooks.ury_pos_invoice"


def _row(name, restaurant_table=None, custom_merged_tables=None, invoice_printed=0):
	return frappe._dict(
		name=name,
		restaurant_table=restaurant_table,
		custom_merged_tables=custom_merged_tables,
		invoice_printed=invoice_printed,
	)


class TestInvoicesHoldingTable(unittest.TestCase):
	@patch(f"{ORDER}.frappe.get_all")
	def test_matches_table_exactly_and_drops_substring_hits(self, mock_get_all):
		mock_get_all.return_value = [
			_row("A", restaurant_table="T5", custom_merged_tables="T12"),
			_row("B", restaurant_table="T1"),
			_row("C", restaurant_table="T7", custom_merged_tables="T1,T8"),
		]

		names = [row.name for row in _invoices_holding_table("T1")]

		self.assertEqual(names, ["B", "C"])
		filters = mock_get_all.call_args.kwargs["filters"]
		self.assertEqual(filters["docstatus"], 0)
		self.assertNotIn("invoice_printed", filters)
		self.assertEqual(mock_get_all.call_args.kwargs["order_by"], "creation desc")

	@patch(f"{ORDER}.frappe.get_all")
	def test_unprinted_only_adds_invoice_printed_filter_and_exclude_drops_invoice(self, mock_get_all):
		mock_get_all.return_value = [_row("B", restaurant_table="T1"), _row("C", restaurant_table="T1")]

		names = [row.name for row in _invoices_holding_table("T1", exclude=["B"], unprinted_only=True)]

		self.assertEqual(names, ["C"])
		self.assertEqual(mock_get_all.call_args.kwargs["filters"]["invoice_printed"], 0)


class TestReleaseTablesWithoutOpenOrder(unittest.TestCase):
	@patch(f"{ORDER}.publish_table_occupancy_updates")
	@patch(f"{ORDER}.frappe.db.set_value")
	@patch(f"{ORDER}.frappe.get_all")
	def test_keeps_table_occupied_when_another_open_order_holds_it(
		self, mock_get_all, mock_set_value, mock_publish
	):
		mock_get_all.return_value = [_row("Y", restaurant_table="T1")]

		released = release_tables_without_open_order(["T1"], exclude_invoices=["X"])

		mock_set_value.assert_not_called()
		mock_publish.assert_called_once_with([])
		self.assertEqual(released, [])

	@patch(f"{ORDER}.publish_table_occupancy_updates")
	@patch(f"{ORDER}.frappe.db.set_value")
	@patch(f"{ORDER}.frappe.get_all", return_value=[])
	def test_releases_table_without_open_order(self, _mock_get_all, mock_set_value, mock_publish):
		released = release_tables_without_open_order(["T1"], exclude_invoices=["X"])

		mock_set_value.assert_called_once_with(
			"URY Table", "T1", TABLE_RELEASE_FIELDS, update_modified=False
		)
		mock_publish.assert_called_once_with(["T1"])
		self.assertEqual(released, ["T1"])

	@patch(f"{ORDER}.publish_table_occupancy_updates")
	@patch(f"{ORDER}.frappe.db.set_value")
	@patch(f"{ORDER}.frappe.get_all", return_value=[])
	def test_passes_custom_fields_through_to_set_value(self, _mock_get_all, mock_set_value, _mock_publish):
		release_tables_without_open_order(["T1"], fields=TABLE_OCCUPANCY_RELEASE_FIELDS)

		mock_set_value.assert_called_once_with(
			"URY Table", "T1", TABLE_OCCUPANCY_RELEASE_FIELDS, update_modified=False
		)

	@patch(f"{ORDER}.publish_table_occupancy_updates")
	@patch(f"{ORDER}.frappe.db.set_value")
	@patch(f"{ORDER}.frappe.get_all")
	def test_releasing_invoice_does_not_block_its_own_table(self, mock_get_all, mock_set_value, mock_publish):
		mock_get_all.return_value = [_row("X", restaurant_table="T1")]

		released = release_tables_without_open_order(["T1"], exclude_invoices=["X"])

		mock_set_value.assert_called_once()
		mock_publish.assert_called_once_with(["T1"])
		self.assertEqual(released, ["T1"])


class TestReleaseHooks(unittest.TestCase):
	@patch(f"{HOOK}.release_tables_without_open_order")
	def test_release_merged_tables_guards_dine_in_table(self, mock_guard):
		doc = frappe._dict(
			name="X",
			order_type="Dine In",
			restaurant_table="T1",
			custom_merged_pos_invoice=None,
		)

		release_merged_tables(doc)

		mock_guard.assert_called_once_with(
			["T1"], exclude_invoices=["X"], fields=TABLE_OCCUPANCY_RELEASE_FIELDS
		)

	@patch(f"{HOOK}._get_table_group", return_value=["T1", "T2"])
	@patch(f"{HOOK}.release_tables_without_open_order")
	def test_table_status_delete_guards_whole_table_group(self, mock_guard, _mock_group):
		doc = frappe._dict(name="X", restaurant_table="T1")

		table_status_delete(doc, None)

		mock_guard.assert_called_once_with(["T1", "T2"], exclude_invoices=["X"])
