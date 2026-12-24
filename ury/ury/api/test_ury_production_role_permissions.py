"""URY-role-only users can release a block and open the production report.

Real records, rolled back by the test base after each test. The users hold
only URY roles (no ERPNext Manufacturing or Stock roles), as the site's users
will. Each block release runs as the block's department manager, so every
permission it needs has to come from the URY roles.

Covers:

- F-1: a department manager with only ``URY Department Head`` submits block 1.
  The Material Transfer and the top-up Purchase Material Requests are created
  and no generation failure is logged.
- F-8: a ``Production Manager`` (no other ERPNext role) runs the Production
  Plan vs Actual Production report through ``query_report.run``, the same
  path the desk uses, so the report role and ``report`` permission are checked.
- The v3_55 patch is idempotent: a second run adds no Custom DocPerm rows.
"""

from collections import Counter

import frappe
from frappe.desk.query_report import run as run_report

from ury.patches.v3_55 import grant_production_roles_material_request_and_plan_read as patch_v3_55
from ury.ury.api.test_ury_production_blocks_integration import IntegrationCase
from ury.ury.tests import batch_fixtures as fx

DEPARTMENT = "URY Production Department"
PLAN = "Production Plan"
DEPARTMENT_HEAD_ROLE = "URY Department Head"
PRODUCTION_MANAGER_ROLE = "Production Manager"
DEPARTMENT_HEAD_EMAIL = "zz-integ-depthead@example.com"
PRODUCTION_MANAGER_EMAIL = "zz-integ-prodmgr@example.com"
TRANSFER_ERROR = "URY transfer Material Request generation failed"
PURCHASE_ERROR = "URY purchase Material Request generation failed"
REPORT = "Production Plan vs Actual Production"


class RoleOnlyCase(IntegrationCase):
	RAW_STOCK = 0
	ENFORCEMENT = "Hard"

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# The Report's role list comes from its JSON, synced on migrate. Reload it
		# so the test site carries the Production Manager row the JSON lists.
		frappe.reload_doc("ury", "report", "production_plan_vs_actual_production", force=True)

	def setUp(self):
		super().setUp()
		self.store = fx.warehouse("ZZ Role Store")
		frappe.db.set_single_value("URY Production Settings", "store_warehouse", self.store)

	def make_user(self, email, role):
		if not frappe.db.exists("User", email):
			frappe.get_doc(
				{
					"doctype": "User",
					"email": email,
					"first_name": "ZZ Role Test",
					"send_welcome_email": 0,
					"roles": [{"role": role}],
				}
			).insert(ignore_permissions=True)
		return email

	def error_logs(self, title):
		return set(frappe.get_all("Error Log", filters={"method": title}, pluck="name"))

	def submit_as(self, user, plan_name, reason):
		frappe.set_user(user)
		try:
			doc = frappe.get_doc(PLAN, plan_name)
			doc.custom_ury_release_override_reason = reason
			doc.submit()
		finally:
			frappe.set_user("Administrator")

	def release_block_one_as_department_head(self):
		user = self.make_user(DEPARTMENT_HEAD_EMAIL, DEPARTMENT_HEAD_ROLE)
		frappe.db.set_value(DEPARTMENT, self.dept, "department_manager", user)
		_, result = self.lock(self.default_items())
		plan = self.plans_by_block(result)[self.block1]
		return user, plan


class TestDepartmentHeadBlockRelease(RoleOnlyCase):
	def test_block_release_creates_transfer_request_without_error(self):
		user, plan = self.release_block_one_as_department_head()
		before = self.error_logs(TRANSFER_ERROR)

		self.submit_as(user, plan, "Early release for the test")

		self.assertEqual(frappe.db.get_value(PLAN, plan, "docstatus"), 1)
		self.assertTrue(
			self.material_request_rows([plan], "Material Transfer"),
			"the block release created no Material Transfer request",
		)
		self.assertEqual(self.error_logs(TRANSFER_ERROR) - before, set())

	def test_block_release_creates_top_up_purchase_without_error(self):
		user, plan = self.release_block_one_as_department_head()
		before = self.error_logs(PURCHASE_ERROR)

		self.submit_as(user, plan, "Early release for the test")

		self.assertTrue(
			self.material_request_rows([plan], "Purchase"),
			"the block release created no top-up Purchase request",
		)
		self.assertEqual(self.error_logs(PURCHASE_ERROR) - before, set())


class DepartmentBypassCase(RoleOnlyCase):
	"""Department warehouse mode with Store stock ignored (bypass).

	Each department buys its whole shortage into its own warehouse, so no
	Transfer request is expected for block 1.
	"""

	def setUp(self):
		super().setUp()
		frappe.db.set_single_value("URY Production Settings", "purchase_request_warehouse", "Department Warehouse")
		frappe.db.set_single_value("URY Production Settings", "use_store_stock_before_purchase", 0)


class TestDepartmentBypassBlockRelease(DepartmentBypassCase):
	def test_bypass_release_runs_transfer_step_without_error(self):
		user, plan = self.release_block_one_as_department_head()
		before = self.error_logs(TRANSFER_ERROR)

		self.submit_as(user, plan, "Early release for the test")

		self.assertEqual(self.error_logs(TRANSFER_ERROR) - before, set())
		self.assertFalse(
			self.material_request_rows([plan], "Material Transfer"),
			"bypass covers the whole shortage with purchase, so no Transfer is expected",
		)

	def test_bypass_release_creates_top_up_purchase_without_error(self):
		user, plan = self.release_block_one_as_department_head()
		before = self.error_logs(PURCHASE_ERROR)

		self.submit_as(user, plan, "Early release for the test")

		self.assertTrue(
			self.material_request_rows([plan], "Purchase"),
			"the block release created no Purchase request in bypass mode",
		)
		self.assertEqual(self.error_logs(PURCHASE_ERROR) - before, set())


class TestProductionManagerReport(RoleOnlyCase):
	def test_production_manager_runs_production_report(self):
		user = self.make_user(PRODUCTION_MANAGER_EMAIL, PRODUCTION_MANAGER_ROLE)
		_, result = self.lock(self.default_items())
		plans = set(self.plans_by_block(result).values())

		frappe.set_user(user)
		try:
			report = run_report(
				REPORT,
				filters={
					"company": fx.company(),
					"branch": fx.BRANCH,
					"from_date": frappe.utils.today(),
					"to_date": frappe.utils.today(),
				},
			)
		finally:
			frappe.set_user("Administrator")

		self.assertIn("result", report)
		self.assertTrue(plans & {row.get("production_plan") for row in report["result"]})


class TestPatchIdempotent(RoleOnlyCase):
	def grant_counts(self):
		rows = frappe.get_all("Custom DocPerm", fields=["parent", "role", "permlevel"])
		return Counter((row.parent, row.role, row.permlevel) for row in rows)

	def test_second_run_adds_no_custom_docperm_rows(self):
		patch_v3_55.execute()
		first = self.grant_counts()

		patch_v3_55.execute()
		second = self.grant_counts()

		self.assertEqual(second, first)
		self.assertTrue(all(count == 1 for count in second.values()), "duplicate Custom DocPerm rows")
