import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

ROLES = ("Restaurant Manager", "Finance Head", "Operations Head", "Higher Management", "Area Manager")
WORKFLOW_STATES = ("Pending", "Approved", "Rejected", "Changes Requested", "Invalidated")
WORKFLOW_ACTIONS = ("Approve", "Reject", "Submit", "Cancel")


def before_migrate():
	ensure_roles()
	_ensure_records("Workflow State", "workflow_state_name", WORKFLOW_STATES)
	_ensure_records("Workflow Action Master", "workflow_action_name", WORKFLOW_ACTIONS)


def after_migrate():
	create_approval_custom_fields()
	ensure_workflow()


def after_install():
	before_migrate()
	create_approval_custom_fields()
	ensure_workflow()


def ensure_roles():
	_ensure_records("Role", "role_name", ROLES)


def _ensure_records(doctype, fieldname, values):
	for value in values:
		if not frappe.db.exists(doctype, value):
			frappe.get_doc({"doctype": doctype, fieldname: value}).insert(ignore_permissions=True)


def ensure_workflow():
	states = [
		{
			"state": state,
			"doc_status": "0",
			"allow_edit": "System Manager",
			"update_field": "status",
			"update_value": state,
		}
		for state in WORKFLOW_STATES
	]
	transitions = [
		{"state": "Pending", "action": "Approve", "next_state": "Approved"},
		{"state": "Pending", "action": "Reject", "next_state": "Rejected"},
		{"state": "Pending", "action": "Cancel", "next_state": "Invalidated"},
		{"state": "Approved", "action": "Cancel", "next_state": "Invalidated"},
	]
	for transition in transitions:
		transition.update({"allowed": "All", "allow_self_approval": 1})
	values = {
		"doctype": "Workflow",
		"workflow_name": "URY Approval Request",
		"document_type": "URY Approval Request",
		"is_active": 1,
		"workflow_state_field": "status",
		"states": states,
		"transitions": transitions,
	}
	if frappe.db.exists("Workflow", "URY Approval Request"):
		workflow = frappe.get_doc("Workflow", "URY Approval Request")
		workflow.update(values)
		workflow.save(ignore_permissions=True)
	else:
		frappe.get_doc(values).insert(ignore_permissions=True)
	frappe.clear_cache(doctype="URY Approval Request")


def create_approval_custom_fields():
	create_custom_fields(get_approval_custom_fields())
	_remove_deprecated_custom_fields()
	frappe.clear_cache()


def _remove_deprecated_custom_fields():
	for doctype, fieldname in (
		("Item", "custom_ury_warning_price_limit"),
		("Item", "custom_ury_warning_percentage_limit"),
		("Branch", "custom_ury_enable_purchase_total_approval"),
		("Branch", "custom_ury_backdated_approval_levels"),
		("Branch", "custom_ury_expense_approval_levels"),
		("Branch", "custom_ury_allow_self_approval"),
		("Branch", "custom_ury_buying_price_list"),
	):
		name = frappe.db.get_value("Custom Field", {"dt": doctype, "fieldname": fieldname})
		if name:
			frappe.delete_doc("Custom Field", name, ignore_permissions=True)
		# The column may already have been dropped by Custom Field deletion; use
		# IF EXISTS so the statement is idempotent.
		frappe.db.sql_ddl(
			"ALTER TABLE `tab{0}` DROP COLUMN IF EXISTS `{1}`".format(doctype, fieldname)
		)


def get_approval_custom_fields():
	branch_fields = [
		_tab(
			"custom_ury_approval_control_tab",
			"URY Approval & Control",
			"company",
			"Branch-level approval, purchase price, budget, and backdated-entry controls.",
		),
		_section(
			"custom_ury_approval_control_section",
			"General Settings",
			"custom_ury_approval_control_tab",
			"Common settings used by all URY approval controls.",
		),
		_check(
			"custom_ury_master_approval_control",
			"Master Approval Control",
			"custom_ury_approval_control_section",
			description=(
				"Master switch for all URY approvals on this branch; the individual feature switch must also "
				"be enabled. Example: enable this and Enable Payment Approval to require payment approvals."
			),
		),
		{
			"fieldname": "custom_ury_period_admin_role",
			"fieldtype": "Link",
			"label": "Period Administration Role",
			"options": "Role",
			"default": "Finance Head",
			"insert_after": "custom_ury_master_approval_control",
			"description": "Role allowed to finalize and reopen P&L periods for this Branch.",
		},
		# Purchase total approval is switched off for now, so its settings are hidden.
		_section(
			"custom_ury_purchase_approval_section",
			"Purchase Approval",
			"custom_ury_period_admin_role",
			"Configure transaction-total approval. Item price hikes are controlled on each Item.",
		)
		| {"hidden": 1},
		_check(
			"custom_ury_enable_purchase_approval",
			"Enable Purchase Approval",
			"custom_ury_purchase_approval_section",
			description=(
				"Check company-currency grand total against Purchase Limits in Purchase Receipts and Purchase Invoices. "
				"Requires Master Approval Control. Amounts up to "
				"Level 1 need no total approval; higher amounts route to the highest matching level. Price-hike "
				"approval is independently controlled by Enable Price Control and the limits on each Item."
			),
		)
		| {"hidden": 1},
		_table(
			"custom_ury_purchase_approval_levels",
			"Purchase Approval Levels",
			"custom_ury_enable_purchase_approval",
			options="URY Purchase Approval Level",
			description=(
				"Share approver levels between purchase-price and purchase-total controls. Item limits determine "
				"price-hike routing. Purchase Limit is independent and used only by total approval. "
				"Every configured level requires a positive Purchase Limit, and limits must increase strictly "
				"with each level. The highest applicable threshold determines the required approver. "
				"Example: Level 1 = Restaurant Manager at 5000 and Level 2 = Finance Head at 10000."
			),
		)
		| {"hidden": 1},
		_section(
			"custom_ury_payment_approval_section",
			"Payment Approval",
			"custom_ury_purchase_approval_levels",
			"Configure approvals for Payment Entries and Employee Advances.",
		),
		_check(
			"custom_ury_enable_payment_approval",
			"Enable Payment Approval",
			"custom_ury_payment_approval_section",
			description=(
				"Require approval for branch Payment Entries and Employee Advances. Requires Master "
				"Approval Control. Example: route a bank payment of 150000 to the configured approver."
			),
		),
		{
			"fieldname": "custom_ury_default_bank_threshold",
			"fieldtype": "Currency",
			"label": "Default Payment Limit",
			"default": "100000",
			"insert_after": "custom_ury_enable_payment_approval",
			"description": (
				"Fallback amount limit used when a Payment Approval Rule has no threshold or when no rule "
				"matches the payment. Applies to all payment types. Example: with 5000, any payment of "
				"5000 or above requires approval when no specific rule applies."
			),
		},
		{
			"fieldname": "custom_ury_cash_approver_role",
			"fieldtype": "Link",
			"label": "Default Cash Approver Role",
			"options": "Role",
			"default": "Finance Head",
			"insert_after": "custom_ury_default_bank_threshold",
			"description": (
				"Fallback approver when no Payment Approval Rule matches a Cash payment. "
				"Example: Finance Head."
			),
		},
		{
			"fieldname": "custom_ury_advance_approver_role",
			"fieldtype": "Link",
			"label": "Default Advance Approver Role",
			"options": "Role",
			"default": "Finance Head",
			"insert_after": "custom_ury_cash_approver_role",
			"description": (
				"Fallback approver when no Payment Approval Rule matches an Employee Advance or Supplier Advance. "
				"Example: Finance Head."
			),
		},
		{
			"fieldname": "custom_ury_default_payment_approver_role",
			"fieldtype": "Link",
			"label": "Default Payment Approver Role",
			"options": "Role",
			"default": "Finance Head",
			"insert_after": "custom_ury_advance_approver_role",
			"description": (
				"Fallback approver for Bank, UPI and other payments when no Payment Approval Rule matches. "
				"Example: Finance Head."
			),
		},
		_table(
			"custom_ury_payment_approval_levels",
			"Payment Approval Rules",
			"custom_ury_default_payment_approver_role",
			description=(
				"Route payments by type, optional mode, amount threshold, and authority level. A level applies "
				"from its limit upwards; smaller payments need no approval. The limit is checked against the "
				"payment total and against the total paid so far on each bill. Example: Bank Level 1 = 50000 "
				"(Restaurant Manager) and Level 2 = 100000 (Finance Head). To approve every cash payment, add "
				"Cash Level 1 = 1. Journal Entries that pay money out follow the same rules."
			),
		),
		_section(
			"custom_ury_expense_approval_section",
			"Expense Approval",
			"custom_ury_payment_approval_levels",
			"Configure budget checks and approval routing for branch expenses.",
		),
		_check(
			"custom_ury_enable_expense_approval",
			"Enable Expense Approval",
			"custom_ury_expense_approval_section",
			description=(
				"Check applicable ERPNext Budget availability and require expense approval. Expenses within "
				"the available budget route to the Up to Budget role; expenses above the available budget route "
				"to the Above Budget role. Requires Master Approval Control."
			),
		),
		{
			"fieldname": "custom_ury_expense_up_to_budget_approval",
			"fieldtype": "Link",
			"label": "Expense Up to Budget Approval",
			"options": "Role",
			"insert_after": "custom_ury_enable_expense_approval",
			"description": "Role required to approve an expense whose amount is within the available budget.",
		},
		{
			"fieldname": "custom_ury_expense_above_budget_approval",
			"fieldtype": "Link",
			"label": "Expense Above Budget Approval",
			"options": "Role",
			"insert_after": "custom_ury_expense_up_to_budget_approval",
			"description": "Role required to approve an expense whose amount exceeds the available budget or when no applicable budget exists.",
		},
		_section(
			"custom_ury_backdated_section",
			"Backdated Control",
			"custom_ury_expense_above_budget_approval",
			"Control exception approvals for entries posted into locked periods.",
		),
		_check(
			"custom_ury_enable_backdated_control",
			"Enable Backdated Control",
			"custom_ury_backdated_section",
			description=(
				"Require exception approval for supported entries dated in a locked earlier period. "
				"Requires Master Approval Control. Example: approve a payment backdated to last month."
			),
		),
		{
			"fieldname": "custom_ury_backdated_lock_day",
			"fieldtype": "Int",
			"label": "Month Lock Day",
			"default": "5",
			"insert_after": "custom_ury_enable_backdated_control",
			"description": (
				"Day of the following month when the previous month becomes locked. Example: 5 means "
				"October entries become locked on November 5. The value is automatically capped to the "
				"actual number of days in the following month (e.g., February limits it to 28 or 29)."
			),
		},
		{
			"fieldname": "custom_ury_pnl_finalization_required",
			"fieldtype": "Check",
			"label": "P&L Finalization Required",
			"default": "0",
			"insert_after": "custom_ury_backdated_lock_day",
			"hidden": 1,
			"description": "This setting is currently unused and is retained for historical compatibility.",
		},
		_table_multiselect(
			"custom_ury_backdated_approval_roles",
			"Backdated Exception Approval Roles",
			"custom_ury_pnl_finalization_required",
			options="URY Backdated Approval Role",
			description=(
				"Select one or more roles allowed to approve backdated entries. The selected order "
				"determines the escalation sequence. Example: Restaurant Manager, then Finance Head."
			),
		),
	]
	fields = {"Branch": branch_fields}
	fields["Item"] = [
		_section(
			"custom_ury_price_control_section",
			"URY Purchase Price Control",
			"pricing_tab",
			description="Configure branch-wise warning thresholds and authority levels for purchase price hike approval.",
		),
		_check(
			"custom_ury_enable_price_control",
			"Enable Price Control",
			"custom_ury_price_control_section",
			description=(
				"Enable purchase price hike control for this item. When enabled, at least one valid Warning Limit "
				"or Approval Limit must be configured. Price limits represent the increase amount above the reference "
				"purchase price, not the final purchase rate."
			),
		),
		{
			"fieldname": "custom_ury_price_warning_limits",
			"fieldtype": "Table",
			"label": "Branch-wise Warning Limits",
			"options": "URY Item Price Warning Limit",
			"insert_after": "custom_ury_enable_price_control",
			"depends_on": "eval:doc.custom_ury_enable_price_control",
			"description": (
				"Configure per-branch warning thresholds. A valid row must have either a Warning Price Limit "
				"or a Warning Percentage Limit. The limit represents the price increase above the reference "
				"purchase price, not the final rate. Changing one value updates the other."
			),
		},
		{
			"fieldname": "custom_ury_price_approval_limits",
			"fieldtype": "Table",
			"label": "Approval Limits by Authority Level",
			"options": "URY Item Price Approval Limit",
			"insert_after": "custom_ury_price_warning_limits",
			"depends_on": "eval:doc.custom_ury_enable_price_control",
			"description": (
				"Authority levels and thresholds for purchase price hike approval. A valid row must have either "
				"an Approval Price Limit or an Approval Percentage Limit. The limit represents the price increase "
				"above the reference purchase price, not the final rate. Changing one value updates the other."
				"<br><br><b>How to add levels:</b> number the rows 1, 2, 3 without gaps and increase the limit in "
				"each row."
				"<br><b>How it works:</b> Level 1 is where approval starts; a smaller increase needs no approval. "
				"With one level, its approver handles every increase from that limit. With more levels, an increase "
				"between two limits goes to the approver of the higher level, and the last level handles the rest."
				"<br><b>Example:</b> Level 1 = 5 (Restaurant Manager), Level 2 = 10 (Restaurant Manager), "
				"Level 3 = 20 (Finance Head). Below 5: no approval. From 5 to below 10: Restaurant Manager. "
				"10 or more: Finance Head."
			),
		},
	]
	for doctype in (
		"Purchase Invoice",
		"Purchase Order",
		"Purchase Receipt",
		"Payment Entry",
		"Employee Advance",
		"Expense Claim",
	):
		fields[doctype] = [
			{
				"fieldname": "custom_ury_branch",
				"fieldtype": "Link",
				"label": "URY Branch",
				"options": "Branch",
				"insert_after": "company",
			}
		]
	fields["Payment Entry"].extend(
		[
			{
				"fieldname": "custom_ury_payment_category",
				"fieldtype": "Select",
				"label": "URY Payment Category",
				"options": "\nStatutory\nElectricity\nInternet\nUtility",
				"insert_after": "custom_ury_branch",
				"description": (
					"Optional statutory or utility classification. Configure a matching Payment Approval Rule "
					"on the URY Branch; normal payments should leave this blank."
				),
			},
			{
				"fieldname": "custom_ury_payment_exposure_snapshot",
				"fieldtype": "Long Text",
				"label": "URY Payment Exposure Snapshot",
				"hidden": 1,
				"read_only": 1,
				"no_copy": 1,
				"insert_after": "custom_ury_payment_category",
			},
		]
	)
	for doctype in ("Purchase Invoice", "Purchase Order", "Purchase Receipt"):
		fields[doctype].append(
			{
				"fieldname": "custom_ury_price_control_snapshot",
				"fieldtype": "Long Text",
				"label": "URY Price Control Snapshot",
				"hidden": 1,
				"read_only": 1,
				"no_copy": 1,
				"insert_after": "custom_ury_branch",
			}
		)
	fields["Employee Advance"].extend(
		[
			{
				"fieldname": "custom_ury_expense_account",
				"fieldtype": "Link",
				"label": "URY Budget Expense Account",
				"options": "Account",
				"insert_after": "custom_ury_branch",
			},
			{
				"fieldname": "custom_ury_cost_center",
				"fieldtype": "Link",
				"label": "URY Budget Cost Center",
				"options": "Cost Center",
				"insert_after": "custom_ury_expense_account",
			},
		]
	)
	return fields


def _tab(fieldname, label, insert_after, description):
	return {
		"fieldname": fieldname,
		"fieldtype": "Tab Break",
		"label": label,
		"insert_after": insert_after,
		"description": description,
	}


def _section(fieldname, label, insert_after, description=None):
	return {
		"fieldname": fieldname,
		"fieldtype": "Section Break",
		"label": label,
		"collapsible": 1,
		"insert_after": insert_after,
		"description": description,
	}


def _check(fieldname, label, insert_after, default="0", description=None):
	return {
		"fieldname": fieldname,
		"fieldtype": "Check",
		"label": label,
		"default": default,
		"insert_after": insert_after,
		"description": description,
	}


def _table(fieldname, label, insert_after, description=None, options="URY Approval Level"):
	return {
		"fieldname": fieldname,
		"fieldtype": "Table",
		"label": label,
		"options": options,
		"insert_after": insert_after,
		"description": description,
	}


def _table_multiselect(fieldname, label, insert_after, description=None, options=None):
	return {
		"fieldname": fieldname,
		"fieldtype": "Table MultiSelect",
		"label": label,
		"options": options,
		"insert_after": insert_after,
		"description": description,
	}
