"""Batched reads in the order request (tracks/sa-sync-order-performance).

- `reservation_batch`: one Bin lock per component for all lines of an order,
  in one global order, and one committed-read connection; capacity across
  lines still counts this transaction's own inserts.
- `prefetch_production_contexts`: the batched resolver returns exactly what
  the per-item resolver returns.
- `memoized_lookup` / `request_doc` / `remember_doc`: per-request memo.
"""

from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api import ury_production_context as production_context
from ury.ury.api import ury_reservation_service as reservation_service
from ury.ury.api.ury_reservation_service import (
	RESERVED,
	_RESERVATION_EXISTS_SQL,
	create_reservation,
	reservation_batch,
	resolve_components_for_reservation,
)

MODULE = "ury.ury.api.ury_reservation_service"
RESERVATION_DOCTYPE = "URY Stock Reservation"


class _FakeStock:
	"""In-memory Bin rows and reservation rows for `create_reservation`.

	Committed view: no other transaction's rows. Own view: rows this test
	inserted. Counts Bin locks, committed-read connections and probes.
	"""

	def __init__(self, projected):
		self.projected = projected
		self.rows = []
		self.lock_calls = []
		self.connections = 0
		self.exists_probes = 0
		self.committed_queries = 0

	def lock_bin_row(self, item_code, warehouse):
		self.lock_calls.append((item_code, warehouse))
		return {"name": f"BIN-{item_code}", "actual_qty": 0, "projected_qty": self.projected[item_code]}

	@contextmanager
	def connection(self):
		self.connections += 1
		conn = MagicMock()

		def conn_sql(query, params, **kwargs):
			if query is _RESERVATION_EXISTS_SQL:
				self.exists_probes += 1
				return []
			self.committed_queries += 1
			return []

		conn.sql.side_effect = conn_sql
		yield conn

	def get_all(self, doctype, filters=None, fields=None, **kwargs):
		if doctype != RESERVATION_DOCTYPE:
			return []
		if fields == ["name"]:
			names = filters["name"][1]
			return [{"name": row["name"]} for row in self.rows if row["name"] in names]
		return [
			{"name": row["name"], "qty": row["qty"], "reservation_group": row["reservation_group"]}
			for row in self.rows
			if row["component_item"] == filters["component_item"] and row["status"] == RESERVED
		]

	def get_doc(self, *args, **kwargs):
		arg = args[0] if args else kwargs.get("arg1")
		doc = frappe._dict(dict(arg))

		def insert(**_kwargs):
			doc.name = f"RES-{len(self.rows) + 1}"
			self.rows.append(doc)

		doc.insert = insert
		return doc


class TestReservationBatch(FrappeTestCase):
	def setUp(self):
		self.stock = _FakeStock({"FLOUR": 10, "MILK": 10})
		self.components = {
			"BREAD": [{"component_item": "FLOUR", "qty_per_unit": 3}],
			"BUN": [{"component_item": "FLOUR", "qty_per_unit": 2}, {"component_item": "MILK", "qty_per_unit": 1}],
		}
		self.resolve_calls = []

		def resolve_components(item_code, qty, company, **kwargs):
			self.resolve_calls.append((item_code, qty))
			return [
				{"component_item": c["component_item"], "qty": c["qty_per_unit"] * qty, "warehouse": "WH-1"}
				for c in self.components[item_code]
			]

		for target, kwargs in (
			(f"{MODULE}._lock_bin_row", {"side_effect": self.stock.lock_bin_row}),
			(f"{MODULE}.committed_read_connection", {"side_effect": self.stock.connection}),
			(f"{MODULE}._resolve_components", {"side_effect": resolve_components}),
			(f"{MODULE}.frappe.get_all", {"side_effect": self.stock.get_all}),
			(f"{MODULE}.frappe.get_doc", {"side_effect": self.stock.get_doc}),
			(f"{MODULE}.frappe.has_permission", {"return_value": True}),
			(f"{MODULE}.resolve_production_context", {"return_value": None}),
			(f"{MODULE}.apply_commit_delta", {"return_value": None}),
			(f"{MODULE}.publish_component_stock_change", {}),
			(f"{MODULE}.frappe.utils.now", {"return_value": "2024-01-01 00:00:00"}),
		):
			patcher = patch(target, **kwargs)
			patcher.start()
			self.addCleanup(patcher.stop)

	def _reserve(self, item_code, qty):
		return create_reservation(
			item_code=item_code,
			qty=qty,
			warehouse="WH-1",
			branch="Branch A",
			company="Company A",
			order_ref="ORDER-1",
		)

	def _lines_targets(self, lines):
		def collect():
			targets = []
			for item_code, qty in lines:
				for component in resolve_components_for_reservation(item_code, qty, "Company A", branch="Branch A", warehouse="WH-1"):
					targets.append((component["component_item"], component["warehouse"]))
			return targets

		return collect

	def test_locks_each_bin_once_in_sorted_order_with_one_connection(self):
		lines = [("BUN", 1), ("BREAD", 1), ("BUN", 2)]
		with reservation_batch(self._lines_targets(lines)):
			for item_code, qty in lines:
				self._reserve(item_code, qty)

		self.assertEqual(self.stock.lock_calls, [("FLOUR", "WH-1"), ("MILK", "WH-1")])
		self.assertEqual(self.stock.connections, 1)
		# Committed rows read once per component; own inserts need no probe.
		self.assertEqual(self.stock.committed_queries, 2)
		self.assertEqual(self.stock.exists_probes, 0)
		# Components resolved once per distinct line (collect), reused by create_reservation.
		self.assertEqual(self.resolve_calls, [("BUN", 1), ("BREAD", 1), ("BUN", 2)])
		self.assertIsNone(getattr(frappe.local, reservation_service._BATCH_ATTR, None))

	def test_later_line_sees_earlier_lines_reservations(self):
		# FLOUR capacity 10: BREAD x2 takes 6, BUN x1 takes 2 (8), BREAD x1 needs 3 more.
		lines = [("BREAD", 2), ("BUN", 1), ("BREAD", 1)]
		with self.assertRaises(frappe.ValidationError):
			with reservation_batch(self._lines_targets(lines)):
				for item_code, qty in lines:
					self._reserve(item_code, qty)
		self.assertEqual(sum(row.qty for row in self.stock.rows if row.component_item == "FLOUR"), 8)

	def test_line_with_unlocked_component_takes_unbatched_path(self):
		with reservation_batch(self._lines_targets([("BREAD", 1)])):
			self._reserve("BREAD", 1)
			self._reserve("BUN", 1)  # MILK was not locked up front

		self.assertEqual(
			self.stock.lock_calls, [("FLOUR", "WH-1"), ("FLOUR", "WH-1"), ("MILK", "WH-1")]
		)
		self.assertEqual(self.stock.connections, 2)

	def test_without_batch_each_call_locks_and_connects(self):
		self._reserve("BUN", 1)
		self._reserve("BUN", 1)
		self.assertEqual(len(self.stock.lock_calls), 4)
		self.assertEqual(self.stock.connections, 2)

	def test_components_are_copies(self):
		with reservation_batch(lambda: []):
			first = resolve_components_for_reservation("BREAD", 1, "Company A", branch="Branch A", warehouse="WH-1")
			first[0]["qty"] = 999
			second = resolve_components_for_reservation("BREAD", 1, "Company A", branch="Branch A", warehouse="WH-1")
		self.assertEqual(second[0]["qty"], 3)
		self.assertEqual(len(self.resolve_calls), 1)


class TestPrefetchProductionContexts(FrappeTestCase):
	def test_prefetch_matches_per_item_resolution_on_site_data(self):
		branch = frappe.db.get_value(
			"URY Item Production Configuration", {"active": 1}, "branch", order_by="modified desc"
		)
		if not branch:
			self.skipTest("No active production configuration on this site")
		items = frappe.get_all(
			"URY Item Production Configuration", filters={"branch": branch}, pluck="item", distinct=True
		)
		items.append("_NO_SUCH_ITEM_")
		expected = {item: production_context._resolve_production_context(item, branch) for item in items}

		with production_context.production_context_memo():
			production_context.prefetch_production_contexts(items, branch)
			memo = getattr(frappe.local, production_context._MEMO_ATTR)
			for item in items:
				self.assertEqual(memo[(item, branch, None, None)], expected[item], item)

	def test_prefetch_outside_memo_does_nothing(self):
		with patch.object(production_context.frappe, "get_all") as get_all:
			production_context.prefetch_production_contexts(["X"], "Branch A")
		get_all.assert_not_called()


class TestRequestMemo(FrappeTestCase):
	def test_memoized_lookup_computes_once_inside_memo(self):
		compute = MagicMock(return_value=1)
		production_context.memoized_lookup("k", compute)
		production_context.memoized_lookup("k", compute)
		self.assertEqual(compute.call_count, 2)
		with production_context.production_context_memo():
			production_context.memoized_lookup("k", compute)
			production_context.memoized_lookup("k", compute)
		self.assertEqual(compute.call_count, 3)

	def test_request_doc_returns_remembered_doc(self):
		doc = frappe._dict(doctype="POS Invoice", name="INV-X")
		with production_context.production_context_memo():
			production_context.remember_doc(doc)
			self.assertIs(production_context.request_doc("POS Invoice", "INV-X"), doc)
