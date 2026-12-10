"""Production Board for block departments: block payloads, release order and the Sales Plan preview.

Real records, rolled back. Plan date is tomorrow, as in test_ury_production_block_plans:
with no sales history the block split follows demand_share_percent (40 / 60).
"""

import frappe
from frappe.utils import add_days, today

from ury.ury.api.test_ury_production_block_plans import BlockPlanCase
from ury.ury.api.ury_chef_ui import get_production_queue
from ury.ury.api.ury_production_block_preview import get_sales_plan_block_preview
from ury.ury.tests import batch_fixtures as fx

PLAN = "Production Plan"
SALES_PLAN = "URY Sales Plan"
SALES_PLAN_ITEM = "URY Sales Plan Item"


class BlockQueueCase(BlockPlanCase):
	def standard_items(self):
		return [self.row((self.item_a, self.bom_a), 100), self.row((self.item_b, self.bom_b), 50)]

	def lock_locked(self, items):
		"""Lock a Sales Plan and make it visible to the queue (submitted, Locked for Production)."""
		sales_plan, _result = self.lock(items)
		frappe.db.set_value(SALES_PLAN, sales_plan.name, {"docstatus": 1, "status": "Locked for Production"})
		return sales_plan

	def queue_department(self):
		queue = get_production_queue(plan_date=str(add_days(today(), 1)), branch=fx.BRANCH)
		return next(dept for dept in queue["departments"] if dept["department"] == self.dept)

	def sales_plan_with_items(self, items):
		"""A Sales Plan whose child rows exist, so the preview can read them."""
		sales_plan = self.make_sales_plan(items)
		for idx, row in enumerate(items, start=1):
			child = frappe.get_doc(
				{
					"doctype": SALES_PLAN_ITEM,
					"parent": sales_plan.name,
					"parenttype": SALES_PLAN,
					"parentfield": "items",
					"idx": idx,
					**row,
				}
			)
			child.name = frappe.generate_hash(length=10)
			child.db_insert()
		return sales_plan


class TestBlockQueue(BlockQueueCase):
	def test_block_department_lists_blocks_in_order(self):
		self.lock_locked(self.standard_items())
		dept = self.queue_department()

		blocks = dept["blocks"]
		self.assertEqual([block["production_block"] for block in blocks], [self.block1, self.block2])
		self.assertEqual([block["block_name"] for block in blocks], ["Lunch", "Dinner"])
		self.assertEqual([block["due_time"] for block in blocks], ["11:00", "17:00"])
		self.assertEqual([block["indicative"] for block in blocks], [False, True])

		planned = {
			block["production_block"]: {row["item_code"]: row["planned_qty"] for row in block["items"]}
			for block in blocks
		}
		self.assertEqual(planned[self.block1][self.item_a], 40)
		self.assertEqual(planned[self.block2][self.item_a], 60)
		# Top-level keys mirror the first Draft block.
		self.assertEqual(dept["production_plan"], blocks[0]["production_plan"])
		self.assertEqual(dept["docstatus"], 0)

	def test_block2_cannot_submit_before_block1(self):
		self.lock_locked(self.standard_items())
		first, second = self.queue_department()["blocks"]

		self.assertTrue(first["can_submit"])
		self.assertFalse(second["can_submit"])
		self.assertTrue(any("is not submitted" in reason for reason in second["release_reasons"]))

		# Submitting block 1 releases block 2 from the order rule; it still needs a refresh.
		frappe.db.set_value(PLAN, first["production_plan"], "docstatus", 1)
		second = self.queue_department()["blocks"][1]
		self.assertFalse(second["can_submit"])
		self.assertTrue(any("Refresh" in reason for reason in second["release_reasons"]))

		frappe.db.set_value(PLAN, second["production_plan"], "custom_ury_block_refreshed_at", frappe.utils.now_datetime())
		second = self.queue_department()["blocks"][1]
		self.assertTrue(second["can_submit"])

	def test_preview_splits_items(self):
		sales_plan = self.sales_plan_with_items(self.standard_items())

		preview = get_sales_plan_block_preview(sales_plan.name)

		self.assertEqual(
			[block["production_block"] for block in preview["departments"][self.dept]],
			[self.block1, self.block2],
		)
		split = {
			code: [(entry["production_block"], round(entry["qty"], 6)) for entry in entries]
			for code, entries in preview["items"].items()
		}
		self.assertEqual(split[self.item_a], [(self.block1, 40.0), (self.block2, 60.0)])
		self.assertEqual(split[self.item_b], [(self.block1, 50.0)])
