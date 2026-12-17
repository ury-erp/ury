from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api import ury_feature_flags as flags


class TestSettleMissingIntent(FrappeTestCase):
	def _row(self):
		return {"name": "EXE-1", "kot_item": "KI-1", "branch": "B", "company": "C"}

	def _run(self, latest_intent_side_effect, heal_result):
		doc = frappe._dict(name="INV-1", branch="B", company="C")
		with patch.object(flags, "_kot_item_scope", return_value=("AMJ", 1)), patch.object(
			flags, "_is_made_to_order", return_value=True
		), patch.object(flags, "_latest_intent", side_effect=latest_intent_side_effect), patch.object(
			flags, "_heal_missing_intent", return_value=heal_result
		) as heal:
			flags._verify_item_execution_intent(self._row(), "KOT-1", doc, lambda n: None)
			return heal

	def test_missing_intent_is_healed_then_passes(self):
		posted = {"name": "I-1", "status": flags.POSTED, "accepted_qty": 1, "accepted_revision": 0}
		heal = self._run([None, posted, posted], None)
		heal.assert_called_once()

	def test_missing_intent_unhealable_reports_reason(self):
		with self.assertRaises(frappe.ValidationError) as ctx:
			self._run([None, None], "no reservation for line")
		self.assertIn("Production posting is missing", str(ctx.exception))
		self.assertIn("no reservation for line", str(ctx.exception))

	def test_cancellation_kots_are_excluded(self):
		doc = frappe._dict(name="INV-1")
		with patch.object(flags.frappe, "get_all", return_value=[]) as get_all:
			flags._verify_fulfilment_posted_for_invoice(doc)
		filters = get_all.call_args.kwargs.get("filters") or get_all.call_args.args[1]
		self.assertEqual(filters["type"], ["not in", ("Cancelled", "Partially cancelled")])
		self.assertEqual(filters["docstatus"], ["!=", 2])

	def _verified_kot_items(self, kots, rows, scope, removed):
		"""Run the invoice gate over fake KOTs and return the kot_items that
		reached `_verify_item_execution_intent`.

		kots: [{"name", "type"}] in creation order; rows: {kot: [kot_item]};
		scope: {kot_item: (item, qty)}; removed: [(item, qty)] on the
		order's "Partially cancelled" KOT."""

		def fake_get_all(doctype, filters=None, fields=None, **kwargs):
			if doctype == "URY KOT":
				if filters["type"] == "Partially cancelled":
					return ["CNCL-KOT-1"] if removed else []
				op, excluded = filters["type"]
				self.assertEqual(op, "not in")
				return [frappe._dict(k) for k in kots if k["type"] not in excluded]
			if doctype == flags.KOT_ITEM_DOCTYPE:
				return [frappe._dict(item=i, quantity=q) for i, q in removed]
			return [{"name": f"EXE-{ki}", "kot_item": ki, "state": "QUEUED"} for ki in rows[filters["kot"]]]

		doc = frappe._dict(name="INV-1")
		with patch.object(flags.frappe, "get_all", side_effect=fake_get_all), patch.object(
			flags, "_kot_item_scope", side_effect=lambda ki: scope[ki]
		), patch(
			"ury.ury.api.ury_production_settings.get_manufacture_trigger_time",
			return_value="On KOT Create",
		), patch.object(flags, "_verify_item_execution_intent") as verify:
			flags._verify_fulfilment_posted_for_invoice(doc)
		return [c.args[0]["kot_item"] for c in verify.call_args_list]

	def test_removed_line_owes_no_posting(self):
		"""Order edit removes ESPRESSO: the removed qty sits on a "Partially
		cancelled" KOT and the original line stays on KOT-1. Neither is sold,
		so only LATTE is verified."""
		checked = self._verified_kot_items(
			kots=[
				{"name": "KOT-1", "type": "New Order"},
				{"name": "CNCL-KOT-1", "type": "Partially cancelled"},
				{"name": "CNCL-KOT-2", "type": "Cancelled"},
			],
			rows={"KOT-1": ["KI-LATTE", "KI-ESPRESSO"]},
			scope={"KI-LATTE": ("LATTE", 1), "KI-ESPRESSO": ("ESPRESSO", 1)},
			removed=[("ESPRESSO", 1)],
		)
		self.assertEqual(checked, ["KI-LATTE"])

	def test_removed_then_added_again_checks_the_new_line(self):
		"""LATTE removed from KOT-1 and ordered again on KOT-2: the removal
		covers the older line, the newer one is sold and is verified."""
		checked = self._verified_kot_items(
			kots=[{"name": "KOT-1", "type": "New Order"}, {"name": "KOT-2", "type": "Order Modified"}],
			rows={"KOT-1": ["KI-1"], "KOT-2": ["KI-2"]},
			scope={"KI-1": ("LATTE", 1), "KI-2": ("LATTE", 1)},
			removed=[("LATTE", 1)],
		)
		self.assertEqual(checked, ["KI-2"])

	def test_partial_qty_reduction_stays_checked(self):
		"""3 -> 1: the line is still partly sold, so it is verified as before."""
		checked = self._verified_kot_items(
			kots=[{"name": "KOT-1", "type": "New Order"}],
			rows={"KOT-1": ["KI-1"]},
			scope={"KI-1": ("LATTE", 3)},
			removed=[("LATTE", 2)],
		)
		self.assertEqual(checked, ["KI-1"])

	def test_no_removals_checks_every_line(self):
		checked = self._verified_kot_items(
			kots=[{"name": "KOT-1", "type": "New Order"}],
			rows={"KOT-1": ["KI-1", "KI-2"]},
			scope={"KI-1": ("LATTE", 1), "KI-2": ("ESPRESSO", 1)},
			removed=[],
		)
		self.assertEqual(checked, ["KI-1", "KI-2"])


class TestAlwaysAvailableOwesNoIntent(FrappeTestCase):
	def _ctx(self, mode, policy="MADE_TO_ORDER"):
		return {"production_policy": policy, "availability_mode": mode}

	def test_always_available_mto_is_not_made_to_order_for_the_gate(self):
		with patch(
			"ury.ury.api.ury_production_context.resolve_production_context",
			return_value=self._ctx("Always Available"),
		):
			self.assertFalse(flags._is_made_to_order("AMJ", "B", "C"))

	def test_strict_mto_still_requires_an_intent(self):
		for mode in ("Stock Available", "Plan Available"):
			with patch(
				"ury.ury.api.ury_production_context.resolve_production_context",
				return_value=self._ctx(mode),
			):
				self.assertTrue(flags._is_made_to_order("AMJ", "B", "C"))

	def test_create_intent_skips_aa_non_mto_without_freezing(self):
		from ury.ury.api import ury_fulfilment_posting_service as svc

		doc = frappe._dict(kot="K", kot_item="KI", branch="B", company="C")
		with patch.object(svc, "_has_doctype", return_value=True), patch.object(
			svc, "_authorize_posting"
		), patch.object(
			svc, "_always_available_plan", return_value=(svc.ALWAYS_AVAILABLE_SKIP, None, None, {"production_policy": "PRE_PRODUCED"})
		), patch.object(svc, "_freeze_payload") as freeze:
			result = svc.create_or_get_posting_intent_for_ready(doc, actor="Administrator")
		self.assertEqual(result["status"], "SKIPPED_ALWAYS_AVAILABLE")
		freeze.assert_not_called()

	def test_aa_mto_uses_bom_payload_not_reservation(self):
		from ury.ury.api import ury_fulfilment_posting_service as svc

		doc = frappe._dict(kot="K", kot_item="KI", branch="B", company="C")
		plan = (svc.ALWAYS_AVAILABLE_BOM, "AMJ", 2.0, {"production_policy": "MADE_TO_ORDER"})
		with patch.object(svc, "_has_doctype", return_value=True), patch.object(
			svc, "_authorize_posting"
		), patch.object(svc, "_always_available_plan", return_value=plan), patch.object(
			svc, "_freeze_always_available_payload", side_effect=RuntimeError("bom-path")
		) as aa_freeze, patch.object(svc, "_freeze_payload") as freeze:
			with self.assertRaises(RuntimeError):
				svc.create_or_get_posting_intent_for_ready(doc, actor="Administrator")
		aa_freeze.assert_called_once()
		freeze.assert_not_called()


class TestAlwaysAvailablePlan(FrappeTestCase):
	def _plan(self, contexts, children=None, mto_child=(None, 1.0)):
		from ury.ury.api import ury_fulfilment_posting_service as svc

		doc = frappe._dict(kot="K", kot_item="KI", branch="B", company="C")
		with patch.object(svc, "_kot_item_doc", return_value=({}, "ITEM", 1.0)), patch.object(
			svc, "_production_context", side_effect=lambda item, b, c: contexts.get(item, {})
		), patch.object(svc, "_bundle_children", return_value=children or []), patch.object(
			svc, "_resolve_bundle_mto_child", return_value=mto_child
		):
			return svc._always_available_plan(doc)

	def _ctx(self, policy, mode):
		return {"production_policy": policy, "availability_mode": mode}

	def test_matrix_non_bundle(self):
		from ury.ury.api import ury_fulfilment_posting_service as svc

		for policy in ("MADE_TO_ORDER", "PRE_PRODUCED", "DIRECT_RETAIL"):
			for mode in ("Always Available", "Stock Available", "Plan Available"):
				plan = self._plan({"ITEM": self._ctx(policy, mode)})
				if mode != "Always Available":
					self.assertIsNone(plan, (policy, mode))
				elif policy == "MADE_TO_ORDER":
					self.assertEqual(plan[0], svc.ALWAYS_AVAILABLE_BOM)
					self.assertEqual(plan[1], "ITEM")
				else:
					self.assertEqual(plan[0], svc.ALWAYS_AVAILABLE_SKIP, (policy, mode))

	def test_bundle_with_mto_children_routes_every_child(self):
		from ury.ury.api import ury_fulfilment_posting_service as svc

		children = [
			{"item": "CH1", "multiplier": 1.0, "context": self._ctx("MADE_TO_ORDER", "Stock Available")},
			{"item": "CH2", "multiplier": 2.0, "context": self._ctx("MADE_TO_ORDER", "Always Available")},
		]
		with patch.object(svc, "_bundle_mto_children", return_value=children):
			plan = self._plan({"ITEM": self._ctx("BUNDLE", "Stock Available")}, children=["CH1", "CH2", "DRINK"])
		self.assertEqual(plan[0], svc.BUNDLE_CHILDREN_ROUTE)
		self.assertEqual([c["item"] for c in plan[1]], ["CH1", "CH2"])

	def test_bundle_all_aa_non_mto_skips(self):
		from ury.ury.api import ury_fulfilment_posting_service as svc

		with patch.object(svc, "_bundle_mto_children", return_value=[]):
			plan = self._plan(
			{"ITEM": self._ctx("BUNDLE", "Stock Available"), "A": self._ctx("PRE_PRODUCED", "Always Available"), "B": self._ctx("DIRECT_RETAIL", "Always Available")},
				children=["A", "B"],
			)
		self.assertEqual(plan[0], svc.ALWAYS_AVAILABLE_SKIP)


class TestAlwaysAvailableSubmit(FrappeTestCase):
	def test_submit_failure_keeps_draft_and_hides_messages(self):
		from ury.ury.api import ury_fulfilment_posting_service as svc

		doc = frappe._dict(name="SE-1", custom_ury_posting_intent="I-1")
		doc.get = lambda k, d=None: doc[k] if k in doc else d

		def boom():
			frappe.msgprint("Insufficient stock")
			raise frappe.ValidationError("Insufficient stock")

		doc.submit = boom
		before = len(frappe.local.message_log)
		with patch.object(svc.frappe.db, "savepoint"), patch.object(svc.frappe.db, "rollback") as rb, patch.object(
			svc.frappe, "log_error"
		) as log:
			err = svc._try_submit_always_available(doc)
		self.assertIn("Insufficient stock", err)
		rb.assert_called_once()
		log.assert_called_once()
		self.assertEqual(len(frappe.local.message_log), before)

	def test_submit_success_returns_none(self):
		from ury.ury.api import ury_fulfilment_posting_service as svc

		doc = frappe._dict(name="SE-1")
		doc.submit = lambda: None
		with patch.object(svc.frappe.db, "savepoint"):
			self.assertIsNone(svc._try_submit_always_available(doc))


class TestBundleChildManufacture(FrappeTestCase):
	def _payload(self):
		return {
			"company": "C",
			"kot_item": "KI",
			"item_code": "BUNDLE",
			"production_policy": "MADE_TO_ORDER",
			"manufactures": [
				{"fg_item_code": "CH1", "fg_qty": 1, "fg_warehouse": "W1", "components": [], "always_available": 0},
				{"fg_item_code": "CH2", "fg_qty": 2, "fg_warehouse": "W2", "components": [], "always_available": 1},
			],
		}

	def test_one_entry_per_child_with_its_own_work_order(self):
		from ury.ury.api import ury_fulfilment_posting_service as svc

		intent = frappe._dict(name="I-1")
		docs = []

		def new_doc(intent_, payload, se_type, wo, bom):
			docs.append((payload["fg_item_code"], payload["fg_warehouse"], wo))
			return frappe._dict(name="SE-" + payload["fg_item_code"])

		posted = []
		with patch.object(svc, "ensure_auto_manufacture_entry_type", return_value="T"), patch.object(
			svc, "_find_child_stock_entry", return_value=None
		), patch.object(svc, "_work_order_for_child", side_effect=lambda k, fg: ("WO-" + fg, "BOM-" + fg)), patch.object(
			svc, "_new_manufacture_doc", side_effect=new_doc
		), patch.object(svc, "_post_manufacture", side_effect=lambda d, aa, is_new: posted.append((d.name, aa))):
			first = svc._submit_bundle_stock_entries(intent, self._payload())
		self.assertEqual(first, "SE-CH1")
		self.assertEqual(docs, [("CH1", "W1", "WO-CH1"), ("CH2", "W2", "WO-CH2")])
		self.assertEqual(posted, [("SE-CH1", False), ("SE-CH2", True)])

	def test_retry_skips_children_already_submitted(self):
		from ury.ury.api import ury_fulfilment_posting_service as svc

		existing = {"CH1": frappe._dict(name="SE-OLD", docstatus=1)}
		with patch.object(svc, "ensure_auto_manufacture_entry_type", return_value="T"), patch.object(
			svc, "_find_child_stock_entry", side_effect=lambda i, fg: existing.get(fg)
		), patch.object(svc, "_work_order_for_child", return_value=(None, None)), patch.object(
			svc, "_new_manufacture_doc", side_effect=lambda *a: frappe._dict(name="SE-NEW")
		), patch.object(svc, "_post_manufacture") as post:
			svc._submit_bundle_stock_entries(frappe._dict(name="I-1"), self._payload())
		self.assertEqual(post.call_count, 1)
