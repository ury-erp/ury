# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.doctype.ury_purchase_schedule import ury_purchase_schedule as mod
from ury.ury.doctype.ury_purchase_schedule.ury_purchase_schedule import URYPurchaseSchedule


def make_schedule(**kwargs):
	"""In-memory controller; the doctype tables are not required."""
	doc = URYPurchaseSchedule.__new__(URYPurchaseSchedule)
	values = {
		"doctype": "URY Purchase Schedule",
		"name": None,
		"enabled": 1,
		"company": "Test Co",
		"warehouse": "WH - TC",
		"schedule_type": "Weekly",
		"weekday": "Monday",
		"repeat_every_weeks": 1,
		"interval_days": 0,
		"consumption_lookback_days": 28,
		"stock_scope_warehouses": [],
		"items": [],
	}
	values.update(kwargs)
	items = values.pop("items")
	scope = values.pop("stock_scope_warehouses")
	doc.__dict__.update(values)
	doc.items = [frappe._dict(idx=i + 1, **row) for i, row in enumerate(items)]
	doc.stock_scope_warehouses = [frappe._dict(warehouse=w) for w in scope]

	def append(fieldname, row):
		getattr(doc, fieldname).append(frappe._dict(row))

	doc.append = append
	return doc


class TestURYPurchaseSchedule(FrappeTestCase):
	def test_interval_weekly(self):
		self.assertEqual(make_schedule().interval_days_for(), 7)

	def test_interval_weekly_every_two_weeks_ignores_override(self):
		doc = make_schedule(repeat_every_weeks=2)
		self.assertEqual(doc.interval_days_for(frappe._dict(interval_days_override=3)), 14)

	def test_interval_fixed_days(self):
		doc = make_schedule(schedule_type="Fixed Days", interval_days=30)
		self.assertEqual(doc.interval_days_for(), 30)
		self.assertEqual(doc.interval_days_for(frappe._dict(interval_days_override=0)), 30)

	def test_interval_fixed_days_override(self):
		doc = make_schedule(schedule_type="Fixed Days", interval_days=30)
		self.assertEqual(doc.interval_days_for(frappe._dict(interval_days_override=10)), 10)

	def test_duplicate_item_rows_throw(self):
		doc = make_schedule(items=[{"item_code": "A"}, {"item_code": "A"}])
		with self.assertRaises(frappe.ValidationError):
			doc.validate_duplicate_items()

	def test_weekly_requires_weekday(self):
		with self.assertRaises(frappe.ValidationError):
			make_schedule(weekday=None).validate_schedule()

	def test_weekly_requires_positive_repeat(self):
		with self.assertRaises(frappe.ValidationError):
			make_schedule(repeat_every_weeks=0).validate_schedule()

	def test_fixed_days_requires_interval(self):
		with self.assertRaises(frappe.ValidationError):
			make_schedule(schedule_type="Fixed Days", interval_days=0).validate_schedule()

	def test_bad_lookback_and_override(self):
		with self.assertRaises(frappe.ValidationError):
			make_schedule(consumption_lookback_days=0).validate_schedule()
		doc = make_schedule(
			schedule_type="Fixed Days", interval_days=5, items=[{"item_code": "A", "interval_days_override": -1}]
		)
		with self.assertRaises(frappe.ValidationError):
			doc.validate_schedule()

	def test_valid_schedule_passes(self):
		make_schedule().validate_schedule()

	def test_stock_scope_defaults_to_receiving_warehouse(self):
		doc = make_schedule()
		doc.set_default_stock_scope()
		self.assertEqual([d.warehouse for d in doc.stock_scope_warehouses], ["WH - TC"])

	def test_stock_scope_kept_when_set(self):
		doc = make_schedule(stock_scope_warehouses=["Other - TC"])
		doc.set_default_stock_scope()
		self.assertEqual([d.warehouse for d in doc.stock_scope_warehouses], ["Other - TC"])

	def test_sort_order_and_idx(self):
		doc = make_schedule(
			items=[
				{"item_code": "B", "item_group": "G2"},
				{"item_code": "C", "item_group": "G1"},
				{"item_code": "A", "item_group": "G2"},
			]
		)
		doc.sort_items()
		self.assertEqual([d.item_code for d in doc.items], ["C", "A", "B"])
		self.assertEqual([d.idx for d in doc.items], [1, 2, 3])

	def test_item_defaults_fill_blank_only(self):
		doc = make_schedule(
			items=[
				{"item_code": "A", "supplier": None, "lead_time_days": 0},
				{"item_code": "B", "supplier": "S2", "lead_time_days": 5},
			]
		)
		with patch.object(
			mod.frappe,
			"get_all",
			return_value=[frappe._dict(name="A", item_name="Alpha", item_group="G", lead_time_days=3),
				frappe._dict(name="B", item_name="Beta", item_group="G", lead_time_days=9)],
		), patch.object(
			mod, "get_default_supplier_for_item", return_value="S1"
		) as sup:
			doc.set_item_defaults()
		self.assertEqual((doc.items[0].supplier, doc.items[0].lead_time_days), ("S1", 3))
		self.assertEqual((doc.items[1].supplier, doc.items[1].lead_time_days), ("S2", 5))
		sup.assert_called_once_with("A", "Test Co")

	def test_item_group_fetched_before_sort(self):
		doc = make_schedule(
			items=[
				{"item_code": "B", "supplier": "S", "lead_time_days": 1},
				{"item_code": "A", "supplier": "S", "lead_time_days": 1},
				{"item_code": "C", "supplier": "S", "lead_time_days": 1},
			]
		)
		rows = [
			frappe._dict(name="B", item_name="Beta", item_group="G1", lead_time_days=1),
			frappe._dict(name="A", item_name="Alpha", item_group="G2", lead_time_days=1),
			frappe._dict(name="C", item_name="Gamma", item_group="G1", lead_time_days=1),
		]
		with patch.object(mod.frappe, "get_all", return_value=rows):
			doc.set_item_defaults()
		doc.sort_items()
		self.assertEqual([d.item_code for d in doc.items], ["B", "C", "A"])
		self.assertEqual(doc.items[0].item_name, "Beta")

	def test_conflicts_throw(self):
		doc = make_schedule(items=[{"item_code": "A"}])
		with patch.object(
			URYPurchaseSchedule, "get_conflicting_items", return_value=[frappe._dict(item_code="A", schedule="Other")]
		):
			with self.assertRaises(frappe.ValidationError):
				doc.validate_item_conflicts()

	def test_warehouse_company_mismatch_throws(self):
		doc = make_schedule()
		with patch.object(mod.frappe, "get_all", return_value=[("WH - TC", "Another Co")]):
			with self.assertRaises(frappe.ValidationError):
				doc.validate_warehouse_company()

	def test_get_items_from_item_group_filters(self):
		group = frappe.db.get_value("Item Group", {"is_group": 0}, "name")
		if not group:
			self.skipTest("No Item Group on site")
		rows = mod.get_items_from_item_group(group)
		for r in rows:
			self.assertEqual(r.item_group, group)
