from unittest.mock import patch

from frappe.tests.utils import FrappeTestCase

from ury.ury.api.ury_production_context import resolve_production_context

CONFIG_DOCTYPE = "URY Item Production Configuration"


class TestResolveProductionContext(FrappeTestCase):
	def setUp(self):
		super().setUp()
		self.rows = [
			{
				"name": "UIPC-1",
				"item": "ITEM-CAKE",
				"branch": "Branch A",
				"department": "Hot Kitchen",
				"production_unit": "Main Kitchen",
				"production_policy": "Make to Stock",
				"bom": "BOM-001",
				"direct_retail_warehouse": "FG Warehouse - URY",
				"controlled_by_sales_plan": 1,
				"allow_over_plan_sale": 0,
				"availability_mode": "Always",
			},
		]
		self.units = [{"name": "Main Kitchen", "warehouse": "MTO Warehouse - URY", "enabled": 1}]
		self.departments = [
			{"name": "Hot Kitchen", "department_warehouse": "Dept Warehouse - URY", "enabled": 1}
		]

	def _patch_get_all(self, rows=None, units=None, departments=None):
		"""Configuration rows, then the linked production units and departments (one read each)."""
		by_doctype = {
			CONFIG_DOCTYPE: self.rows if rows is None else rows,
			"URY Production Unit": self.units if units is None else units,
			"URY Production Department": self.departments if departments is None else departments,
		}

		def get_all(doctype, *args, **kwargs):
			return [dict(row) for row in by_doctype.get(doctype, [])]

		return patch("ury.ury.api.ury_production_context.frappe.get_all", side_effect=get_all)

	@patch("ury.ury.api.ury_production_context.frappe.db.get_value", return_value="Test Company")
	def test_resolver_normalizes_policy_and_derives_company(self, mock_get_value):
		with self._patch_get_all():
			result = resolve_production_context("ITEM-CAKE", "Branch A")

		self.assertIsNotNone(result)
		self.assertEqual(result.name, "UIPC-1")
		self.assertEqual(result.production_policy, "PRE_PRODUCED")
		self.assertEqual(result.company, "Test Company")
		# D13: PRE_PRODUCED resolves to the department warehouse, not
		# direct_retail_warehouse (which stays DIRECT_RETAIL-only).
		self.assertEqual(result.warehouse, "Dept Warehouse - URY")
		self.assertEqual(result.production_unit_disabled, 0)
		self.assertEqual(result.department_disabled, 0)
		self.assertIn(("Branch", "Branch A", "company"), [c.args for c in mock_get_value.call_args_list])

	@patch("ury.ury.api.ury_production_context.frappe.db.get_value", return_value="Test Company")
	def test_direct_retail_still_uses_direct_retail_warehouse(self, mock_get_value):
		row = dict(self.rows[0], production_policy="DIRECT_RETAIL", department=None, production_unit=None)
		with self._patch_get_all([row]):
			result = resolve_production_context("ITEM-CAKE", "Branch A")

		self.assertEqual(result.production_policy, "DIRECT_RETAIL")
		self.assertEqual(result.warehouse, "FG Warehouse - URY")

	@patch("ury.ury.api.ury_production_context.frappe.db.get_value", return_value="Test Company")
	def test_mto_uses_production_unit_warehouse(self, mock_get_value):
		row = dict(self.rows[0], production_policy="MADE_TO_ORDER")
		with self._patch_get_all([row]):
			result = resolve_production_context("ITEM-CAKE", "Branch A")

		self.assertEqual(result.warehouse, "MTO Warehouse - URY")

	@patch("ury.ury.api.ury_production_context.frappe.db.get_value", return_value="Test Company")
	def test_mto_falls_back_to_department_warehouse(self, mock_get_value):
		row = dict(self.rows[0], production_policy="MADE_TO_ORDER")
		units = [{"name": "Main Kitchen", "warehouse": None, "enabled": 1}]
		with self._patch_get_all([row], units=units):
			result = resolve_production_context("ITEM-CAKE", "Branch A")

		self.assertEqual(result.warehouse, "Dept Warehouse - URY")

	@patch("ury.ury.api.ury_production_context.frappe.db.get_value", return_value="Test Company")
	def test_bundle_returns_product_bundle_field(self, mock_get_value):
		row = dict(self.rows[0], production_policy="BUNDLE", product_bundle="BUNDLE-001", production_unit=None)
		with self._patch_get_all([row]):
			result = resolve_production_context("ITEM-CAKE", "Branch A")

		self.assertEqual(result.production_policy, "BUNDLE")
		self.assertEqual(result.product_bundle, "BUNDLE-001")

	@patch("ury.ury.api.ury_production_context.frappe.db.get_value", return_value="Test Company")
	def test_resolver_derives_disable_flags_from_linked_records(self, mock_get_value):
		"""production_unit_disabled/department_disabled are not real columns
		on this doctype (N2 fix) -- they must be derived live from the
		linked URY Production Unit/URY Production Department's own `enabled`
		field, not read back off the row (any such value on the row, as
		might be injected by a stale/legacy caller, must be ignored)."""
		row = dict(self.rows[0], production_unit_disabled=1, department_disabled=1)
		units = [{"name": "Main Kitchen", "warehouse": "MTO Warehouse - URY", "enabled": 0}]

		with self._patch_get_all([row], units=units):
			result = resolve_production_context("ITEM-CAKE", "Branch A")

		self.assertEqual(result.production_unit_disabled, 1)
		self.assertEqual(result.department_disabled, 0)

	@patch("ury.ury.api.ury_production_context.frappe.db.get_value", return_value="Test Company")
	def test_missing_linked_record_reads_as_disabled(self, mock_get_value):
		with self._patch_get_all(units=[], departments=[]):
			result = resolve_production_context("ITEM-CAKE", "Branch A")

		self.assertEqual(result.production_unit_disabled, 1)
		self.assertEqual(result.department_disabled, 1)

	@patch("ury.ury.api.ury_production_context.frappe.db.get_value", return_value="Test Company")
	def test_resolver_respects_department_filter(self, mock_get_value):
		with self._patch_get_all() as get_all:
			result = resolve_production_context("ITEM-CAKE", "Branch A", department="Hot Kitchen")

		self.assertIsNotNone(result)
		self.assertEqual(result.department, "Hot Kitchen")
		self.assertEqual(result.company, "Test Company")
		config_call = next(c for c in get_all.call_args_list if c.args[0] == CONFIG_DOCTYPE)
		self.assertEqual(config_call.kwargs["filters"]["department"], "Hot Kitchen")
		self.assertIn(("Branch", "Branch A", "company"), [c.args for c in mock_get_value.call_args_list])

	def test_resolver_returns_none_for_missing_or_ambiguous_rows(self):
		with self._patch_get_all([]):
			self.assertIsNone(resolve_production_context("ITEM-CAKE", "Branch A"))

		with self._patch_get_all([self.rows[0], dict(self.rows[0], name="UIPC-2")]):
			self.assertIsNone(resolve_production_context("ITEM-CAKE", "Branch A"))

	def test_resolver_returns_none_without_item_or_branch(self):
		self.assertIsNone(resolve_production_context("", "Branch A"))
		self.assertIsNone(resolve_production_context("ITEM-CAKE", ""))

	@patch("ury.ury.api.ury_production_context.frappe.db.get_value", return_value="Other Company")
	def test_resolver_fails_closed_on_company_mismatch(self, mock_get_value):
		with self._patch_get_all():
			self.assertIsNone(resolve_production_context("ITEM-CAKE", "Branch A", company="Test Company"))

		self.assertIn(("Branch", "Branch A", "company"), [c.args for c in mock_get_value.call_args_list])
