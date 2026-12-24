from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api import dashboard, ury_dashboard
from ury.ury.doctype.ury_order.ury_order import merge_tables_batch, unmerge_tables
from ury.ury.printing.api import retry_print_job
from ury.ury.utils.branch_access import (
	check_branch_access,
	check_permitted_branches,
	get_branch_scope,
	get_permitted_branches,
)

MODULE = "ury.ury.utils.branch_access"

LIVE_ENDPOINTS = (
	"get_dashboard_stats",
	"get_cancelled_invoices_count",
	"get_needs_attention",
	"get_shift_metrics",
	"get_department_activity",
	"get_baseline",
	"get_baseline_comparison",
	"get_floor_load",
)


class TestBranchAccess(FrappeTestCase):
	def as_user(self, listed=(), permitted=(), roles=("URY Captain",), can_read=True):
		"""Act as a user listed in some branches, with optional Branch User Permissions."""

		def has_permission(*args, throw=False, **kwargs):
			if throw and not can_read:
				raise frappe.PermissionError
			return can_read

		for target, mock in {
			"is_administrator": lambda: "System Manager" in roles,
			"get_permitted_documents": lambda doctype: list(permitted),
			"frappe.get_all": lambda *args, **kwargs: list(listed),
			"frappe.has_permission": has_permission,
		}.items():
			patcher = patch(f"{MODULE}.{target}", new=mock)
			patcher.start()
			self.addCleanup(patcher.stop)

	def test_listed_branch_is_allowed(self):
		self.as_user(listed=["A", "B"])
		self.assertEqual(get_branch_scope("B"), ["B"])
		self.assertEqual(get_branch_scope(), ["A", "B"])

	def test_other_branch_is_refused(self):
		self.as_user(listed=["A"])
		self.assertRaises(frappe.PermissionError, get_branch_scope, "B")

	def test_user_permission_narrows_listed_branches(self):
		self.as_user(listed=["A", "B"], permitted=["B", "C"])
		self.assertEqual(get_permitted_branches(), ["B"])

	def test_user_in_no_branch_is_refused(self):
		self.as_user()
		self.assertRaises(frappe.PermissionError, get_branch_scope)

	def test_role_without_pos_invoice_read_is_refused(self):
		self.as_user(listed=["A"], can_read=False)
		self.assertRaises(frappe.PermissionError, get_branch_scope, "A")

	def test_system_manager_is_limited_only_by_user_permissions(self):
		self.as_user(roles=("System Manager",))
		self.assertIsNone(get_branch_scope())
		self.assertEqual(get_branch_scope("Z"), ["Z"])

		self.as_user(permitted=["A"], roles=("System Manager",))
		self.assertRaises(frappe.PermissionError, get_branch_scope, "Z")

	def test_single_branch_check_needs_a_branch(self):
		self.as_user(listed=["A", "B"])
		self.assertRaises(frappe.ValidationError, check_branch_access, None)

	def test_live_endpoints_refuse_another_branch(self):
		self.as_user(listed=["A"])
		for name in LIVE_ENDPOINTS:
			with self.subTest(name):
				self.assertRaises(frappe.PermissionError, getattr(ury_dashboard, name), branch="B")

	def test_recent_transactions_refuse_another_branch(self):
		self.as_user(listed=["A"])
		self.assertRaises(frappe.PermissionError, dashboard.get_recent_transactions, branch="B")

	def test_module_records_stay_in_permitted_branches(self):
		self.as_user(listed=["A"])
		with patch("ury.ury.api.dashboard.frappe.get_list", return_value=[]) as get_list:
			dashboard.get_module_records("URY Table", branch="all")
			self.assertEqual(get_list.call_args.kwargs["filters"], {"branch": ["in", ["A"]]})

			get_list.reset_mock()
			self.assertEqual(dashboard.get_module_records("URY Table", branch="B"), [])
			get_list.assert_not_called()

	def test_every_branch_must_be_permitted(self):
		self.as_user(listed=["A", "B"])
		check_permitted_branches(["A", "B"])
		self.assertRaises(frappe.PermissionError, check_permitted_branches, ["A", "C"])

	def test_tables_and_prints_of_another_branch_are_refused(self):
		self.as_user(listed=["A"])
		job = {"reference_doctype": "POS Invoice", "reference_name": "INV-1"}
		order = "ury.ury.doctype.ury_order.ury_order"
		with (
			patch(f"{order}.frappe.db.get_value", return_value="B"),
			patch(f"{order}.frappe.db.set_value") as set_value,
			patch("ury.ury.printing.api.get_job", return_value=job),
		):
			self.assertRaises(frappe.PermissionError, merge_tables_batch, "T1", ["T2"])
			self.assertRaises(frappe.PermissionError, unmerge_tables, "T1")
			self.assertRaises(frappe.PermissionError, retry_print_job, "PJ-1")
			set_value.assert_not_called()
