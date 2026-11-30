import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api.ury_production_settings import (
	auto_production_plan_enabled,
	get_manufacture_trigger_time,
	get_store_warehouse,
)


DOCTYPE = "URY Production Settings"


class TestURYProductionSettings(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.set_single_value(DOCTYPE, "store_warehouse", None)
		frappe.db.set_single_value(DOCTYPE, "enable_auto_production_plan", 0)
		frappe.db.set_single_value(DOCTYPE, "manufacture_trigger_time", None)

	def tearDown(self):
		frappe.db.set_single_value(DOCTYPE, "store_warehouse", None)
		frappe.db.set_single_value(DOCTYPE, "enable_auto_production_plan", 0)
		frappe.db.set_single_value(DOCTYPE, "manufacture_trigger_time", None)
		frappe.set_user("Administrator")

	def test_defaults_are_falsy(self):
		self.assertFalse(get_store_warehouse())
		self.assertFalse(auto_production_plan_enabled())
		self.assertEqual(get_manufacture_trigger_time(), "On KOT Serve")

	def test_get_store_warehouse_reads_configured_value(self):
		frappe.db.set_single_value(DOCTYPE, "store_warehouse", "Stores - URY")
		self.assertEqual(get_store_warehouse(), "Stores - URY")

	def test_auto_production_plan_enabled_reads_configured_value(self):
		frappe.db.set_single_value(DOCTYPE, "enable_auto_production_plan", 1)
		self.assertTrue(auto_production_plan_enabled())

	def test_auto_production_plan_enabled_is_boolean(self):
		frappe.db.set_single_value(DOCTYPE, "enable_auto_production_plan", 0)
		self.assertIs(auto_production_plan_enabled(), False)
		frappe.db.set_single_value(DOCTYPE, "enable_auto_production_plan", 1)
		self.assertIs(auto_production_plan_enabled(), True)

	def test_manufacture_trigger_time_reads_configured_values(self):
		frappe.db.set_single_value(DOCTYPE, "manufacture_trigger_time", "On KOT Create")
		self.assertEqual(get_manufacture_trigger_time(), "On KOT Create")

		frappe.db.set_single_value(DOCTYPE, "manufacture_trigger_time", "On Bill Print")
		self.assertEqual(get_manufacture_trigger_time(), "On Bill Print")

		frappe.db.set_single_value(DOCTYPE, "manufacture_trigger_time", "On KOT Serve")
		self.assertEqual(get_manufacture_trigger_time(), "On KOT Serve")

	def test_manufacture_trigger_time_normalizes_case(self):
		frappe.db.set_single_value(DOCTYPE, "manufacture_trigger_time", "on kot create")
		self.assertEqual(get_manufacture_trigger_time(), "On KOT Create")

		frappe.db.set_single_value(DOCTYPE, "manufacture_trigger_time", "on bill print")
		self.assertEqual(get_manufacture_trigger_time(), "On Bill Print")

		frappe.db.set_single_value(DOCTYPE, "manufacture_trigger_time", "on kot serve")
		self.assertEqual(get_manufacture_trigger_time(), "On KOT Serve")





class TestProcurementSettings(FrappeTestCase):
	FIELDS = ("purchase_request_warehouse", "use_store_stock_before_purchase", "enable_auto_supplier_wise_purchase_order")

	def setUp(self):
		frappe.set_user("Administrator")
		self._saved = {f: frappe.db.get_single_value(DOCTYPE, f) for f in self.FIELDS}

	def tearDown(self):
		for field, value in self._saved.items():
			frappe.db.set_single_value(DOCTYPE, field, value)

	def test_defaults_keep_existing_behaviour(self):
		from ury.ury.api.ury_production_settings import (
			auto_supplier_wise_purchase_order_enabled,
			purchase_request_warehouse_mode,
			use_store_stock_before_purchase,
		)

		for field in self.FIELDS:
			frappe.db.set_single_value(DOCTYPE, field, None)
		self.assertEqual(purchase_request_warehouse_mode(), "Store")
		self.assertTrue(use_store_stock_before_purchase())
		self.assertFalse(auto_supplier_wise_purchase_order_enabled())

	def test_configured_values_are_read_at_runtime(self):
		from ury.ury.api.ury_production_settings import (
			auto_supplier_wise_purchase_order_enabled,
			purchase_request_warehouse_mode,
			use_store_stock_before_purchase,
		)

		frappe.db.set_single_value(DOCTYPE, "purchase_request_warehouse", "Department Warehouse")
		frappe.db.set_single_value(DOCTYPE, "use_store_stock_before_purchase", 0)
		frappe.db.set_single_value(DOCTYPE, "enable_auto_supplier_wise_purchase_order", 1)
		self.assertEqual(purchase_request_warehouse_mode(), "Department")
		self.assertFalse(use_store_stock_before_purchase())
		self.assertTrue(auto_supplier_wise_purchase_order_enabled())
