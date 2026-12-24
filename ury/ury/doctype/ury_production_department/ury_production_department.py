# Copyright (c) 2024, Tridz Technologies Pvt. Ltd and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document
from frappe import _

from ury.ury.utils.department_scope import DEPARTMENT_HEAD_ROLE


class URYProductionDepartment(Document):
	def validate(self):
		self.validate_company_ownership()
		self.warn_if_manager_lacks_access()

	def warn_if_manager_lacks_access(self):
		"""The manager records this department's stock only with the role and an
		enabled user. Warn rather than block: older departments use Administrator."""
		manager = self.department_manager
		if not manager or not self.has_value_changed("department_manager"):
			return
		if not frappe.db.get_value("User", manager, "enabled"):
			reason = _("The user is disabled.")
		elif DEPARTMENT_HEAD_ROLE not in frappe.get_roles(manager):
			reason = _("The user does not have the {0} role.").format(frappe.bold(_(DEPARTMENT_HEAD_ROLE)))
		else:
			return
		frappe.msgprint(
			_("{0} cannot record wastage or stock corrections as manager of {1}. {2}").format(
				frappe.bold(manager), frappe.bold(self.department_name), reason
			),
			title=_("Department Manager Has No Access"),
			indicator="orange",
		)

	def validate_company_ownership(self):
		if self.department_warehouse:
			warehouse_company = frappe.db.get_value("Warehouse", self.department_warehouse, "company")
			if warehouse_company and warehouse_company != self.company:
				frappe.throw(_("Warehouse {0} does not belong to Company {1}").format(
					frappe.bold(self.department_warehouse), frappe.bold(self.company)
				))

		if self.cost_center:
			cost_center_company = frappe.db.get_value("Cost Center", self.cost_center, "company")
			if cost_center_company and cost_center_company != self.company:
				frappe.throw(_("Cost Center {0} does not belong to Company {1}").format(
					frappe.bold(self.cost_center), frappe.bold(self.company)
				))

		if self.branch:
			branch_company = frappe.db.get_value("Branch", self.branch, "company")
			if branch_company and branch_company != self.company:
				frappe.throw(_("Branch {0} does not belong to Company {1}").format(
					frappe.bold(self.branch), frappe.bold(self.company)
				))
