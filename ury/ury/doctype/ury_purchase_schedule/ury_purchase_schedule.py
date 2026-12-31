# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint, flt

try:
	from erpnext.stock.doctype.material_request.mapper import get_default_supplier_for_item
except ImportError:  # ERPNext 16
	from erpnext.stock.doctype.material_request.material_request import get_default_supplier_for_item

from ury.ury.api.ury_production_plan_material_request import _purchase_uom_config


class URYPurchaseSchedule(Document):
	def validate(self):
		self.validate_schedule()
		self.validate_warehouse_company()
		self.validate_duplicate_items()
		self.set_default_stock_scope()
		self.set_item_defaults()
		self.validate_item_uoms()
		self.validate_item_conflicts()
		self.sort_items()

	def validate_schedule(self):
		if self.schedule_type == "Fixed Days":
			if cint(self.interval_days) < 1:
				frappe.throw(_("Interval Days must be at least 1 for a Fixed Days schedule."))
		else:
			if not self.weekday:
				frappe.throw(_("Weekday is required for a Weekly schedule."))
			if cint(self.repeat_every_weeks) < 1:
				frappe.throw(_("Repeat Every (Weeks) must be at least 1."))

		if cint(self.consumption_lookback_days) < 1:
			frappe.throw(_("Consumption Lookback Days must be at least 1."))

		for row in self.items or []:
			if cint(row.interval_days_override) < 0:
				frappe.throw(
					_("Row {0}: Interval Days Override cannot be negative.").format(row.idx)
				)

	def validate_warehouse_company(self):
		warehouses = [self.warehouse] + [d.warehouse for d in self.stock_scope_warehouses or []]
		warehouses = [w for w in dict.fromkeys(warehouses) if w]
		if not warehouses:
			return
		companies = dict(
			frappe.get_all(
				"Warehouse",
				filters={"name": ("in", warehouses)},
				fields=["name", "company"],
				as_list=True,
			)
		)
		for warehouse in warehouses:
			if companies.get(warehouse) != self.company:
				frappe.throw(
					_("Warehouse {0} does not belong to company {1}.").format(
						frappe.bold(warehouse), frappe.bold(self.company)
					)
				)

	def validate_duplicate_items(self):
		seen = set()
		for row in self.items or []:
			if row.item_code in seen:
				frappe.throw(_("Row {0}: Item {1} is added more than once.").format(row.idx, frappe.bold(row.item_code)))
			seen.add(row.item_code)

	def set_default_stock_scope(self):
		if not self.stock_scope_warehouses and self.warehouse:
			self.append("stock_scope_warehouses", {"warehouse": self.warehouse})

	def set_item_defaults(self):
		"""Fill item_name/item_group (fetch_from runs after validate on server-side inserts) and
		default blank supplier and lead time; one batched Item read for all rows."""
		rows = list(self.items or [])
		if not rows:
			return

		codes = list({d.item_code for d in rows})
		item_data = {
			d.name: d
			for d in frappe.get_all(
				"Item",
				filters={"name": ("in", codes)},
				fields=["name", "item_name", "item_group", "lead_time_days", "purchase_uom", "stock_uom"],
			)
		}
		suppliers = {}
		for row in rows:
			item = item_data.get(row.item_code)
			if item:
				row.item_name = item.item_name
				row.item_group = item.item_group
				row.uom = row.uom or item.purchase_uom or item.stock_uom
			if not row.supplier:
				if row.item_code not in suppliers:
					suppliers[row.item_code] = get_default_supplier_for_item(row.item_code, self.company)
				row.supplier = suppliers[row.item_code]
			if not row.lead_time_days:
				row.lead_time_days = cint(item.lead_time_days) if item else 0

	def validate_item_uoms(self):
		for row in self.items or []:
			if _purchase_uom_config(row.item_code, row.uom)["missing"]:
				frappe.throw(
					_("Row {0}: Item {1} has no conversion for UOM {2}.").format(
						row.idx, frappe.bold(row.item_code), frappe.bold(row.uom)
					)
				)

	def get_conflicting_items(self):
		"""Other enabled schedules for the same receiving warehouse that list any of these items."""
		codes = [d.item_code for d in self.items or []]
		if not self.enabled or not codes:
			return []

		Schedule = frappe.qb.DocType("URY Purchase Schedule")
		Row = frappe.qb.DocType("URY Purchase Schedule Item")
		query = (
			frappe.qb.from_(Row)
			.inner_join(Schedule)
			.on((Schedule.name == Row.parent) & (Row.parenttype == "URY Purchase Schedule"))
			.select(Row.item_code, Schedule.name.as_("schedule"))
			.where(Schedule.enabled == 1)
			.where(Schedule.warehouse == self.warehouse)
			.where(Row.item_code.isin(codes))
		)
		if self.name:
			query = query.where(Schedule.name != self.name)
		return query.run(as_dict=True)

	def validate_item_conflicts(self):
		conflicts = self.get_conflicting_items()
		if not conflicts:
			return
		lines = "".join(
			f"<li>{frappe.bold(c.item_code)}: {c.schedule}</li>" for c in conflicts
		)
		frappe.throw(
			_("These items are already in another enabled schedule for warehouse {0}:").format(self.warehouse)
			+ f"<ul>{lines}</ul>",
			title=_("Duplicate Schedule Items"),
		)

	def sort_items(self):
		self.items = sorted(self.items or [], key=lambda d: (d.item_group or "", d.item_code or ""))
		for idx, row in enumerate(self.items, start=1):
			row.idx = idx

	def interval_days_for(self, row=None):
		"""Days between cycles for the schedule, or for an item row (Fixed Days overrides)."""
		if self.schedule_type == "Fixed Days":
			return cint(getattr(row, "interval_days_override", 0)) or cint(self.interval_days)
		return 7 * max(cint(self.repeat_every_weeks), 1)


@frappe.whitelist()
def get_items_from_item_group(item_group, company=None):
	"""Purchasable, enabled, non-template items in an Item Group and its descendants."""
	frappe.has_permission("Item", "read", throw=True)

	lft, rgt = frappe.db.get_value("Item Group", item_group, ["lft", "rgt"]) or (None, None)
	if lft is None:
		frappe.throw(_("Item Group {0} not found.").format(item_group))

	Group = frappe.qb.DocType("Item Group")
	Item = frappe.qb.DocType("Item")
	return (
		frappe.qb.from_(Item)
		.inner_join(Group)
		.on(Group.name == Item.item_group)
		.select(Item.item_code, Item.item_name, Item.item_group, Item.lead_time_days)
		.where((Group.lft >= lft) & (Group.rgt <= rgt))
		.where(Item.is_purchase_item == 1)
		.where(Item.disabled == 0)
		.where(Item.has_variants == 0)
		.orderby(Item.item_group)
		.orderby(Item.item_code)
	).run(as_dict=True)
