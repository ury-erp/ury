"""Bundle children are made-to-order only by their own resolved MADE_TO_ORDER policy.

Regression tests for a bundle sale creating a Work Order for a PRE_PRODUCED
(or DIRECT_RETAIL / BUNDLE) child just because that child has an active BOM.

The production-context resolver, `_bundle_mto_children`, `_always_available_plan`
and `create_work_orders_for_kot` run for real. Only the database is replaced, by
the small in-memory `_FakeSite` below, plus the ERPNext Work Order document and
the Production Plan link lookup.
"""

import json
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api import ury_fulfilment_posting_service as svc
from ury.ury.api import ury_mto_work_order_service as wo_svc

IPC = "URY Item Production Configuration"
BR, CO = "BR-A", "CO-A"
OTHER_BR, OTHER_CO = "BR-B", "CO-B"


class _FakeSite:
	"""In-memory stand-in for the reads these code paths make."""

	def __init__(self):
		self.ipc = []  # rows of URY Item Production Configuration
		self.bundles = {}  # bundle name -> (new_item_code, [(item_code, qty)])
		self.stock_items = set()
		self.boms = {}  # item -> active, submitted BOM name
		self.branch_company = {BR: CO, OTHER_BR: OTHER_CO}
		self.units = {"PU": {"name": "PU", "warehouse": "WH-PU", "enabled": 1}}
		self.departments = {"DEP": {"name": "DEP", "department_warehouse": "WH-DEP", "enabled": 1}}
		self.kots = {}
		self.work_orders = []
		self.unexpected = []

	# -- configuration helpers ------------------------------------------
	def config(self, item, policy, branch=BR, bom=None, bundle=None, mode="Stock Available"):
		self.ipc.append(
			frappe._dict(
				name=f"IPC-{item}-{branch}-{len(self.ipc)}", item=item, branch=branch, active=1,
				department="DEP", production_unit="PU", production_policy=policy, bom=bom,
				direct_retail_warehouse="WH-DR", controlled_by_sales_plan=0, allow_over_plan_sale=0,
				availability_mode=mode, product_bundle=bundle, sourcing_mode="IN_HOUSE",
				external_receiving_warehouse=None,
			)
		)

	def bundle(self, dish, children, policy="BUNDLE", mode="Stock Available"):
		name = f"PB-{dish}"
		self.bundles[name] = (dish, list(children))
		if policy:
			self.config(dish, policy, bundle=name, mode=mode)
		return name

	def stock_with_bom(self, *items):
		for item in items:
			self.stock_items.add(item)
			self.boms[item] = f"BOM-{item}"

	# -- frappe.get_all ---------------------------------------------------
	def get_all(self, doctype, filters=None, fields=None, limit=None, pluck=None, order_by=None, **kwargs):
		filters = filters or {}
		if doctype == IPC:
			rows = [r for r in self.ipc if self._match(r, filters)]
		elif doctype == "Product Bundle Item":
			rows = [frappe._dict(item_code=i, qty=q) for i, q in self.bundles.get(filters.get("parent"), (None, []))[1]]
		elif doctype == "URY Production Unit":
			rows = [frappe._dict(self.units[n]) for n in filters["name"][1] if n in self.units]
		elif doctype == "URY Production Department":
			rows = [frappe._dict(self.departments[n]) for n in filters["name"][1] if n in self.departments]
		else:
			self.unexpected.append(("get_all", doctype, filters))
			return []
		if limit:
			rows = rows[:limit]
		if pluck:
			return [r[pluck] for r in rows]
		return [frappe._dict(r) for r in rows]

	@staticmethod
	def _match(row, filters):
		for key, value in filters.items():
			if isinstance(value, (list, tuple)) and value and value[0] == "in":
				if row.get(key) not in value[1]:
					return False
			elif row.get(key) != value:
				return False
		return True

	# -- frappe.db.get_value ----------------------------------------------
	def get_value(self, doctype, filters=None, fieldname="name", as_dict=False, for_update=False, **kwargs):
		if doctype == IPC:
			rows = [r for r in self.ipc if self._match(r, filters)]
			if not rows:
				return None
			if isinstance(fieldname, (list, tuple)):
				return frappe._dict({f: rows[0].get(f) for f in fieldname}) if as_dict else [rows[0].get(f) for f in fieldname]
			return rows[0].get(fieldname)
		if doctype == "Product Bundle":
			code = filters.get("new_item_code")
			return next((n for n, (dish, _c) in self.bundles.items() if dish == code), None)
		if doctype == "Item" and fieldname == "is_stock_item":
			return 1 if filters in self.stock_items else 0
		if doctype == "BOM":
			if isinstance(filters, str):
				if fieldname != "docstatus":
					self.unexpected.append(("get_value", doctype, filters, fieldname))
					return None
				return 1 if filters in self.boms.values() else None
			return self.boms.get(filters.get("item"))
		if doctype == "Branch":
			return self.branch_company.get(filters)
		if doctype == "URY Production Unit":
			return (self.units.get(filters) or {}).get(fieldname)
		if doctype == "URY Production Department":
			return (self.departments.get(filters) or {}).get(fieldname)
		if doctype == "URY KOT":
			return filters if filters in self.kots else None
		if doctype == "Work Order":
			return next(
				(w.name for w in self.work_orders
					if w.custom_ury_kot_item == filters.get("custom_ury_kot_item")
					and w.production_item == filters.get("production_item")),
				None,
			)
		self.unexpected.append(("get_value", doctype, filters, fieldname))
		return None

	# -- documents ----------------------------------------------------------
	def kot(self, name, rows, branch=BR):
		self.kots[name] = frappe._dict(
			name=name, branch=branch,
			kot_items=[frappe._dict(name=f"{name}-{i}", item=item, quantity=qty, custom_ury_work_order=None)
				for i, (item, qty) in enumerate(rows, 1)],
		)

	def get_doc(self, arg, name=None):
		if isinstance(arg, dict):
			doc = frappe._dict(arg)
			doc.name = f"WO-{len(self.work_orders) + 1}"
			doc.flags = frappe._dict()
			doc.insert = MagicMock()
			doc.submit = MagicMock()
			self.work_orders.append(doc)
			return doc
		if arg == "URY KOT":
			return self.kots[name]
		self.unexpected.append(("get_doc", arg, name))
		raise frappe.DoesNotExistError(arg)

	def exists(self, doctype, name=None, *args, **kwargs):
		if doctype == "URY KOT":
			return name in self.kots
		if doctype == "Product Bundle":
			return any(dish == name.get("new_item_code") for dish, _c in self.bundles.values())
		self.unexpected.append(("exists", doctype, name))
		return False

	def set_value(self, doctype, name, field, value, *args, **kwargs):
		for kot in self.kots.values():
			for row in kot.kot_items:
				if row.name == name:
					row[field] = value

	def patches(self):
		meta = MagicMock()
		meta.has_field.return_value = True
		return [
			patch("frappe.get_all", side_effect=self.get_all),
			patch("frappe.db.get_value", side_effect=self.get_value),
			patch("frappe.db.exists", side_effect=self.exists),
			patch("frappe.db.savepoint"),
			patch("frappe.db.rollback"),
			patch("frappe.db.set_value", side_effect=self.set_value),
			patch("frappe.get_doc", side_effect=self.get_doc),
			patch("frappe.get_meta", return_value=meta),
			patch.object(wo_svc, "_resolve_production_plan_link", return_value=(None, None)),
			patch("frappe.log_error", side_effect=lambda *a, **k: self.unexpected.append(("log_error", k.get("message", a)))),
		]


class _SiteCase(FrappeTestCase):
	def setUp(self):
		super().setUp()
		self.site = _FakeSite()
		for p in self.site.patches():
			p.start()
			self.addCleanup(p.stop)

	def tearDown(self):
		# `_production_context` swallows exceptions, so an unmodelled read must fail loudly here.
		self.assertEqual(self.site.unexpected, [])
		super().tearDown()

	def children(self, dish="DISH", branch=BR, company=CO):
		return [(c["item"], c["multiplier"], c["context"].production_policy) for c in svc._bundle_mto_children(dish, branch, company)]


class TestBundleMtoChildren(_SiteCase):
	"""U1-U7: which bundle children are made-to-order."""

	def test_u1_pre_produced_child_with_active_bom_is_not_made_to_order(self):
		self.site.bundle("DISH", [("MIX", 0.2)])
		self.site.config("MIX", "PRE_PRODUCED")
		self.site.stock_with_bom("MIX")
		with patch.object(svc, "_resolve_bundle_mto_child", wraps=svc._resolve_bundle_mto_child) as legacy:
			self.assertEqual(self.children(), [])
		legacy.assert_not_called()

	def test_u2_direct_retail_child_with_active_bom_is_not_made_to_order(self):
		self.site.bundle("DISH", [("SODA", 1)])
		self.site.config("SODA", "DIRECT_RETAIL")
		self.site.stock_with_bom("SODA")
		self.assertEqual(self.children(), [])

	def test_u3_bundle_child_with_active_bom_is_not_made_to_order(self):
		self.site.bundle("DISH", [("SUB", 1)])
		self.site.config("SUB", "BUNDLE")
		self.site.stock_with_bom("SUB")
		self.assertEqual(self.children(), [])

	def test_u4_mixed_bundle_returns_only_the_mto_child(self):
		self.site.bundle("DISH", [("MIX", 0.2), ("PATTY", 2)])
		self.site.config("MIX", "PRE_PRODUCED")
		self.site.config("PATTY", "MADE_TO_ORDER")
		self.site.stock_with_bom("MIX", "PATTY")
		self.assertEqual(self.children(), [("PATTY", 2.0, "MADE_TO_ORDER")])

	def test_u5_every_mto_child_in_bundle_order(self):
		self.site.bundle("DISH", [("B", 0.5), ("A", 2)])
		self.site.config("A", "MADE_TO_ORDER")
		self.site.config("B", "MAKE TO ORDER")  # alias normalises to MADE_TO_ORDER
		self.site.stock_with_bom("A", "B")
		self.assertEqual(self.children(), [("B", 0.5, "MADE_TO_ORDER"), ("A", 2.0, "MADE_TO_ORDER")])

	def test_u6_several_pre_produced_children_with_boms(self):
		self.site.bundle("DISH", [("MIX", 0.2), ("SAUCE", 0.05)])
		self.site.config("MIX", "PRE_PRODUCED")
		self.site.config("SAUCE", "PRE_PRODUCED")
		self.site.stock_with_bom("MIX", "SAUCE")
		self.assertEqual(self.children(), [])

	def test_u7_item_without_product_bundle(self):
		self.site.config("DISH", "BUNDLE")
		self.assertEqual(self.children(), [])


class TestBundleMtoChildrenLegacyResolution(_SiteCase):
	"""R1-R6: a child with no usable branch policy is never made-to-order, BOM or not."""

	def setUp(self):
		super().setUp()
		self.site.bundle("DISH", [("MIX", 0.2)])
		self.site.stock_with_bom("MIX")

	def test_r1_child_without_configuration(self):
		self.assertEqual(self.children(), [])

	def test_r2_blank_policy(self):
		self.site.config("MIX", "")
		self.assertEqual(self.children(), [])

	def test_r3_unknown_policy(self):
		self.site.config("MIX", "SOMETHING_ELSE")
		self.assertEqual(self.children(), [])

	def test_r4_made_to_order_only_in_another_branch(self):
		self.site.config("MIX", "MADE_TO_ORDER", branch=OTHER_BR)
		self.assertEqual(self.children(), [])
		# Where it is MADE_TO_ORDER, it is: the bundle itself is found by Product Bundle.new_item_code.
		self.assertEqual(self.children(branch=OTHER_BR, company=OTHER_CO), [("MIX", 0.2, "MADE_TO_ORDER")])

	def test_r5_two_active_configurations_are_ambiguous(self):
		self.site.config("MIX", "MADE_TO_ORDER")
		self.site.config("MIX", "MADE_TO_ORDER")
		self.assertEqual(self.children(), [])

	def test_r6_company_mismatch(self):
		self.site.config("MIX", "MADE_TO_ORDER")
		self.assertEqual(self.children(company=OTHER_CO), [])
		self.assertEqual(self.children(), [("MIX", 0.2, "MADE_TO_ORDER")])  # same config, matching company


class TestKotWorkOrdersForBundles(_SiteCase):
	"""K1-K5: the post-commit KOT job with the real bundle resolution."""

	def run_kot(self, name="KOT-1"):
		return wo_svc.create_work_orders_for_kot(name)

	def made(self):
		for w in self.site.work_orders:
			w.insert.assert_called_once()
			w.submit.assert_called_once()
		return [(w.production_item, w.qty, w.bom_no) for w in self.site.work_orders]

	def test_k1_bundle_of_pre_produced_child_with_bom_creates_no_work_order(self):
		self.site.bundle("DISH", [("MIX", 0.2)])
		self.site.config("MIX", "PRE_PRODUCED")
		self.site.stock_with_bom("MIX")
		self.site.kot("KOT-1", [("DISH", 2)])
		result = self.run_kot()
		self.assertEqual(self.made(), [])
		self.assertEqual(result["created"], [])
		self.assertEqual([s["reason"] for s in result["skipped"]], ["BUNDLE_HAS_NO_MTO_CHILD"])

	def test_k2_bundle_with_two_mto_children_creates_one_work_order_each(self):
		self.site.bundle("DISH", [("A", 2), ("B", 0.5)])
		self.site.config("A", "MADE_TO_ORDER", bom="BOM-A")
		self.site.config("B", "MADE_TO_ORDER", bom="BOM-B")
		self.site.stock_with_bom("A", "B")
		self.site.kot("KOT-1", [("DISH", 3)])
		self.run_kot()
		self.assertEqual(self.made(), [("A", 6.0, "BOM-A"), ("B", 1.5, "BOM-B")])

	def test_k3_mixed_bundle_creates_a_work_order_for_the_mto_child_only(self):
		self.site.bundle("DISH", [("MIX", 0.2), ("PATTY", 1)])
		self.site.config("MIX", "PRE_PRODUCED")
		self.site.config("PATTY", "MADE_TO_ORDER")
		self.site.stock_with_bom("MIX", "PATTY")
		self.site.kot("KOT-1", [("DISH", 2)])
		self.run_kot()
		self.assertEqual(self.made(), [("PATTY", 2.0, "BOM-PATTY")])

	def test_k4_mto_child_without_configured_bom_uses_the_item_bom(self):
		self.site.bundle("DISH", [("PATTY", 1)])
		self.site.config("PATTY", "MADE_TO_ORDER", bom=None)
		self.site.stock_with_bom("PATTY")
		self.site.kot("KOT-1", [("DISH", 1)])
		self.run_kot()
		self.assertEqual(self.made(), [("PATTY", 1.0, "BOM-PATTY")])

	def test_k5_repeated_job_creates_no_duplicates(self):
		self.site.config("STEAK", "MADE_TO_ORDER")  # non-bundle MTO control
		self.site.bundle("DISH", [("MIX", 0.2)])
		self.site.config("MIX", "PRE_PRODUCED")
		self.site.bundle("COMBO", [("PATTY", 1)])
		self.site.config("PATTY", "MADE_TO_ORDER")
		self.site.stock_with_bom("STEAK", "MIX", "PATTY")
		self.site.kot("KOT-1", [("STEAK", 1), ("DISH", 2), ("COMBO", 1)])
		self.run_kot()
		self.run_kot()  # retry / reprint / repeated post-commit job
		self.assertEqual(self.made(), [("STEAK", 1.0, "BOM-STEAK"), ("PATTY", 1.0, "BOM-PATTY")])


class TestPostingRouteForBundles(_SiteCase):
	"""P1-P3: the fulfilment posting route no longer manufactures non-MTO children."""

	def plan(self, dish="DISH"):
		doc = frappe._dict(kot="KOT-1", kot_item="KOT-1-1", branch=BR, company=CO)
		with patch.object(svc, "_kot_item_doc", return_value=({}, dish, 1.0)):
			return svc._always_available_plan(doc)

	def test_p1_stock_available_bundle_of_pre_produced_child_takes_the_normal_route(self):
		self.site.bundle("DISH", [("MIX", 0.2)])
		self.site.config("MIX", "PRE_PRODUCED")
		self.site.stock_with_bom("MIX")
		self.assertIsNone(self.plan())

	def test_p2_bundle_of_always_available_non_mto_children_is_skipped(self):
		self.site.bundle("DISH", [("MIX", 0.2), ("SODA", 1)])
		self.site.config("MIX", "PRE_PRODUCED", mode="Always Available")
		self.site.config("SODA", "DIRECT_RETAIL", mode="Always Available")
		self.site.stock_with_bom("MIX", "SODA")
		plan = self.plan()
		self.assertEqual(plan[0], svc.ALWAYS_AVAILABLE_SKIP)

	def test_p3_posting_intent_for_pre_produced_bundle_child_posts_nothing(self):
		self.site.bundle("DISH", [("MIX", 0.2)])
		self.site.config("MIX", "PRE_PRODUCED")
		self.site.stock_with_bom("MIX")
		doc = frappe._dict(kot="KOT-1", kot_item="KOT-1-1", branch=BR, company=CO)
		frozen = {"production_policy": "BUNDLE", "idempotency_key": "KEY-1"}
		with patch.object(svc, "_kot_item_doc", return_value=({}, "DISH", 1.0)), patch.object(
			svc, "_has_doctype", return_value=True
		), patch.object(svc, "_authorize_posting"), patch.object(
			svc, "is_pos_stock_authority_flag_enabled", return_value=True
		), patch.object(svc, "_freeze_payload", return_value=frozen) as freeze, patch.object(
			svc, "_freeze_bundle_payload"
		) as freeze_bundle:
			result = svc.create_or_get_posting_intent_for_ready(doc, actor="Administrator")
		freeze.assert_called_once()
		freeze_bundle.assert_not_called()
		self.assertEqual(result["status"], "SKIPPED_NOT_MADE_TO_ORDER")
		self.assertIsNone(result["name"])
		self.assertEqual(self.site.work_orders, [])


class TestReservationBackedBundlePosting(_SiteCase):
	"""B1-B4: `_freeze_payload` runs for real on the line's reservation rows."""

	def ready(self, item, reserved):
		"""Post READY for one `item` whose reservation holds `(component, policy, qty)` rows."""
		rows = [
			frappe._dict(
				name=f"RES-{component}", reservation_group="GRP-1", policy=policy, warehouse="WH-DEP",
				top_level_item=item, component_item=component, qty=qty,
				audit_log=json.dumps([{
					"component_item": component, "qty": qty,
					"frozen_context": {"item_code": item, "production_policy": policy, "warehouse": "WH-DEP"},
				}]),
			)
			for component, policy, qty in reserved
		]
		doc = frappe._dict(
			kot="KOT-1", kot_item="KOT-1-1", branch=BR, company=CO, state="READY", ready_at="2026-01-01 10:00:00"
		)
		with patch.object(svc, "_kot_item_doc", return_value=({}, item, 1.0)), patch.object(
			svc, "_has_doctype", return_value=True
		), patch.object(svc, "_authorize_posting"), patch.object(
			svc, "_is_production_owner_line", return_value=True
		), patch.object(svc, "is_pos_stock_authority_flag_enabled", return_value=True), patch.object(
			svc, "_kot_order_ref", return_value="ORDER-1"
		), patch.object(svc, "_reservation_rows", return_value=rows), patch.object(
			svc, "group_reserved_top_level_qty", return_value=1.0
		), patch.object(svc, "_next_fulfilment_sequence", return_value=1), patch(
			"ury.ury.api.ury_production_settings.get_manufacture_trigger_time", return_value="On KOT Serve"
		):
			return svc.create_or_get_posting_intent_for_ready(doc, actor="Administrator")

	def assert_posts_nothing(self, result):
		self.assertEqual(result["status"], "SKIPPED_NOT_MADE_TO_ORDER")
		self.assertIsNone(result["name"])

	def test_b1_bundle_of_several_pre_produced_children_posts_nothing(self):
		self.site.bundle("DISH", [("MIX", 0.25), ("DIP", 0.05)])
		self.site.config("MIX", "PRE_PRODUCED")
		self.site.config("DIP", "PRE_PRODUCED")
		self.site.stock_with_bom("MIX", "DIP")
		self.assert_posts_nothing(
			self.ready("DISH", [("MIX", "PRE_PRODUCED", 0.25), ("DIP", "PRE_PRODUCED", 0.05)])
		)

	def test_b2_bundle_of_pre_produced_and_direct_retail_children_posts_nothing(self):
		self.site.bundle("DISH", [("MIX", 0.25), ("SODA", 1)])
		self.site.config("MIX", "PRE_PRODUCED")
		self.site.config("SODA", "DIRECT_RETAIL")
		self.site.stock_with_bom("MIX")
		self.assert_posts_nothing(
			self.ready("DISH", [("MIX", "PRE_PRODUCED", 0.25), ("SODA", "DIRECT_RETAIL", 1)])
		)

	def test_b3_bundle_of_several_direct_retail_children_without_bom_posts_nothing(self):
		self.site.bundle("DISH", [("SODA", 1), ("CHIPS", 1)])
		self.site.config("SODA", "DIRECT_RETAIL")
		self.site.config("CHIPS", "DIRECT_RETAIL")
		self.assert_posts_nothing(
			self.ready("DISH", [("SODA", "DIRECT_RETAIL", 1), ("CHIPS", "DIRECT_RETAIL", 1)])
		)

	def test_b4_single_item_with_several_reserved_items_is_still_refused(self):
		self.site.config("CAKE", "PRE_PRODUCED")
		self.site.stock_with_bom("CAKE", "DIP")
		with patch.object(svc, "_", side_effect=str), self.assertRaises(svc.FulfilmentPostingError) as error:
			self.ready("CAKE", [("CAKE", "PRE_PRODUCED", 1), ("DIP", "PRE_PRODUCED", 1)])
		self.assertEqual(error.exception.reason_code, "UNEXPECTED_FINISHED_GOODS_RESERVATION")
