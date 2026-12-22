# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, get_time


class URYProductionBlock(Document):
	def validate(self):
		self._validate_demand_share()
		# Disabled blocks sit outside the day's schedule, so they are not checked.
		if not self.enabled:
			return

		others = self._get_other_enabled_blocks()
		self._validate_sequence_and_due_time(others)
		self._validate_share_total(others)

	def _validate_demand_share(self):
		share = flt(self.demand_share_percent)
		if not 0 <= share <= 100:
			frappe.throw(
				_("Demand Share % of Production Block {0} must be between 0 and 100, not {1}").format(
					self.block_name, share
				),
				frappe.ValidationError,
			)

	def _get_other_enabled_blocks(self):
		filters = {"department": self.department, "enabled": 1}
		if self.name:
			filters["name"] = ("!=", self.name)

		return frappe.get_all(
			"URY Production Block",
			filters=filters,
			fields=["name", "sequence", "due_time", "demand_share_percent"],
		)

	def _validate_sequence_and_due_time(self, others):
		due_time = get_time(self.due_time)
		for other in others:
			if other.sequence == self.sequence:
				frappe.throw(
					_("Sequence {0} is already used by Production Block {1}").format(self.sequence, other.name),
					frappe.ValidationError,
				)

			other_due = get_time(other.due_time)
			earlier_but_not_due_earlier = other.sequence < self.sequence and other_due >= due_time
			later_but_not_due_later = other.sequence > self.sequence and other_due <= due_time
			if earlier_but_not_due_earlier or later_but_not_due_later:
				frappe.throw(
					_(
						"Due Time must increase with Sequence: {0} (Sequence {1}, due {2}) conflicts with "
						"Production Block {3} (Sequence {4}, due {5})"
					).format(
						self.block_name, self.sequence, due_time, other.name, other.sequence, other_due
					),
					frappe.ValidationError,
				)

	def _validate_share_total(self, others):
		total = flt(self.demand_share_percent) + sum(flt(other.demand_share_percent) for other in others)
		if total > 100:
			frappe.throw(
				_("Demand Share % of enabled Production Blocks in Department {0} totals {1}, above 100").format(
					self.department, total
				),
				frappe.ValidationError,
			)
