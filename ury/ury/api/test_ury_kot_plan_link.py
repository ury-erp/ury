"""Which Production Plan row an order-triggered Work Order may link to.

A URY Sales Plan's plan has two kinds of row. A made-to-order item's own row is
flagged `custom_ury_no_work_order` and is served by order Work Orders. Any other
row is produced by Prepare Production, which allows one Work Order per row, so
two linked order Work Orders used to stop it.
"""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import today

from ury.ury.api.ury_mto_work_order_service import _resolve_production_plan_link

BRANCH, OTHER_BRANCH, COMPANY, ITEM = "ZZ Link A", "ZZ Link B", "ZZ Link Co", "ZZ-LINK-ITEM"


class TestKotPlanLink(FrappeTestCase):
	def tearDown(self):
		frappe.db.rollback()
		super().tearDown()

	def plan(self, name, own_row, branch=BRANCH, sales_plan=True):
		"""Insert only the columns the lookup reads."""
		if sales_plan:
			frappe.get_doc(doctype="URY Sales Plan", name=f"SP-{name}", branch=branch, company=COMPANY).db_insert()
		frappe.get_doc(
			doctype="Production Plan", name=name, company=COMPANY, docstatus=1, status="Submitted",
			custom_ury_sales_plan=f"SP-{name}" if sales_plan else None,
		).db_insert()
		frappe.get_doc(
			doctype="Production Plan Item", name=f"ROW-{name}", parent=name, parenttype="Production Plan",
			parentfield="po_items", docstatus=1, item_code=ITEM, planned_qty=10, planned_start_date=today(),
			custom_ury_no_work_order=own_row,
		).db_insert()

	def link(self, branch=BRANCH):
		return _resolve_production_plan_link(ITEM, branch, COMPANY, allow_no_work_order_row=True)

	def test_made_to_order_row_of_the_same_branch_is_linked(self):
		self.plan("ZZ-PP-1", own_row=1)
		self.assertEqual(self.link(), ("ZZ-PP-1", "ROW-ZZ-PP-1"))

	def test_prepare_production_row_is_not_linked(self):
		self.plan("ZZ-PP-1", own_row=0)
		self.assertEqual(self.link(), (None, None))

	def test_another_branchs_plan_is_not_linked(self):
		self.plan("ZZ-PP-1", own_row=0)
		self.plan("ZZ-PP-2", own_row=1)
		self.assertEqual(self.link(OTHER_BRANCH), (None, None))

	def test_own_branch_row_wins_over_another_branchs_row(self):
		self.plan("ZZ-PP-1", own_row=0)
		self.plan("ZZ-PP-2", own_row=1, branch=OTHER_BRANCH)
		self.assertEqual(self.link(OTHER_BRANCH), ("ZZ-PP-2", "ROW-ZZ-PP-2"))

	def test_plan_without_a_sales_plan_stays_linkable(self):
		self.plan("ZZ-PP-1", own_row=0, sales_plan=False)
		self.assertEqual(self.link(), ("ZZ-PP-1", "ROW-ZZ-PP-1"))
