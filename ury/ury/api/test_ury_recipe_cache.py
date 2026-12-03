# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# See license.txt

"""Redis recipe cache, configured BOM rule and per-request production context memo.

tracks/sa-sync-order-performance (Plan v3). Tests that touch Redis turn the cache
on with `frappe.flags.ury_recipe_cache_in_test` and delete the keys they use.
Site data: the tests use an active MADE_TO_ORDER configuration with a BOM and
skip when the site has none.
"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api import ury_recipe_cache as rc
from ury.ury.api.ury_bom_compiler import _explode_bom_components, _resolve_active_bom, compile_bom_vector
from ury.ury.api.ury_production_context import production_context_memo, resolve_production_context

IPC = "URY Item Production Configuration"


def _mto_configs(limit=10):
	return frappe.get_all(
		IPC,
		filters={"production_policy": "MADE_TO_ORDER", "active": 1, "bom": ["is", "set"]},
		fields=["name", "item", "branch", "bom"],
		limit=limit,
	)


def _deactivate_bom(test, bom):
	# FrappeTestCase rolls back per class, not per test: restore for the next test.
	frappe.db.set_value("BOM", bom, "is_active", 0, update_modified=False)
	test.addCleanup(frappe.db.set_value, "BOM", bom, "is_active", 1, update_modified=False)


class RecipeCacheTestCase(FrappeTestCase):
	def setUp(self):
		frappe.flags.ury_recipe_cache_in_test = True
		self._keys = []

	def tearDown(self):
		frappe.flags.ury_recipe_cache_in_test = False
		for key in self._keys:
			frappe.cache.delete_value(key)

	def _use_bom_key(self, bom):
		key = rc._bom_key(bom)
		self._keys.append(key)
		frappe.cache.delete_value(key)
		return key

	def _config(self):
		configs = _mto_configs(1)
		if not configs:
			self.skipTest("No active MADE_TO_ORDER configuration with a BOM on this site")
		return configs[0]


class TestBomVectorCache(RecipeCacheTestCase):
	def test_cached_vector_equals_database_explosion(self):
		configs = _mto_configs()
		if not configs:
			self.skipTest("No active MADE_TO_ORDER configuration with a BOM on this site")
		for config in configs:
			key = self._use_bom_key(config.bom)
			first = rc.get_bom_vector(config.bom)
			self.assertTrue(rc.is_usable(first), config.bom)
			self.assertEqual(frappe.cache.get_value(key), first)

			components, source = _explode_bom_components(config.bom, 1)
			expected = [
				{"component_item": code, "qty_per_unit": part["qty"], "stock_uom": part["stock_uom"]}
				for code, part in sorted(components.items())
			]
			self.assertEqual(first["components"], expected, config.bom)
			self.assertEqual(first["source"], source)

	def test_hit_runs_no_bom_query(self):
		config = self._config()
		self._use_bom_key(config.bom)
		rc.get_bom_vector(config.bom)

		with patch("ury.ury.api.ury_bom_compiler.build_bom_entries") as build:
			entry = rc.get_bom_vector(config.bom)

		build.assert_not_called()
		self.assertTrue(rc.is_usable(entry))

	def test_compile_with_configured_bom_scales_cached_vector(self):
		config = self._config()
		self._use_bom_key(config.bom)
		company = frappe.db.get_value("Branch", config.branch, "company")

		result = compile_bom_vector(config.item, 3, company, bom=config.bom)

		self.assertEqual(result["bom"], config.bom)
		for row in result["components"]:
			self.assertAlmostEqual(row["qty"], row["qty_per_unit"] * 3)

	def test_inactive_bom_is_rejected_and_not_cached(self):
		config = self._config()
		key = self._use_bom_key(config.bom)
		_deactivate_bom(self, config.bom)

		entry = rc.get_bom_vector(config.bom)

		self.assertFalse(rc.is_usable(entry))
		self.assertIsNone(frappe.cache.get_value(key))
		with self.assertRaises(frappe.ValidationError):
			compile_bom_vector(config.item, 1, None, bom=config.bom)

	def test_bom_of_another_item_is_rejected(self):
		config = self._config()
		self._use_bom_key(config.bom)
		with self.assertRaises(frappe.ValidationError):
			compile_bom_vector("URY-NOT-THIS-ITEM", 1, None, bom=config.bom)

	def test_without_bom_uses_active_default_bom(self):
		config = self._config()
		company = frappe.db.get_value("Branch", config.branch, "company")
		default_bom = _resolve_active_bom(config.item, company)
		self._use_bom_key(default_bom)

		self.assertEqual(compile_bom_vector(config.item, 1, company)["bom"], default_bom)


class TestRecipeCacheInvalidation(RecipeCacheTestCase):
	def _cached(self):
		config = self._config()
		key = self._use_bom_key(config.bom)
		rc.get_bom_vector(config.bom)
		self.assertIsNotNone(frappe.cache.get_value(key))
		return config, key

	def test_hooks_are_registered(self):
		doc_events = frappe.get_hooks("doc_events")
		path = "ury.ury.api.ury_recipe_cache."
		self.assertIn(path + "on_bom_cancel", doc_events["BOM"]["on_cancel"])
		self.assertIn(path + "on_bom_update_after_submit", doc_events["BOM"]["on_update_after_submit"])
		self.assertIn(path + "on_bom_update_log_change", doc_events["BOM Update Log"]["on_change"])
		self.assertIn(path + "on_product_bundle_change", doc_events["Product Bundle"]["on_update"])
		self.assertIn(path + "on_product_bundle_change", doc_events["Product Bundle"]["on_trash"])
		self.assertIn(path + "on_production_config_change", doc_events[IPC]["on_update"])

	def test_cancel_clears_the_bom(self):
		config, key = self._cached()
		rc.on_bom_cancel(frappe._dict(name=config.bom))
		self.assertIsNone(frappe.cache.get_value(key))

	def test_deactivate_clears_the_bom_and_other_edits_do_not(self):
		config, key = self._cached()
		rc.on_bom_update_after_submit(frappe._dict(name=config.bom, is_active=1))
		self.assertIsNotNone(frappe.cache.get_value(key))

		rc.on_bom_update_after_submit(frappe._dict(name=config.bom, is_active=0))
		self.assertIsNone(frappe.cache.get_value(key))

	def test_completed_replace_bom_clears_all_boms(self):
		_config, key = self._cached()
		rc.on_bom_update_log_change(frappe._dict(update_type="Update Cost", status="Completed"))
		self.assertIsNotNone(frappe.cache.get_value(key))

		rc.on_bom_update_log_change(frappe._dict(update_type="Replace BOM", status="In Progress"))
		self.assertIsNotNone(frappe.cache.get_value(key))

		rc.on_bom_update_log_change(frappe._dict(update_type="Replace BOM", status="Completed"))
		self.assertIsNone(frappe.cache.get_value(key))

	def test_pre_produced_change_clears_all_boms(self):
		_config, key = self._cached()

		class _Doc(frappe._dict):
			def get_doc_before_save(self):
				return self.before

		unchanged = _Doc(item="X", production_policy="PRE_PRODUCED", active=1)
		unchanged.before = frappe._dict(item="X", production_policy="PRE_PRODUCED", active=1)
		rc.on_production_config_change(unchanged, "on_update")
		self.assertIsNotNone(frappe.cache.get_value(key))

		mto = _Doc(item="X", production_policy="MADE_TO_ORDER", active=1)
		mto.before = frappe._dict(item="X", production_policy="MADE_TO_ORDER", active=0)
		rc.on_production_config_change(mto, "on_update")
		self.assertIsNotNone(frappe.cache.get_value(key))

		switched = _Doc(item="X", production_policy="MADE_TO_ORDER", active=1)
		switched.before = frappe._dict(item="X", production_policy="PRE_PRODUCED", active=1)
		rc.on_production_config_change(switched, "on_update")
		self.assertIsNone(frappe.cache.get_value(key))


class TestBundleChildrenCache(RecipeCacheTestCase):
	def test_children_cached_and_cleared_on_save(self):
		bundle = frappe.db.get_value("Product Bundle", {}, "name")
		if not bundle:
			self.skipTest("No Product Bundle on this site")
		key = rc._bundle_key(bundle)
		self._keys.append(key)
		frappe.cache.delete_value(key)

		children = rc.get_bundle_children(bundle)
		expected = frappe.get_all(
			"Product Bundle Item", filters={"parent": bundle}, fields=["item_code", "qty"], order_by="idx asc"
		)
		self.assertEqual([(c.item_code, c.qty) for c in children], [(c.item_code, c.qty) for c in expected])
		self.assertIsNotNone(frappe.cache.get_value(key))

		rc.on_product_bundle_change(frappe._dict(name=bundle))
		self.assertIsNone(frappe.cache.get_value(key))

	def test_cache_is_off_in_tests_by_default(self):
		frappe.flags.ury_recipe_cache_in_test = False
		config = self._config()
		key = self._use_bom_key(config.bom)
		rc.get_bom_vector(config.bom)
		self.assertIsNone(frappe.cache.get_value(key))


class TestConfiguredBomRule(FrappeTestCase):
	def _config_doc(self):
		configs = _mto_configs(1)
		if not configs:
			self.skipTest("No active MADE_TO_ORDER configuration with a BOM on this site")
		return frappe.get_doc(IPC, configs[0].name)

	def test_active_made_to_order_requires_bom(self):
		doc = self._config_doc()
		doc.bom = None
		with self.assertRaises(frappe.ValidationError):
			doc._validate_made_to_order_bom()

		doc.active = 0
		doc._validate_made_to_order_bom()

	def test_inactive_bom_is_rejected(self):
		doc = self._config_doc()
		_deactivate_bom(self, doc.bom)
		with self.assertRaises(frappe.ValidationError):
			doc._validate_made_to_order_bom()

	def test_patch_sets_active_default_bom(self):
		from ury.patches.v3_49.set_made_to_order_configuration_bom import execute

		doc = self._config_doc()
		company = frappe.db.get_value("Branch", doc.branch, "company")
		expected = _resolve_active_bom(doc.item, company)
		frappe.db.set_value(IPC, doc.name, "bom", None, update_modified=False)
		self.addCleanup(frappe.db.set_value, IPC, doc.name, "bom", doc.bom, update_modified=False)

		execute()

		self.assertEqual(frappe.db.get_value(IPC, doc.name, "bom"), expected)


class TestProductionContextMemo(FrappeTestCase):
	def _config(self):
		configs = _mto_configs(1)
		if not configs:
			self.skipTest("No active MADE_TO_ORDER configuration with a BOM on this site")
		return configs[0]

	def test_memo_reads_once_and_returns_copies(self):
		config = self._config()
		with patch(
			"ury.ury.api.ury_production_context._resolve_production_context",
			wraps=__import__(
				"ury.ury.api.ury_production_context", fromlist=["_resolve_production_context"]
			)._resolve_production_context,
		) as resolve:
			with production_context_memo():
				first = resolve_production_context(config.item, config.branch)
				first.bom = "CHANGED"
				second = resolve_production_context(config.item, config.branch)
			resolve_production_context(config.item, config.branch)

		self.assertEqual(second.bom, config.bom)
		# Once inside the block, once after it ends.
		self.assertEqual(resolve.call_count, 2)

	def test_department_and_company_lookups_reuse_the_row(self):
		from ury.ury.api import ury_production_context as pc

		config = self._config()
		company = frappe.db.get_value("Branch", config.branch, "company")
		with patch.object(pc, "_resolve_production_context", wraps=pc._resolve_production_context) as resolve:
			with production_context_memo():
				row = resolve_production_context(config.item, config.branch, company=company)
				same = resolve_production_context(
					config.item, config.branch, company=company, department=row.department
				)
				other = resolve_production_context(
					config.item, config.branch, company=company, department="URY-NO-SUCH-DEPARTMENT"
				)
				wrong_company = resolve_production_context(config.item, config.branch, company="URY-NO-SUCH-CO")

		self.assertEqual(resolve.call_count, 1)
		self.assertEqual(same.name, row.name)
		self.assertIsNone(other)
		self.assertIsNone(wrong_company)
		self.assertIsNone(pc._resolve_production_context(config.item, config.branch, department="URY-NO-SUCH-DEPARTMENT"))

	def test_no_memo_outside_block(self):
		config = self._config()
		with patch("ury.ury.api.ury_production_context.frappe.get_all", wraps=frappe.get_all) as get_all:
			resolve_production_context(config.item, config.branch)
			resolve_production_context(config.item, config.branch)
		config_reads = [
			c for c in get_all.call_args_list if c.args and c.args[0] == "URY Item Production Configuration"
		]
		self.assertEqual(len(config_reads), 2)


class TestReconcileChecksEachLineOnce(FrappeTestCase):
	def test_single_availability_check_and_configured_bom_in_frozen_context(self):
		from ury.ury.api import ury_order_reservation_service as ors

		context = frappe._dict(
			name="UIPC-X",
			production_policy="MADE_TO_ORDER",
			availability_mode="Plan Available",
			department="Kitchen",
			production_unit="Unit",
			warehouse="WH-1",
			bom="BOM-X",
		)
		line = {"item_code": "ITEM-X", "qty": 2, "name": "LINE-1"}
		with patch.object(ors, "resolve_production_context", return_value=context) as resolve, patch.object(
			ors, "_check_line_availability", return_value=None
		) as check, patch.object(ors, "_active_groups", return_value=[]), patch.object(
			ors, "create_reservation", return_value={"reservation_group": "G", "reservations": []}
		) as create, patch.object(ors, "_warm_recipe_cache") as warm:
			ors.reconcile_order_reservations("ORDER-X", [], [line], "Branch", "Company")

		check.assert_called_once()
		resolve.assert_called_once()
		warm.assert_called_once()
		self.assertEqual(create.call_args.kwargs["frozen_context"]["bom"], "BOM-X")
