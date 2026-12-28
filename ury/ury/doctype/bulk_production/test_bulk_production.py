"""Tests for bulk_production.py's validation and cost-calculation logic.

Static-review note: written and hand-traced against the mocking pattern used
by `ury/ury/api/test_ury_daily_p_and_l.py` and `ury/ury/hooks/test_ury_bom.py`
(patching `frappe.get_value`/`frappe.db.get_value`/`frappe.throw` directly,
never touching a real database).

Scope decision, per this track's stated mock-vs-IntegrationTestCase split:
`BulkProduction.validate_item()` and `get_total_cost()`/`get_bom_cost()` are
pure validation/arithmetic over already-loaded child rows and BOM lookups --
read-heavy, no writes -- so they're covered here with mocks. The real
write-path methods (`save_stockentry()`/`create_stock_entry()`, which build
and submit a real ERPNext Stock Entry against Warehouse/Company/BOM Item
fixtures) are the financial write-path this doctype owns, and per TRACK.md
Phase 2's explicit split belong under `frappe.tests.IntegrationTestCase`
with real fixtures and a real DB round trip -- NOT attempted in this pass
(see this session's EXECUTION_LOG.md entry: deferred for a follow-up
session with bench time budgeted for real BOM/Warehouse/Stock Entry fixture
setup, not silently skipped).
"""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.doctype.bulk_production.bulk_production import (
	BulkProduction,
	fetch_last_purchase_rate,
	get_bom_cost,
)

MODULE = "ury.ury.doctype.bulk_production.bulk_production"


def _item(item_name="Chicken Base", bom="BOM-001", qty=10, cost=0, tt_cost=0):
	row = frappe._dict(
		{
			"idx": 1,
			"item_name": item_name,
			"bom": bom,
			"qty": qty,
			"cost": cost,
			"tt_cost": tt_cost,
		}
	)
	return row


def _new_doc(items):
	doc = BulkProduction({"doctype": "Bulk Production"})
	doc.bulk_production_items = items
	# BulkProduction.get(...) is BaseDocument.get -- reading a plain
	# attribute set above works fine without a DB round trip.
	return doc


class TestValidateItem(FrappeTestCase):
	def test_negative_qty_raises(self):
		doc = _new_doc([_item(qty=-5)])
		with patch(f"{MODULE}.frappe.get_value", return_value=1):
			with patch(f"{MODULE}.frappe.throw", side_effect=frappe.ValidationError) as mock_throw:
				with self.assertRaises(frappe.ValidationError):
					doc.validate_item()
		self.assertTrue(mock_throw.called)

	def test_zero_qty_is_treated_as_missing_and_raises(self):
		doc = _new_doc([_item(qty=0)])
		with patch(f"{MODULE}.frappe.get_value", return_value=1):
			with patch(f"{MODULE}.frappe.throw", side_effect=frappe.ValidationError):
				with self.assertRaises(frappe.ValidationError):
					doc.validate_item()

	def test_inactive_bom_raises(self):
		doc = _new_doc([_item(qty=5)])
		with patch(f"{MODULE}.frappe.get_value", return_value=0):
			with patch(f"{MODULE}.frappe.throw", side_effect=frappe.ValidationError) as mock_throw:
				with self.assertRaises(frappe.ValidationError):
					doc.validate_item()
		self.assertTrue(mock_throw.called)

	def test_duplicate_item_name_raises(self):
		doc = _new_doc([_item(item_name="Chicken Base", qty=5), _item(item_name="Chicken Base", qty=5)])
		with patch(f"{MODULE}.frappe.get_value", return_value=1):
			with patch(f"{MODULE}.frappe.throw", side_effect=frappe.ValidationError) as mock_throw:
				with self.assertRaises(frappe.ValidationError):
					doc.validate_item()
		self.assertTrue(mock_throw.called)

	def test_valid_unique_items_do_not_raise(self):
		doc = _new_doc(
			[
				_item(item_name="Chicken Base", qty=5),
				_item(item_name="Veg Stock", qty=8),
			]
		)
		with patch(f"{MODULE}.frappe.get_value", return_value=1):
			with patch(f"{MODULE}.frappe.throw") as mock_throw:
				doc.validate_item()
		mock_throw.assert_not_called()

	def test_multiple_issues_on_same_row_are_all_reported(self):
		# qty=-5 on a row whose BOM is also inactive -> both a "must be
		# positive" and a "BOM not active" message for the same idx.
		doc = _new_doc([_item(qty=-5)])
		with patch(f"{MODULE}.frappe.get_value", return_value=0):
			with patch(f"{MODULE}.frappe.throw", side_effect=frappe.ValidationError) as mock_throw:
				with self.assertRaises(frappe.ValidationError):
					doc.validate_item()
		args, kwargs = mock_throw.call_args
		error_list = args[0]
		self.assertEqual(len(error_list), 2)
		self.assertTrue(kwargs.get("as_list"))


class TestGetTotalCost(FrappeTestCase):
	def test_precomputed_cost_is_summed_without_bom_lookup(self):
		doc = _new_doc([_item(cost=5, tt_cost=50), _item(cost=3, tt_cost=30)])
		with patch(f"{MODULE}.frappe.db.get_value") as mock_get_value:
			total = doc.get_total_cost()
		mock_get_value.assert_not_called()
		self.assertEqual(total, 80)

	def test_missing_cost_is_derived_from_bom_total_cost_and_quantity(self):
		item = _item(cost=0, qty=10)

		def _get_value(doctype, name, fieldname):
			return {"total_cost": 100, "quantity": 5}[fieldname]

		doc = _new_doc([item])
		with patch(f"{MODULE}.frappe.db.get_value", side_effect=_get_value):
			total = doc.get_total_cost()
		# bom_cost = 100 / 5 = 20; tt_cost = qty(10) * cost(20) = 200
		self.assertEqual(item.cost, 20)
		self.assertEqual(item.tt_cost, 200)
		self.assertEqual(total, 200)


class TestGetBomCost(FrappeTestCase):
	def test_returns_total_cost_divided_by_quantity(self):
		def _get_value(doctype, name, fieldname):
			return {"total_cost": 60, "quantity": 3}[fieldname]

		with patch(f"{MODULE}.frappe.db.get_value", side_effect=_get_value):
			self.assertEqual(get_bom_cost("BOM-001"), 20)


class TestFetchLastPurchaseRate(FrappeTestCase):
	def test_delegates_to_frappe_db_get_value(self):
		with patch(f"{MODULE}.frappe.db.get_value", return_value=12.5) as mock_get_value:
			result = fetch_last_purchase_rate("ITEM-001")
		mock_get_value.assert_called_once_with("Item", "ITEM-001", "last_purchase_rate")
		self.assertEqual(result, 12.5)


class TestCreateStockEntryExemptsManufactureEnforcement(FrappeTestCase):
	"""create_stock_entry() must mark the Stock Entry it builds as exempt from
	ury_manufacture_enforcement.validate_manufacture_requires_work_order --
	this doctype hand-builds a work_order-less Manufacture Stock Entry by
	design (see that module's docstring), so it sets
	flags.ignore_manufacture_enforcement=True before insert(). Mocked per this
	file's stated scope decision (no real Stock Entry DB round trip here);
	the real write path stays deferred to the IntegrationTestCase follow-up.
	"""

	def test_flag_is_set_before_insert(self):
		doc = _new_doc([])
		doc.creation = "2026-01-01 00:00:00.000000"
		doc.posting_date = "2026-01-01"
		doc.branch = "Main"
		doc.company = "URY"
		doc.warehouse = "WH-1"

		mock_stock_entry = MagicMock()
		mock_stock_entry.items = []
		insert_order = []
		mock_stock_entry.insert.side_effect = lambda: insert_order.append(
			mock_stock_entry.flags.ignore_manufacture_enforcement
		)

		with patch(f"{MODULE}.frappe.new_doc", return_value=mock_stock_entry):
			with patch(f"{MODULE}.frappe.db.get_value", side_effect=lambda *a, **k: 1):
				with patch(f"{MODULE}.frappe.get_all", return_value=[]):
					with patch(f"{MODULE}.get_incoming_rate", return_value=1):
						with patch(f"{MODULE}.get_bom_cost", return_value=1):
							doc.create_stock_entry("BOM-001", 5, 5)

		# The flag must be True by the time insert() is called, not set
		# (or left unset) only afterwards.
		self.assertEqual(insert_order, [True])
		mock_stock_entry.submit.assert_called_once()


class TestEnqueueSaveStockentry(FrappeTestCase):
	"""Queue-vs-inline dispatch logic in enqueue_save_stockentry() -- pure branching on row count, no real Stock
	Entry writes here (those are covered by save_stockentry/create_stock_entry
	directly, deferred to the IntegrationTestCase follow-up noted above).
	"""

	def test_ten_or_more_items_are_queued_not_run_inline(self):
		items = [_item(item_name=f"Item {i}") for i in range(10)]
		doc = _new_doc(items)
		doc.name = "BP-0001"
		with patch(f"{MODULE}.frappe.db.set_value") as mock_set_value:
			with patch(f"{MODULE}.frappe.enqueue") as mock_enqueue:
				with patch.object(doc, "save_stockentry") as mock_inline:
					doc.enqueue_save_stockentry()
		mock_enqueue.assert_called_once()
		mock_inline.assert_not_called()
		self.assertEqual(doc.status, "Queued")
		mock_set_value.assert_called_once_with(
			"Bulk Production", "BP-0001", "status", "Queued", update_modified=False
		)

	def test_fewer_than_ten_items_run_inline(self):
		items = [_item(item_name=f"Item {i}") for i in range(3)]
		doc = _new_doc(items)
		doc.name = "BP-0002"
		with patch(f"{MODULE}.frappe.enqueue") as mock_enqueue:
			with patch.object(doc, "save_stockentry") as mock_inline:
				doc.enqueue_save_stockentry()
		mock_enqueue.assert_not_called()
		mock_inline.assert_called_once()


class TestCancel(FrappeTestCase):
	"""Cancel must go through Stock Entry.cancel(), which reverses the stock and
	GL entries; writing docstatus directly leaves them live."""

	def _cancel(self, stock_entries):
		doc = _new_doc([])
		doc.production_items = [frappe._dict(stock_entry=name) for name in stock_entries]
		with patch(f"{MODULE}.frappe.get_doc", side_effect=lambda _, name: stock_entries[name]):
			with patch(f"{MODULE}.frappe.db.set_value") as mock_set_value:
				with patch.object(doc, "db_set") as mock_db_set:
					doc.on_cancel()
		mock_set_value.assert_not_called()
		return mock_db_set

	def test_submitted_stock_entries_are_cancelled_newest_first(self):
		cancelled = []
		entries = {name: MagicMock(docstatus=1) for name in ("STE-1", "STE-2")}
		for name, entry in entries.items():
			entry.cancel.side_effect = lambda name=name: cancelled.append(name)

		mock_db_set = self._cancel(entries)

		self.assertEqual(cancelled, ["STE-2", "STE-1"])
		mock_db_set.assert_called_once_with("status", "Cancelled")

	def test_already_cancelled_stock_entry_is_skipped(self):
		entry = MagicMock(docstatus=2)
		self._cancel({"STE-1": entry})
		entry.cancel.assert_not_called()

	def test_failure_to_cancel_a_stock_entry_blocks_the_cancel(self):
		entry = MagicMock(docstatus=1)
		entry.cancel.side_effect = frappe.ValidationError
		with self.assertRaises(frappe.ValidationError):
			self._cancel({"STE-1": entry})


class TestIngredientQuantity(FrappeTestCase):
	"""Real Stock Entries: ingredients leave stock in the stock unit, whatever unit the recipe uses."""

	def setUp(self):
		self.company = frappe.db.get_value("Company", {"stock_adjustment_account": ["is", "set"]})
		self.warehouse = frappe.db.get_value(
			"Warehouse", {"company": self.company, "is_group": 0, "disabled": 0}
		)
		self.branch = frappe.db.get_value("Branch", {})
		self.suffix = frappe.generate_hash(length=6)
		self.onion = self.make_item("Onion", "Kg", [{"uom": "Gram", "conversion_factor": 0.001}])
		self.curry = self.make_item("Curry", "Nos")
		self.receive(self.onion, 2)

	def make_item(self, name, stock_uom, uoms=None):
		item = frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": f"PROD02 {name} {self.suffix}",
				"item_group": frappe.db.get_value("Item Group", {"is_group": 0}),
				"stock_uom": stock_uom,
				"uoms": uoms or [],
			}
		)
		return item.insert().name

	def receive(self, item_code, qty):
		receipt = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Receipt",
				"company": self.company,
				"branch": self.branch,
				"items": [
					{"item_code": item_code, "qty": qty, "basic_rate": 40, "t_warehouse": self.warehouse}
				],
			}
		)
		receipt.insert()
		receipt.submit()

	def onion_left_after(self, recipe_qty, uom, bom_qty=1, produce=10):
		bom = frappe.get_doc(
			{
				"doctype": "BOM",
				"item": self.curry,
				"quantity": bom_qty,
				"company": self.company,
				"currency": frappe.get_cached_value("Company", self.company, "default_currency"),
				"items": [{"item_code": self.onion, "qty": recipe_qty, "uom": uom}],
			}
		)
		bom.insert()
		bom.submit()

		doc = frappe.get_doc(
			{
				"doctype": "Bulk Production",
				"posting_date": frappe.utils.nowdate(),
				"company": self.company,
				"branch": self.branch,
				"warehouse": self.warehouse,
				"bulk_production_items": [{"bom": bom.name, "qty": produce}],
			}
		)
		doc.insert()
		doc.submit()
		self.assertEqual(doc.status, "Submitted", doc.error)
		return frappe.db.get_value(
			"Bin", {"item_code": self.onion, "warehouse": self.warehouse}, "actual_qty"
		)

	def test_recipe_in_grams_consumes_kilograms(self):
		self.assertEqual(self.onion_left_after(150, "Gram"), 0.5)

	def test_recipe_in_the_stock_unit_is_unchanged(self):
		self.assertEqual(self.onion_left_after(0.15, "Kg"), 0.5)

	def test_recipe_for_several_pieces_is_scaled(self):
		self.assertEqual(self.onion_left_after(750, "Gram", bom_qty=5), 0.5)


class TestFinishedItemCost(FrappeTestCase):
	"""Real Stock Entries: the finished item carries the cost of what was issued."""

	def setUp(self):
		self.company = frappe.db.get_value(
			"Company", {"enable_perpetual_inventory": 1, "stock_adjustment_account": ["is", "set"]}
		)
		self.warehouse = frappe.db.get_value("Warehouse", {"company": self.company, "is_group": 0, "disabled": 0})
		self.branch = frappe.db.get_value("Branch", {})
		suffix = frappe.generate_hash(length=6)
		self.tomato = self.make_item(f"PROD03 Tomato {suffix}")
		self.sauce = self.make_item(f"PROD03 Sauce {suffix}")

		self.receive(rate=40)
		self.bom = frappe.get_doc(
			{
				"doctype": "BOM",
				"item": self.sauce,
				"quantity": 10,
				"company": self.company,
				"currency": frappe.get_cached_value("Company", self.company, "default_currency"),
				"items": [{"item_code": self.tomato, "qty": 10}],
			}
		)
		self.bom.insert()
		self.bom.submit()

	def make_item(self, item_code):
		return (
			frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": item_code,
					"item_group": frappe.db.get_value("Item Group", {"is_group": 0}),
					"stock_uom": "Kg",
					"valuation_method": "Moving Average",
				}
			)
			.insert()
			.name
		)

	def receive(self, rate):
		receipt = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Receipt",
				"company": self.company,
				"branch": self.branch,
				"items": [
					{"item_code": self.tomato, "qty": 20, "basic_rate": rate, "t_warehouse": self.warehouse}
				],
			}
		)
		receipt.insert()
		receipt.submit()

	def produce(self, qty=10):
		doc = frappe.get_doc(
			{
				"doctype": "Bulk Production",
				"posting_date": frappe.utils.nowdate(),
				"company": self.company,
				"branch": self.branch,
				"warehouse": self.warehouse,
				"bulk_production_items": [{"bom": self.bom.name, "qty": qty}],
			}
		)
		doc.insert()
		doc.submit()
		self.assertEqual(doc.status, "Submitted")
		return doc

	def stock_value(self, doc, item_code):
		return frappe.db.get_value(
			"Stock Ledger Entry",
			{"voucher_no": doc.production_items[0].stock_entry, "item_code": item_code},
			"stock_value_difference",
		)

	def test_finished_item_takes_the_current_ingredient_cost(self):
		self.receive(rate=80)  # the average is now 60, the BOM still says 40
		doc = self.produce()

		self.assertEqual(self.stock_value(doc, self.tomato), -600)
		self.assertEqual(self.stock_value(doc, self.sauce), 600)
		self.assertFalse(frappe.db.exists("GL Entry", {"voucher_no": doc.production_items[0].stock_entry}))

	def test_form_shows_the_posted_cost(self):
		self.receive(rate=80)
		doc = self.produce(qty=5)
		doc.reload()

		self.assertEqual(doc.bulk_production_items[0].cost, 60)
		self.assertEqual(doc.bulk_production_items[0].tt_cost, 300)
		self.assertEqual(doc.total_cost, 300)

	def test_operating_cost_is_added(self):
		self.bom.db_set("base_operating_cost", 50)
		doc = self.produce(qty=5)

		self.assertEqual(self.stock_value(doc, self.sauce), 225)
