import frappe
import os
import click
from frappe import _

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

def after_install():
    create_custom_fields(get_custom_fields())
    add_roles_to_administrator()
    hide_setup_sidebar_options()
    setup_pos_invoice_print_fields()

def setup_pos_invoice_print_fields():
    """Ensure mode of payment and discount fields are visible in POS Invoice standard print format."""
    fields_to_unhide = [
        ("POS Invoice", "additional_discount_percentage", "print_hide", "0", "Check"),
        ("POS Invoice", "additional_discount_percentage", "print_hide_if_no_value", "1", "Check"),
        ("POS Invoice", "discount_amount", "print_hide", "0", "Check"),
        ("POS Invoice", "discount_amount", "print_hide_if_no_value", "1", "Check"),
        ("POS Invoice", "payments", "print_hide", "0", "Check"),
        ("POS Invoice", "paid_amount", "print_hide", "0", "Check"),
        ("POS Invoice", "change_amount", "print_hide", "0", "Check"),
        ("POS Invoice", "change_amount", "print_hide_if_no_value", "1", "Check"),
        ("Sales Invoice Payment", "type", "print_hide", "1", "Check"),
    ]

    for dt, fn, prop, val, ptype in fields_to_unhide:
        frappe.make_property_setter(
            {
                "doctype": dt,
                "doctype_or_field": "DocField",
                "fieldname": fn,
                "property": prop,
                "value": val,
                "property_type": ptype,
            }
        )


def hide_setup_sidebar_options():
	"""Hide Access, Email, Data, and Integrations options from the Setup sidebar."""
	if not frappe.db.table_exists("Sidebar Item"):
		return

	items_to_hide = (
		# Access
		"Access",
		"Role",
		"Role Permissions",
		"User Permissions",
		"Authorization Rule",
		# Email
		"Email",
		"Email Account",
		"Email Template",
		"Email Digest",
		# Data
		"Data",
		"Data Import",
		"Rename Tool",
		"Bulk Transaction Log",
		"Transaction Deletion Record",
		# Integrations
		"Integrations",
		"Incoming Call Settings",
		"Voice Call Settings",
		"Call Log",
		"Telephony Call Type",
		"Communication Medium",
		"Code List",
		"Common Code",
	)
	frappe.db.sql(
		"""
		UPDATE `tabSidebar Item`
		SET hidden = 1
		WHERE parent = 'Setup' AND label IN %s
		""",
		(items_to_hide,),
	)
	frappe.clear_cache()

def add_roles_to_administrator():
    try:
        user = frappe.get_doc("User", "Administrator")
        user.add_roles("URY Cashier", "URY Manager", "URY Captain")
    except Exception as e:
        frappe.log_error(f"Failed to add URY roles to Administrator: {e}", "URY Setup Error")
        
def before_uninstall():
	delete_custom_fields(get_custom_fields())
 
def get_custom_fields():
	"""URY specific custom fields that need to be added to the masters in ERPNext"""
	return {
     	"POS Invoice": [
				{
					"fieldname": "mobile_number",
					"fieldtype": "Data",
					"fetch_from": "customer.mobile_number",
					"label": "Mobile Number",
					"insert_after": "customer_name",
					"translatable": 0,
				},
				{
					"fieldname": "order_info",
					"fieldtype": "Section Break",
					"label": "Order Info",
					"insert_after": "return_against",
				},
				{
					"fieldname": "order_type",
					"fieldtype": "Select",
					"default": "Dine In",
					"label": "Order Type",
					"options": "\nDine In\nTake Away\nDelivery\nPhone In\nAggregators",
					"insert_after": "order_info",
					"translatable": 0
				},
				{
					"fieldname": "waiter",
					"fieldtype": "Data",
					"label": "Waiter",
					"read_only": 0,
					"insert_after": "order_type",
					"translatable": 0
				},
				{
					"fieldname": "column_break_rwbwf",
					"fieldtype": "Column Break",
					"insert_after": "waiter"
				},
				{
					"fieldname": "no_of_pax",
					"fieldtype": "Data",
					"label": "Pax",
					"insert_after": "column_break_rwbwf",
					"read_only": 0,
					"translatable": 0
				},
				{
					"fieldname": "cashier",
					"fieldtype": "Data",
					"label": "Cashier",
					"insert_after": "no_of_pax",
					"read_only": 0,
					"translatable": 0
				},
				{
					"fieldname": "invoice_printed",
					"fieldtype": "Check",
					"label": "Invoice Printed",
					"insert_after": "cashier",
					"read_only": 1,
				},
				{
					"fieldname": "invoice_created",
					"fieldtype": "Check",
					"label": "Invoice Created",
					"insert_after": "invoice_printed",
					"read_only": 0,
					"hidden": 1,
				},
				{
					"fieldname": "restaurant_info",
					"fieldtype": "Section Break",
					"label": "Restaurant Info",
					"insert_after": "invoice_created",
				},
				{
					"fieldname": "restaurant",
					"fieldtype": "Link",
					"insert_after": "restaurant_info",
					"label": "Restaurant",
					"options": "URY Restaurant",
					"read_only": 0,
					"hidden": 1,
					"reqd": 0,
					"description": "DEPRECATED: Will be removed in future. Use Branch instead.",
				},
				{
					"fieldname": "branch",
					"fieldtype": "Link",
					"insert_after": "restaurant",
					"label": "Branch",
					"options": "Branch",
					"read_only": 0,
				},
				{
					"fieldname": "restaurant_table",
					"fieldtype": "Link",
					"insert_after": "branch",
					"label": "Restaurant Table",
					"options": "URY Table",
					"read_only": 0,
				},
				{
					"fieldname": "custom_merged_tables",
					"fieldtype": "Data",
					"insert_after": "restaurant_table",
					"label": "Merged Tables",
					"read_only": 1,
				},
				{
					"fieldname": "custom_split_from",
					"fieldtype": "Link",
					"insert_after": "custom_merged_tables",
					"label": "Split From",
					"options": "POS Invoice",
					"read_only": 1,
				},
				{
					"fieldname": "custom_split_group",
					"fieldtype": "Data",
					"insert_after": "custom_split_from",
					"label": "Split Group",
					"read_only": 1,
				},
				{
					"fieldname": "column_break_gd1mq",
					"fieldtype": "Column Break",
					"insert_after": "restaurant_table",
				},
				{
					"fieldname": "arrived_time",
					"fieldtype": "Time",
					"insert_after": "column_break_gd1mq",
					"label": "Arrived Time"
				},
				{
					"fieldname": "total_spend_time",
					"fieldtype": "Time",
					"insert_after": "arrived_time",
					"label": "Total Spend Time"
				},
				{
					"fieldname": "self_ordering_info",
					"fieldtype": "Section Break",
					"label": "Self Ordering Info",
					"insert_after": "total_spend_time",
					"collapsible": 1,
				},
				{
					"fieldname": "custom_order_source",
					"fieldtype": "Select",
					"default": "POS",
					"options": "\nPOS\nCaptain\nQR Table\nQR Pickup\nKiosk\nTable Tablet",
					"label": "Order Source",
					"insert_after": "self_ordering_info",
					"read_only": 1,
					"translatable": 0,
				},
				{
					"fieldname": "column_break_selford",
					"fieldtype": "Column Break",
					"insert_after": "custom_order_source",
				},
				{
					"fieldname": "custom_ordering_device",
					"fieldtype": "Link",
					"options": "URY Ordering Device",
					"label": "Ordering Device",
					"insert_after": "column_break_selford",
					"read_only": 1,
				},
				{
					"fieldname": "custom_ordering_session",
					"fieldtype": "Link",
					"options": "URY Ordering Session",
					"label": "Ordering Session",
					"insert_after": "custom_ordering_device",
					"read_only": 1,
				}
				],

		"Sales Invoice": [
					{
					"fieldname": "mobile_number",
					"fieldtype": "Data",
					"fetch_from": "customer.mobile_number",
					"label": "Mobile Number",
					"insert_after": "customer_name",
					"translatable": 0,
				},
				{
					"fieldname": "order_info",
					"fieldtype": "Section Break",
					"label": "Order Info",
					"insert_after": "return_against",
				},
				{
					"fieldname": "order_type",
					"fieldtype": "Select",
					"default": "Dine In",
					"fetch_from": "customer.mobile_number",
					"label": "Order Type",
					"options": "\nDine In\nTake Away\nDelivery\nPhone In\nAggregators",
					"insert_after": "order_info",
					"translatable": 0
				},
				{
					"fieldname": "waiter",
					"fieldtype": "Data",
					"label": "Waiter",
					"read_only": 0,
					"insert_after": "order_type",
					"translatable": 0
				},
				{
					"fieldname": "column_break_rwbwf",
					"fieldtype": "Column Break",
					"insert_after": "waiter"
				},
				{
					"fieldname": "no_of_pax",
					"fieldtype": "Data",
					"label": "Pax",
					"insert_after": "column_break_rwbwf",
					"read_only": 0,
					"translatable": 0
				},
				{
					"fieldname": "cashier",
					"fieldtype": "Data",
					"label": "Cashier",
					"insert_after": "no_of_pax",
					"read_only": 0,
					"translatable": 0
				},
				{
					"fieldname": "restaurant_info",
					"fieldtype": "Section Break",
					"label": "Restaurant Info",
					"insert_after": "invoice_created",
				},
				{
					"fieldname": "restaurant",
					"fieldtype": "Link",
					"insert_after": "restaurant_info",
					"label": "Restaurant",
					"options": "URY Restaurant",
					"read_only": 0,
					"hidden": 1,
					"reqd": 0,
					"description": "DEPRECATED: Will be removed in future. Use Branch instead.",
				},
				{
					"fieldname": "branch",
					"fieldtype": "Link",
					"insert_after": "restaurant",
					"label": "Branch",
					"options": "Branch",
					"read_only": 0,
				},
				{
					"fieldname": "restaurant_table",
					"fieldtype": "Link",
					"insert_after": "branch",
					"label": "Restaurant Table",
					"options": "URY Table",
					"read_only": 0,
				},
				{
					"fieldname": "column_break_gd1mq",
					"fieldtype": "Column Break",
					"insert_after": "restaurant_table",
				},
				{
					"fieldname": "arrived_time",
					"fieldtype": "Time",
					"insert_after": "column_break_gd1mq",
					"label": "Arrived Time"
				},
				{
					"fieldname": "total_spend_time",
					"fieldtype": "Time",
					"insert_after": "arrived_time",
					"label": "Total Spend Time"
				}
				],

		"POS Profile": [
			{
				"fieldname": "restaurant_info",
				"fieldtype": "Section Break",
				"label": "Restaurant Info",
				"insert_after": "company_address",
			},
			{
				"fieldname": "restaurant",
				"fieldtype": "Link",
				"insert_after": "restaurant_info",
				"label": "Restaurant",
				"options": "URY Restaurant",
				"hidden": 1,
				"reqd": 0,
				"description": "DEPRECATED: Will be removed in future. Use Branch instead.",
			},
			{
				"fieldname": "column_break_c10ag",
				"fieldtype": "Column Break",
				"insert_after": "restaurant",
			},
			{
				"fieldname": "branch",
				"fieldtype": "Link",
				"insert_after": "column_break_c10ag",
				"label": "Branch",
				"options": "Branch"
			},
			{
				"fieldname": "printer_info",
				"fieldtype": "Section Break",
				"label": "Printer Info",
				"insert_after": "branch",
			},
			{
				"depends_on": "eval:doc.qz_print != 1" , 
				"fieldname": "printer_settings",
				"fieldtype": "Table",
				"insert_after": "printer_info",
				"label": "Printer Settings",
				"options": "URY Printer Settings"
			},
			{
				"fieldname": "qz_print",
				"fieldtype": "Check",
				"label": "QZ Print",
				"insert_after": "printer_settings"
			},
			{
				"depends_on": "qz_print",
				"fieldname": "qz_host",
				"fieldtype": "Data",
				"insert_after": "qz_print",
				"label": "QZ Host",
				"translatable": 0,
			},
			{
				"fieldname": "custom_enable_payment_without_printing",
				"fieldtype": "Check",
				"label": "Enable Payment Without Printing",
				"description": "Allow payment without requiring prior invoice printing in POS",
				"insert_after": "show_image",
				"default": 0,
			},
			{
				"fieldname": "custom_disable_print_status_tracking",
				"fieldtype": "Check",
				"insert_after": "qz_host",
				"label": "Disable Print & Printer Status Tracking",
				"description": "When enabled, hides the printer status indicator in POS.",
			},
			{
				"fieldname": "custom_disable_cart_kot_status",
				"fieldtype": "Check",
				"insert_after": "custom_disable_print_status_tracking",
				"label": "Hide KOT Status in POS Cart",
				"description": "When enabled, hides the kitchen status badge (Sent, Preparing, Ready, Served) on items in the POS order cart.",
				"default": 0,
			}
		],
  
		"POS Opening Entry": [
			{
				"fieldname": "restaurant_info",
				"fieldtype": "Section Break",
				"label": "Restaurant Info",
				"insert_after": "user",
			},
			{
				"fieldname": "restaurant",
				"fieldtype": "Link",
				"insert_after": "restaurant_info",
				"label": "Restaurant",
				"options": "URY Restaurant",
				"hidden": 1,
				"reqd": 0,
				"description": "DEPRECATED: Will be removed in future. Use Branch instead."
			},
			{
				"fieldname": "column_break_e3dky",
				"fieldtype": "Column Break",
				"insert_after": "restaurant",
			},
			{
				"fieldname": "branch",
				"fieldtype": "Link",
				"insert_after": "column_break_e3dky",
				"label": "Branch",
				"options": "Branch",
				"reqd": 1
			}
		],

		"POS Closing Entry": [
			{
				# Mirrors "POS Opening Entry-branch": stock_count_gate.py's
				# validate_pos_closing_entry() needs doc.branch to resolve the
				# per-branch "Stock Count Gate" Alert Rule. Standard POS Closing
				# Entry has no branch field, which used to raise an
				# AttributeError on any bench where this field was never
				# created (see v3_19.add_pos_closing_entry_branch_field patch).
				"fieldname": "branch",
				"fieldtype": "Link",
				"insert_after": "pos_opening_entry",
				"label": "Branch",
				"options": "Branch",
				"fetch_from": "pos_profile.branch",
				"fetch_if_empty": 1,
				"read_only": 1,
			}
		],

		"Price List": [
			{
				"fieldname": "restaurant_menu",
				"fieldtype": "Link",
				"options": "URY Menu",
				"label": "Restaurant Menu",
				"insert_after": "currency",
			}
		],
  
		"Branch": [
			{
				"fieldname": "user",
				"fieldtype": "Table",
				"options": "URY User",
				"label": "User",
				"insert_after": "branch",
				"reqd": 1
			},
			{
				"fieldname": "custom_restaurant_details_section",
				"fieldtype": "Section Break",
				"label": "Restaurant Details",
				"collapsible": 1,
				"insert_after": "custom_avg_table_time_last_week",
			},
			{
				"fieldname": "custom_invoice_series_prefix",
				"fieldtype": "Data",
				"label": "Invoice Series Prefix",
				"insert_after": "custom_restaurant_details_section",
			},
			{
				"fieldname": "custom_aggregator_series_prefix",
				"fieldtype": "Data",
				"label": "Aggregator Series Prefix",
				"insert_after": "custom_invoice_series_prefix",
			},
			{
				"fieldname": "custom_active_menu",
				"fieldtype": "Link",
				"label": "Default Menu",
				"options": "URY Menu",
				"insert_after": "custom_aggregator_series_prefix",
			},
			{
				"fieldname": "custom_default_tax_template",
				"fieldtype": "Link",
				"label": "Default Tax Template",
				"options": "Sales Taxes and Charges Template",
				"insert_after": "custom_active_menu",
			},
			{
				"fieldname": "custom_column_break_restaurant",
				"fieldtype": "Column Break",
				"insert_after": "custom_default_tax_template",
			},
			{
				"fieldname": "custom_default_room",
				"fieldtype": "Link",
				"label": "Default Room",
				"options": "URY Room",
				"insert_after": "custom_column_break_restaurant",
			},
			{
				"fieldname": "custom_room_wise_menu",
				"fieldtype": "Check",
				"label": "Room Wise Menu",
				"default": "0",
				"insert_after": "custom_default_room",
			},
			{
				"fieldname": "custom_menu_for_room",
				"fieldtype": "Table",
				"label": "Menu for Room",
				"options": "Menu for Room",
				"depends_on": "eval:doc.custom_room_wise_menu",
				"insert_after": "custom_room_wise_menu",
			},
			{
				"fieldname": "custom_order_type_wise_menu",
				"fieldtype": "Check",
				"label": "Order Type Wise Menu",
				"default": "0",
				"insert_after": "custom_menu_for_room",
			},
			{
				"fieldname": "custom_order_type_menu",
				"fieldtype": "Table",
				"label": "Order Type Menu",
				"options": "Order Type Menu",
				"depends_on": "eval:doc.custom_order_type_wise_menu",
				"insert_after": "custom_order_type_wise_menu",
			}
		],

		"Customer": [
			{
				"fieldname": "mobile_number",
				"fieldtype": "Data",
				"label": "Mobile Number",
				"insert_after": "customer_name",
				"translatable": 0,
				"reqd": 0
			},
		],

		"POS Invoice Iten": [
			{
				"fieldname": "comment",
				"fieldtype": "Data",
				"label": "Comment",
				"insert_after": "description",
				"translatable": 0
			}
		],

		"Network Printer Settings": [
			{
				"fieldname": "custom_printer_queue_name",
				"fieldtype": "Data",
				"insert_after": "printer_name",
				"label": "Printer Queue Name",
				"description": "CUPS queue name for this printer. Used by URY Print Job and printer health matching.",
				"translatable": 0,
			}
		],

		"URY KOT": [
			{
				"fieldname": "custom_merged_tables",
				"fieldtype": "Data",
				"insert_after": "restaurant_table",
				"label": "Merged Tables",
				"read_only": 1,
			},
		],
		"Stock Entry": [
			{
				"fieldname": "branch",
				"fieldtype": "Link",
				"label": "Branch",
				"options": "Branch",
				"insert_after": "company",
			},
			{
				"fieldname": "custom_ury_posting_intent",
				"fieldtype": "Data",
				"label": "URY Posting Intent",
				"insert_after": "remarks",
				"read_only": 1,
				"search_index": 1,
				"translatable": 0,
			},
			{
				"fieldname": "custom_ury_batch_request",
				"fieldtype": "Data",
				"label": "URY Batch Request",
				"description": "Idempotency key for a Start Batch/Receive Batch request posted by ury_batch_manufacture_service.py. Indexed for exact-match FOR UPDATE dedupe lookups, same pattern as custom_ury_posting_intent.",
				"insert_after": "custom_ury_posting_intent",
				"read_only": 1,
				"search_index": 1,
				"translatable": 0,
			},
		],

		"Production Plan": [
			# Main tab -- compact 2-column URY identity section after company.
			# Do NOT put a Tab Break here: that would pull po_items / mr_items
			# onto the URY tab. The URY tab is appended after amended_from.
			{
				"fieldname": "custom_ury_section",
				"fieldtype": "Section Break",
				"label": "URY",
				"insert_after": "company",
				"collapsible": 1,
			},
			{
				"fieldname": "custom_ury_sales_plan",
				"fieldtype": "Link",
				"options": "URY Sales Plan",
				"label": "URY Sales Plan",
				"description": "Reverse link to the URY Sales Plan this Production Plan was created from. Source of truth for open-or-create.",
				"insert_after": "custom_ury_section",
				"read_only": 1,
				"allow_on_submit": 1,
				"search_index": 1,
			},
			{
				"fieldname": "custom_ury_department",
				"fieldtype": "Link",
				"options": "URY Production Department",
				"label": "URY Production Department",
				"description": "The plan's one department (Wave 0 / one-Production-Plan-per-department).",
				"insert_after": "custom_ury_sales_plan",
				"read_only": 1,
			},
			{
				"fieldname": "custom_ury_production_block",
				"fieldtype": "Link",
				"options": "URY Production Block",
				"label": "URY Production Block",
				"insert_after": "custom_ury_department",
				"read_only": 1,
				"in_standard_filter": 1,
			},
			{
				"fieldname": "custom_ury_block_refreshed_at",
				"fieldtype": "Datetime",
				"label": "Block Quantities Refreshed At",
				"description": "Empty while quantities are indicative (computed at Sales Plan lock).",
				"insert_after": "custom_ury_production_block",
				"read_only": 1,
			},
			{
				"fieldname": "custom_ury_release_override_reason",
				"fieldtype": "Small Text",
				"label": "Release Override Reason",
				"insert_after": "custom_ury_block_refreshed_at",
				"read_only": 1,
				"allow_on_submit": 1,
			},
			{
				"fieldname": "custom_ury_column_break",
				"fieldtype": "Column Break",
				"insert_after": "custom_ury_department",
			},
			{
				"fieldname": "custom_ury_department_warehouse",
				"fieldtype": "Link",
				"options": "Warehouse",
				"label": "URY Department Warehouse",
				"description": "The plan's one Department Warehouse. Source and target for the Store-to-Department transfer, and the fg_warehouse for this plan's Work Orders (D13).",
				"insert_after": "custom_ury_column_break",
				"read_only": 1,
			},
			{
				"fieldname": "custom_ury_production_state",
				"fieldtype": "Select",
				"options": "\nAwaiting Materials\nReady for Production\nProcessing\nProduction Completed\nProduction Failed",
				"label": "URY Production State",
				"description": "How far this department's execution has got. Distinct from whether the plan is still current against its Sales Plan snapshot (D12).",
				"insert_after": "custom_ury_department_warehouse",
				"read_only": 1,
			},
			{
				"fieldname": "custom_ury_production_started_at",
				"fieldtype": "Datetime",
				"label": "URY Production Started At",
				"description": "When the current or most recent Prepare Production attempt started.",
				"insert_after": "custom_ury_production_state",
				"read_only": 1,
			},
			# URY tab -- after the last ERPNext field so assembly / MR tables stay
			# on the main tab. Sections + columns instead of a single stack.
			{
				"fieldname": "custom_ury_tab",
				"fieldtype": "Tab Break",
				"label": "URY",
				"insert_after": "amended_from",
			},
			{
				"fieldname": "custom_ury_snapshot_section",
				"fieldtype": "Section Break",
				"label": "Sales Plan Snapshot",
				"insert_after": "custom_ury_tab",
			},
			{
				"fieldname": "custom_ury_snapshot_hash",
				"fieldtype": "Data",
				"label": "Sales Plan Snapshot Hash",
				"description": "Approval snapshot hash of the Sales Plan at creation; a mismatch means the Sales Plan changed since.",
				"insert_after": "custom_ury_snapshot_section",
				"read_only": 1,
				"allow_on_submit": 1,
			},
			{
				"fieldname": "custom_ury_stock_offset",
				"fieldtype": "Long Text",
				"label": "Usable Stock at Creation",
				"description": "JSON: usable prepared stock per item and warehouse measured when this plan was created and subtracted from demand before Minimum Production Qty rounding. Frozen so later steps use the same quantities.",
				"insert_after": "custom_ury_snapshot_hash",
				"read_only": 1,
				"allow_on_submit": 1,
			},
			{
				"fieldname": "custom_ury_result_section",
				"fieldtype": "Section Break",
				"label": "Prepare Result",
				"insert_after": "custom_ury_stock_offset",
			},
			{
				"fieldname": "custom_ury_production_result",
				"fieldtype": "Long Text",
				"label": "URY Production Result",
				"description": "JSON: blockers, generated documents, and timings from the most recent Prepare Production attempt.",
				"insert_after": "custom_ury_result_section",
				"read_only": 1,
			},
			{
				"fieldname": "custom_ury_execution_section",
				"fieldtype": "Section Break",
				"label": "Job Execution",
				"insert_after": "custom_ury_production_result",
			},
			{
				"fieldname": "custom_ury_execution_job_id",
				"fieldtype": "Data",
				"label": "URY Execution Job ID",
				"description": "The background (RQ) job handle for the current or most recent execution attempt (D17).",
				"insert_after": "custom_ury_execution_section",
				"read_only": 1,
			},
			{
				"fieldname": "custom_ury_execution_attempt",
				"fieldtype": "Int",
				"label": "URY Execution Attempt",
				"description": "Incremented per execution attempt; written onto the documents that attempt generates (D17).",
				"insert_after": "custom_ury_execution_job_id",
				"read_only": 1,
			},
			{
				"fieldname": "custom_ury_execution_column",
				"fieldtype": "Column Break",
				"insert_after": "custom_ury_execution_attempt",
			},
			{
				"fieldname": "custom_ury_execution_heartbeat",
				"fieldtype": "Datetime",
				"label": "URY Execution Heartbeat",
				"description": "Updated by the running job as it progresses. Used with production_job_stale_minutes to decide whether an attempt is recoverable (D17).",
				"insert_after": "custom_ury_execution_column",
				"read_only": 1,
			},
			{
				"fieldname": "custom_ury_execution_step",
				"fieldtype": "Data",
				"label": "URY Execution Step",
				"description": "The current step of the running or most recent execution attempt, for the UI and for diagnosis (D17).",
				"insert_after": "custom_ury_execution_heartbeat",
				"read_only": 1,
			},
		],

		"Production Plan Item": [
			{
				"fieldname": "custom_ury_no_work_order",
				"fieldtype": "Check",
				"label": "URY No Work Order",
				"description": (
					"Advisory marker for a MADE_TO_ORDER row's own target: this row exists so "
					"ERPNext's mandatory po_items constraint is satisfied, but must never get a "
					"Work Order -- an MTO item is produced only from the actual order, never in "
					"advance. The executor already skips it; ury_work_order_hooks is the actual "
					"server-side guard, refusing any Work Order linked to a Production Plan Item "
					"row with this flag set, regardless of who tries to create one."
				),
				"insert_after": "warehouse",
				"read_only": 1,
			},
			{
				"fieldname": "custom_ury_suggested_qty",
				"fieldtype": "Float",
				"label": "Suggested Qty",
				"insert_after": "custom_ury_no_work_order",
				"read_only": 1,
			},
			{
				"fieldname": "custom_ury_block_demand",
				"fieldtype": "Float",
				"label": "Block Demand",
				"insert_after": "custom_ury_suggested_qty",
				"read_only": 1,
			},
			{
				"fieldname": "custom_ury_carried_shortfall",
				"fieldtype": "Float",
				"label": "Carried Shortfall",
				"insert_after": "custom_ury_block_demand",
				"read_only": 1,
			},
			{
				"fieldname": "custom_ury_usable_stock",
				"fieldtype": "Float",
				"label": "Usable Stock",
				"insert_after": "custom_ury_carried_shortfall",
				"read_only": 1,
			},
			{
				"fieldname": "custom_ury_net_qty",
				"fieldtype": "Float",
				"label": "Net Qty",
				"insert_after": "custom_ury_usable_stock",
				"read_only": 1,
			},
			{
				"fieldname": "custom_ury_rounded_qty",
				"fieldtype": "Float",
				"label": "Batch Rounded Qty",
				"insert_after": "custom_ury_net_qty",
				"read_only": 1,
			},
			{
				"fieldname": "custom_ury_minimum_applied",
				"fieldtype": "Check",
				"label": "Minimum Applied",
				"insert_after": "custom_ury_rounded_qty",
				"read_only": 1,
			},
		],

		"URY Sales Plan": [
			{
				"fieldname": "custom_ury_production_plan",
				"fieldtype": "Link",
				"options": "Production Plan",
				"label": "Production Plan",
				"description": "Deprecated (D11): a Sales Plan now creates one Production Plan per department, so this single-value link can no longer be the source of truth. Hidden; kept for compatibility rather than deleted. Was populated by ury.ury.api.ury_sales_plan_auto_production_plan.",
				"insert_after": "status",
				"read_only": 1,
				"no_copy": 1,
				"hidden": 1,
			},
		],

    }
 
def delete_custom_fields(custom_fields):
    for doctype, fields in custom_fields.items():
        frappe.db.delete(
			"Custom Field",
			{
				"fieldname": ("in", [field["fieldname"] for field in fields]),
				"dt": doctype,
			},
		)
        
        frappe.clear_cache(doctype=doctype)
 
 
    
