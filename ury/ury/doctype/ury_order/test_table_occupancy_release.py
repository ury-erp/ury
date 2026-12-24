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
	_has_open_pos_invoices_for_cluster,
	_invoices_holding_table,
	cancel_order,
	release_tables_without_open_order,
	table_transfer,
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


class _Stop(Exception):
	"""Ends a call once the step under test has run."""


class TestHasOpenInvoicesForCluster(unittest.TestCase):
	@patch(f"{ORDER}.frappe.get_all")
	def test_a_merged_partner_named_like_the_table_does_not_hold_it(self, mock_get_all):
		# T1's order is merged with T32; the prefilter LIKE '%T3%' also returns it.
		mock_get_all.return_value = [_row("A", restaurant_table="T1", custom_merged_tables="T32")]

		self.assertFalse(_has_open_pos_invoices_for_cluster(["T3"]))
		self.assertTrue(_has_open_pos_invoices_for_cluster(["T32"]))
		self.assertEqual(mock_get_all.call_args.kwargs["filters"]["invoice_printed"], 0)


def _transfer_docs(open_invoice="A", invoice_table="T4"):
	docs = {
		("URY Table", "T4"): frappe._dict(name="T4", branch="B1", occupied=1),
		("URY Table", "T5"): frappe._dict(name="T5", branch="B1", occupied=0, restaurant_room="R1"),
		("POS Invoice", open_invoice): frappe._dict(
			name=open_invoice, pos_profile="P1", creation="2026-01-01", restaurant_table=invoice_table
		),
		("POS Profile", "P1"): frappe._dict(role_allowed_for_table_transfer=[]),
	}
	return lambda doctype, name: docs[(doctype, name)]


@patch("ury.ury.api.table_reservation.check_table_reservation", return_value=None)
@patch(f"{ORDER}._get_merge_cluster", return_value=(["T4"], {}))
@patch(f"{ORDER}._has_role", return_value=True)
@patch(f"{ORDER}.frappe.has_permission", return_value=True)
@patch(f"{ORDER}.frappe.get_doc", side_effect=_transfer_docs())
class TestTableTransferRelease(unittest.TestCase):
	@patch(f"{ORDER}.release_tables_without_open_order", side_effect=_Stop)
	@patch(f"{ORDER}.frappe.db.set_value")
	def test_old_table_is_released_only_through_the_open_order_guard(self, mock_set_value, mock_guard, *_):
		with self.assertRaises(_Stop):
			table_transfer("T4", "T5", "A")

		mock_guard.assert_called_once_with(
			["T4"], exclude_invoices=["A"], fields=TABLE_OCCUPANCY_RELEASE_FIELDS
		)
		freed = [c for c in mock_set_value.call_args_list if c.args[:2] == ("URY Table", "T4")]
		self.assertEqual(freed, [], "T4 was set free without checking for another open order")


@patch("ury.ury.api.table_reservation.check_table_reservation", return_value=None)
@patch(f"{ORDER}._get_merge_cluster", return_value=(["T4"], {}))
@patch(f"{ORDER}._has_role", return_value=True)
@patch(f"{ORDER}.frappe.has_permission", return_value=True)
@patch(f"{ORDER}.frappe.get_doc", side_effect=_transfer_docs(invoice_table="T9"))
class TestTableTransferSourceTable(unittest.TestCase):
	@patch(f"{ORDER}.frappe.db.set_value")
	def test_order_that_is_not_on_the_source_table_is_rejected(self, mock_set_value, *_):
		# "A" sits on T9; the request says it is moving from T4 to the free T5.
		with self.assertRaisesRegex(frappe.ValidationError, "is not on table"):
			table_transfer("T4", "T5", "A")

		mock_set_value.assert_not_called()


@patch(f"{ORDER}.cancel_kot", side_effect=_Stop)
@patch(f"{ORDER}._get_table_group", return_value=["T4"])
@patch(f"{ORDER}.frappe.has_permission", return_value=True)
@patch(
	f"{ORDER}.frappe.get_doc",
	return_value=frappe._dict(name="A", restaurant_table="T4", custom_merged_tables=None, branch="B1"),
)
class TestCancelOrderRelease(unittest.TestCase):
	@patch(f"{ORDER}.release_merge_cluster_tables")
	@patch(f"{ORDER}._invoices_holding_table", return_value=[_row("B", restaurant_table="T4")])
	def test_table_stays_occupied_while_another_open_order_holds_it(self, mock_holding, mock_release, *_):
		with self.assertRaises(_Stop):
			cancel_order("A", "wrong bill")

		mock_holding.assert_called_once_with("T4", exclude=["A"], unprinted_only=True)
		mock_release.assert_not_called()

	@patch(f"{ORDER}.release_merge_cluster_tables")
	@patch(f"{ORDER}._invoices_holding_table", return_value=[])
	def test_table_is_released_when_no_other_order_holds_it(self, _mock_holding, mock_release, *_):
		with self.assertRaises(_Stop):
			cancel_order("A", "wrong bill")

		mock_release.assert_called_once_with(["T4"], commit=False)
