from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

# Captured before any test patches frappe.db.get_value, so drift tests that
# need the real DB lookup (e.g. inside now_datetime()) can still reach it.
_REAL_DB_GET_VALUE = frappe.db.get_value

from ury.ury.api.ury_inventory_projection import (
	get_allocatable_qty,
	project_fg_allocatable,
	project_component_allocatable,
	reconcile_projection,
)

_batch_patch = patch("ury.ury.api.ury_inventory_projection.is_batch_tracked", return_value=False)


def setUpModule():
	# Batch tracking reads Item via the DB, which these tests mock wholesale;
	# batch-aware allocatable qty is covered by test_ury_batch_reservation.
	_batch_patch.start()


def tearDownModule():
	_batch_patch.stop()


class TestGetAllocatableQty(FrappeTestCase):
	@patch("ury.ury.api.ury_inventory_projection.frappe.db.get_value")
	def test_allocatable_qty_from_bin_projected_qty_zero_reservations(self, mock_get_value):
		# Bin.projected_qty=40 minus a stubbed (always-0) reservation qty.
		mock_get_value.return_value = frappe._dict({"actual_qty": 50, "projected_qty": 40})

		result = get_allocatable_qty("URY-FG-ITEM", "Main - URY", "URY Co")

		self.assertEqual(result["bin_actual_qty"], 50)
		self.assertEqual(result["bin_projected_qty"], 40)
		self.assertEqual(result["ury_reservation_qty"], 0)
		self.assertEqual(result["allocatable_qty"], 40)

	@patch("ury.ury.api.ury_inventory_projection.frappe.db.get_value")
	def test_allocatable_qty_missing_bin_returns_zero(self, mock_get_value):
		mock_get_value.return_value = None

		result = get_allocatable_qty("URY-FG-ITEM", "Main - URY", "URY Co")

		self.assertEqual(result["bin_actual_qty"], 0)
		self.assertEqual(result["bin_projected_qty"], 0)
		self.assertEqual(result["allocatable_qty"], 0)


class TestProjectFgAllocatable(FrappeTestCase):
	@patch("ury.ury.api.ury_inventory_projection.frappe.db.get_value")
	def test_fg_allocatable_matches_bin_projected_qty_minus_reservations(self, mock_get_value):
		mock_get_value.return_value = frappe._dict({"actual_qty": 100, "projected_qty": 80})

		result = project_fg_allocatable("URY-CAKE-001", "FG - Kitchen - URY", "URY Co")

		# Reservation stub returns 0, so fg_allocatable == bin_projected_qty.
		self.assertEqual(result["allocatable_qty"], 80)
		self.assertEqual(result["item_code"], "URY-CAKE-001")
		self.assertEqual(result["warehouse"], "FG - Kitchen - URY")


class TestProjectComponentAllocatable(FrappeTestCase):
	"""The batched read (one Bin query, one reservation sum) must equal the per-component read."""

	def _warehouse_with_bins(self):
		warehouse = frappe.db.get_value("Bin", {}, "warehouse", order_by="modified desc")
		if not warehouse:
			self.skipTest("No Bin rows on this site")
		return warehouse

	def test_matches_per_component_reads(self):
		warehouse = self._warehouse_with_bins()
		company = frappe.db.get_value("Warehouse", warehouse, "company")
		items = frappe.get_all("Bin", filters={"warehouse": warehouse}, pluck="item_code", limit=8)
		items.append("URY-NO-SUCH-COMPONENT")

		result = project_component_allocatable(items, warehouse, company)

		self.assertEqual(list(result), items)
		for item in items:
			self.assertEqual(result[item], get_allocatable_qty(item, warehouse, company), item)
		self.assertEqual(result["URY-NO-SUCH-COMPONENT"]["allocatable_qty"], 0)

	def test_duplicate_components_are_deduped(self):
		result = project_component_allocatable(
			["URY-FLOUR", "URY-FLOUR", None], "Component - Kitchen - URY", "URY Co"
		)

		self.assertEqual(list(result.keys()), ["URY-FLOUR"])

	def test_empty_list_runs_no_query(self):
		self.assertEqual(project_component_allocatable([], "Component - Kitchen - URY", "URY Co"), {})


class TestReconcileProjection(FrappeTestCase):
	@patch("ury.ury.api.ury_inventory_projection.frappe.db.get_value")
	def test_no_drift_returns_none(self, mock_get_value):
		mock_get_value.return_value = 25

		result = reconcile_projection("URY-CAKE-001", "FG - Kitchen - URY", "URY Co", cached_qty=25)

		self.assertIsNone(result)

	@patch("ury.ury.api.ury_inventory_projection.frappe.db.get_value")
	def test_drift_detected_when_cached_and_actual_differ(self, mock_get_value):
		# Only stub the Bin lookup; real frappe.db.get_value is still needed
		# internally by now_datetime()/get_system_settings() on the drift path.
		def fake_get_value(doctype, *args, **kwargs):
			if doctype == "Bin":
				return 10
			return _REAL_DB_GET_VALUE(doctype, *args, **kwargs)

		mock_get_value.side_effect = fake_get_value

		result = reconcile_projection("URY-CAKE-001", "FG - Kitchen - URY", "URY Co", cached_qty=25)

		self.assertIsNotNone(result)
		self.assertEqual(result["cached_qty"], 25)
		self.assertEqual(result["actual_qty"], 10)
		self.assertEqual(result["drift"], -15)
		self.assertEqual(result["reason"], "bin_actual_qty_mismatch")
		self.assertIn("as_of", result)

	@patch("ury.ury.api.ury_inventory_projection.frappe.db.get_value")
	def test_missing_bin_treated_as_zero_actual_qty_and_reported_as_drift(self, mock_get_value):
		# No Bin row for this item/warehouse combo -> get_value returns None.
		mock_get_value.return_value = None

		result = reconcile_projection("URY-CAKE-001", "FG - Kitchen - URY", "URY Co", cached_qty=25)

		self.assertIsNotNone(result)
		self.assertEqual(result["actual_qty"], 0)
		self.assertEqual(result["drift"], -25)
		self.assertEqual(result["reason"], "bin_row_missing")

	@patch("ury.ury.api.ury_inventory_projection.frappe.db.get_value")
	def test_missing_bin_with_zero_cached_qty_is_no_drift(self, mock_get_value):
		mock_get_value.return_value = None

		result = reconcile_projection("URY-CAKE-001", "FG - Kitchen - URY", "URY Co", cached_qty=0)

		self.assertIsNone(result)
