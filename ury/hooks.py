from . import __version__ as app_version

app_name = "ury"
app_title = "URY"
app_publisher = "Tridz Technologies Pvt. Ltd"
app_description = "A Complete Restaurant Order Taking Software"
app_email = "info@tridz.com"
app_license = "agpl-3.0"
app_logo_url = "/assets/ury/Images/ury-logo.jpg"
app_icon_title = "URY"
required_apps = ["erpnext"]
# Includes in <head>
# ------------------
add_to_apps_screen = [
  {
    "name": "ury",
    "logo": "/assets/ury/Images/ury.png",
    "title": "URY",
    "route": "/ury",
    "has_permission": "ury.permission.check_app_permission"
  }
]
# include js, css files in header of desk.html
# app_include_css = "/assets/ury/css/ury.css"
app_include_js = [
    "/assets/ury/js/approval_review.js",
    "/assets/ury/js/setup_redirect.js",
    "/assets/ury/js/quick_entry.js",
    "/assets/ury/js/pos_print.js",
    "/assets/ury/js/restrict_qty_edit_pos.js",
    "/assets/ury/js/ury_pos_kot.js",
    # Floating "Back to <App>" chip for users a URY SPA sent into the desk.
    # See ury/public/js/return_to_app.js and packages/core/src/frappe/deskLink.ts.
    "/assets/ury/js/return_to_app.js",
    # Keep only the current section of the URY sidebar open.
    "/assets/ury/js/sidebar_focus_section.js",
    "/assets/ury/js/remove_duplicates.js",
    "/assets/ury/js/journal_entry.js",
    "/assets/ury/js/round_off_limit_exceed.js",
    "/assets/ury/js/restrict_customer_group_change.js",
    "/assets/ury/js/ury_order_checklist.js",
    "/assets/ury/js/autofetch_fields.js",
    "/assets/ury/js/insights_guard.js",
]

# include js, css files in header of web template
# web_include_css = "/assets/ury/css/ury.css"
# web_include_js = "/assets/ury/js/ury.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "ury/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
page_js = {"point-of-sale": ["public/js/pos_extend.js"]}

# include js in doctype views
doctype_js = {
    "POS Closing Entry": "ury/public/js/pos_closing_entry.js",
    "Production Plan": [
        "public/js/production_plan_cancel_guard.js",
        "public/js/production_plan_prepare.js",
    ],
    "Item": "public/js/item_price_control.js",
    "Purchase Receipt": "public/js/approval_documents.js",
    "Purchase Invoice": "public/js/approval_documents.js",
    "Payment Entry": "public/js/approval_documents.js",
    "Employee Advance": "public/js/approval_documents.js",
    "Expense Claim": "public/js/approval_documents.js",
    "Material Request": "public/js/approval_documents.js",
    "Journal Entry": "public/js/approval_documents.js",
    "POS Invoice": [
        "public/js/pos_invoice_cancel_reason.js",
        "public/js/approval_documents.js",
    ],
    "Sales Invoice": "public/js/approval_documents.js",
    "Stock Entry": "public/js/approval_documents.js",
    "Stock Reconciliation": "public/js/approval_documents.js",
}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Splash Image in Website Settings
website_context = {"splash_image": "/assets/ury/Images/ury-logo.jpg"}

website_route_rules = [
    {"from_route": "/urypos/<path:app_path>", "to_route": "urypos"},
    # /order kept as a redirect-compatible alias below; /ury/order is the
    # canonical route going forward (new app, no live QR codes/bookmarks
    # to break). Established routes (urypos, pos, mosaic) are intentionally
    # NOT renamed here -- that would risk breaking printed QR codes or
    # staff muscle memory on a system that may already be in real use;
    # renaming those needs its own deliberate, communicated migration.
    {"from_route": "/order/<path:app_path>", "to_route": "order"},
    {"from_route": "/ury/order/<path:app_path>", "to_route": "order"},
    {"from_route": "/mosaic/<path:app_path>", "to_route": "mosaic"},
    # Staff Serve PWA — must precede the generic /ury/<path> catchall.
    # Exact + trailing-slash + nested SPA paths; SW is a more-specific rule
    # so /ury/serve/sw.js is not swallowed by the SPA page.
    {"from_route": "/ury/serve/sw.js", "to_route": "serve-sw.js"},
    {"from_route": "/ury/serve", "to_route": "serve"},
    {"from_route": "/ury/serve/", "to_route": "serve"},
    {"from_route": "/ury/serve/<path:app_path>", "to_route": "serve"},
    # Chairman Brief PWA (executive slides) — same shape as Serve above; the
    # /ury/brief itself is served by Huf (HUF App "brief", www_template brief_app); only the WhatsApp
    # token landing page needs a route rule.
    {"from_route": "/ury/brief/go", "to_route": "brief_app"},
    # Pass-through rules so the /ury/<path> catch-all below does not swallow what Huf serves.
    {"from_route": "/ury/brief/sw.js", "to_route": "ury/brief/sw.js"},
    {"from_route": "/ury/brief/", "to_route": "ury/brief"},
    {"from_route": "/ury/brief", "to_route": "ury/brief"},
    {"from_route": "/ury/<path:app_path>", "to_route": "ury"},
    {"from_route": "/setup-wizard", "to_route": "ury"},
    {"from_route": "/pos/<path:app_path>", "to_route": "pos"},
]

setup_wizard_requires = [
    "assets/erpnext/js/setup_wizard.js",
    "assets/ury/js/setup_wizard.js",
]

setup_wizard_stages = "ury.setup.setup_wizard.get_setup_stages"

# Frappe reports a failed background setup only over the realtime socket.
# Record it server-side as well so the wizard can report the failure over
# HTTP when the socket is unreachable (see get_setup_progress_status).
setup_wizard_exception = "ury.ury.api.minimal.setup_organization.record_setup_failure"

ury_demo_master_doctypes = [
    "Gender",
    "Item Group",
    "Item",
    "Item Price",
    "Customer Group",
    "Customer",
    "User",
    "Employee",
    "BOM",
    "Supplier Group",
    "Supplier",
    "Branch",
    "URY Menu Course",
    "URY Menu",
    "URY Room",
    "URY Table",
    "Product Bundle",
    "POS Profile",
    "URY Production Department",
    "URY Production Unit",
    "URY Item Production Configuration",
    "URY Branch Stock Policy",
    "URY Report Settings",
]

ury_demo_transaction_doctypes = [
    "Production Plan",
    "Material Request",
    "Purchase Order",
    "Sales Order",
    "Journal Entry",
    "Payment Entry"
]
# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "ury.utils.jinja_methods",
# 	"filters": "ury.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "ury.install.before_install"
# Required, not optional: frappe's installer marks every patch an app ships as
# already-completed at install time without running it, and URY's entire role
# permission model lives in patches -- so without this hook a freshly created
# site (every CI run) gets URY's Custom Field fixtures but none of its
# DocPerms. See ury.install.ensure_role_permissions for the full write-up.
after_install = "ury.install.after_install"
boot_session = "ury.ury.boot_insights.boot_session"

# Uninstallation
# ------------

before_uninstall = "ury.uninstall.uninstall"
# after_uninstall = "ury.uninstall.before_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "ury.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

permission_query_conditions = {
    "Quality Review": "ury.ury.hooks.checklist.permission_checklists",
}

# DocType Class
# ---------------
# Override standard doctype classes

override_doctype_class = {
	"POS Invoice Merge Log": "ury.ury.class_overrides.pos_invoice_merge_log.CustomPOSInvoiceMergeLog",
	"Network Printer Settings": "ury.ury.printing.custom_network_printer_settings.CustomNetworkPrinterSettings",
	"POS Invoice": "ury.ury.class_overrides.pos_invoice.CustomPOSInvoice",
	"Sales Invoice": "ury.ury.class_overrides.sales_invoice.CustomSalesInvoice",
	"Report": "ury.ury.class_overrides.report.CustomReport",
}

# HUF-optional: seeds/self-heals the "URY Dashboard Assistant" Agent record
# on every migrate. Safe to define even when huf is not installed — the
# function itself no-ops when "huf" isn't in the installed apps list.
after_migrate = [
    "ury.ury.ai_tools.agent_seeding.after_migrate",
    "ury.setup_customizations.hide_setup_sidebar_options",
    "ury.ury.desk_islands.after_migrate",
    "ury.ury.brief_admin.ensure_default",
    "ury.ury.approval.setup.after_migrate",
]

# The "URY Sales Plan" Workflow fixture (ury/ury/workflow/ury_sales_plan/ury_sales_plan.json)
# links to Workflow State / Workflow Action Master records that frappe core does
# not seed. `bench migrate` syncs fixtures (frappe.modules.utils.sync_fixtures)
# BEFORE running after_migrate hooks, so seeding these in after_migrate would be
# too late on a fresh site -- before_migrate runs first, ahead of fixture sync.
before_migrate = [
    "ury.ury.workflow.ury_sales_plan.install.before_migrate",
    "ury.ury.approval.setup.before_migrate",
]

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
    "WhatsApp Message": {
        "after_insert": "ury.ury.api.chairman_whatsapp.on_incoming",
    },
    "User": {
        "validate": ["ury.ury.analytics_access.on_user_validate"],
        "on_update": [
            "ury.ury.api.chairman_wa_identity.on_user_update",
            "ury.ury.analytics_access.on_user_update",
        ],
        "on_trash": "ury.ury.api.chairman_wa_identity.on_user_trash",
    },
    "Purchase Order": {
        "before_validate": "ury.ury.approval.purchases.before_validate",
        "validate": "ury.ury.approval.periods.validate",
        "before_submit": "ury.ury.approval.periods.before_submit",
        "before_cancel": "ury.ury.approval.cancellations.before_cancel",
        "on_cancel": "ury.ury.approval.periods.on_cancel",
    },
    "Purchase Receipt": {
        "before_validate": "ury.ury.approval.purchases.before_validate",
        "validate": ["ury.ury.approval.purchases.validate", "ury.ury.approval.purchase_totals.validate", "ury.ury.approval.periods.validate"],
        "before_submit": ["ury.ury.approval.purchases.before_submit", "ury.ury.approval.purchase_totals.before_submit", "ury.ury.approval.periods.before_submit"],
        "on_submit": "ury.ury.approval.notifications.send_purchase_return_alert",
        "before_cancel": "ury.ury.approval.cancellations.before_cancel",
        "on_cancel": ["ury.ury.approval.purchases.on_cancel", "ury.ury.approval.purchase_totals.on_cancel", "ury.ury.approval.periods.on_cancel"],
    },
    "Material Request": {
        "validate": "ury.ury.approval.periods.validate",
        "before_submit": "ury.ury.approval.periods.before_submit",
        "before_cancel": "ury.ury.approval.cancellations.before_cancel",
        "on_cancel": "ury.ury.approval.periods.on_cancel",
    },
    "Journal Entry": {
        "before_validate": "ury.ury.approval.payments.before_validate",
        "validate": ["ury.ury.approval.payments.validate", "ury.ury.approval.periods.validate", "ury.ury.approval.stock.validate", "ury.ury.approval.budget.validate"],
        "before_submit": ["ury.ury.approval.payments.before_submit", "ury.ury.approval.periods.before_submit", "ury.ury.approval.stock.before_submit", "ury.ury.approval.budget.before_submit"],
        "on_submit": "ury.ury.approval.budget.on_submit",
        "before_cancel": "ury.ury.approval.cancellations.before_cancel",
        "on_cancel": ["ury.ury.approval.payments.on_cancel", "ury.ury.approval.periods.on_cancel", "ury.ury.approval.budget.on_cancel"],
    },
    "POS Invoice": {
        "before_insert": "ury.ury.hooks.ury_pos_invoice.before_insert",
        "validate": ["ury.ury.hooks.ury_pos_invoice.validate", "ury.ury.approval.periods.validate"],
        "after_insert":"ury.ury.api.ury_kot_order_number.set_order_number",
        "before_submit": ["ury.ury.hooks.ury_pos_invoice.before_submit", "ury.ury.approval.periods.before_submit"],
        "on_submit": [
            "ury.ury.hooks.ury_pos_invoice.on_submit",
            "ury.ury.api.ury_feature_flags.maybe_wire_fulfilment_on_submit",
        ],
        "on_update": "ury.ury.hooks.ury_pos_invoice.on_update",
        "before_cancel": "ury.ury.approval.cancellations.before_cancel",
        "on_cancel": ["ury.ury.hooks.ury_pos_invoice.on_trash", "ury.ury.approval.periods.on_cancel"],
        "on_trash": "ury.ury.hooks.ury_pos_invoice.on_trash",
    },
    "POS Profile": {"validate": ["ury.ury.hooks.ury_pos_profile.validate", "ury.ury.approval.master_data.validate"]},
    "Supplier": {"validate": "ury.ury.approval.master_data.validate"},
    "Product Bundle": {"validate": "ury.ury.approval.master_data.validate"},
    "Item Price": {"validate": "ury.ury.approval.master_data.validate"},
    "URY Menu": {"validate": "ury.ury.approval.master_data.validate"},
    "Employee": {"validate": "ury.ury.approval.master_data.validate"},
    "Sales Invoice": {
        "validate": ["ury.ury.hooks.ury_sales_invoice.validate", "ury.ury.approval.periods.validate"],
        "before_insert": "ury.ury.hooks.ury_sales_invoice.before_insert",
        "before_submit": "ury.ury.approval.periods.before_submit",
        "on_update":"ury.ury.hooks.ury_sales_invoice.on_update",
        "on_submit": [
            "ury.ury.hooks.ury_sales_invoice.round_off_journal_entry",
            # Close out URY stock reservations at the consolidated Sales
            # Invoice submit -- the single point at which a POS session's
            # sale-side stock actually leaves Bin. Guarded internally on
            # is_consolidated; a no-op for ordinary (non-POS) Sales Invoices.
            "ury.ury.hooks.ury_sales_invoice.fulfil_reservations_on_consolidation",
        ],
        "before_cancel": "ury.ury.approval.cancellations.before_cancel",
        "on_cancel": ["ury.ury.hooks.ury_sales_invoice.journal_entry_cancel", "ury.ury.approval.periods.on_cancel"],
        },
    "Item": {
        "validate": ["ury.ury.hooks.ury_item.validate", "ury.ury.approval.purchases.validate_item", "ury.ury.approval.master_data.validate"],
        "on_update": "ury.ury.hooks.ury_item.on_update"
    },
    "Branch": {
        "validate": "ury.ury.approval.config.validate_branch",
    },
    "Purchase Invoice": {
        "before_validate": "ury.ury.approval.purchases.before_validate",
        "validate": ["ury.ury.approval.purchases.validate", "ury.ury.approval.purchase_totals.validate", "ury.ury.approval.budget.validate", "ury.ury.approval.periods.validate"],
        "before_submit": ["ury.ury.approval.purchases.before_submit", "ury.ury.approval.purchase_totals.before_submit", "ury.ury.approval.budget.before_submit", "ury.ury.approval.periods.before_submit"],
        "on_submit": ["ury.ury.approval.budget.on_submit", "ury.ury.approval.notifications.send_purchase_return_alert"],
        "before_cancel": "ury.ury.approval.cancellations.before_cancel",
        "on_cancel": ["ury.ury.approval.purchases.on_cancel", "ury.ury.approval.purchase_totals.on_cancel", "ury.ury.approval.budget.on_cancel", "ury.ury.approval.periods.on_cancel"],
    },

    "Expense Claim": {
        "validate": ["ury.ury.approval.budget.validate", "ury.ury.approval.periods.validate"],
        "before_submit": ["ury.ury.approval.budget.before_submit", "ury.ury.approval.periods.before_submit"],
        "on_submit": "ury.ury.approval.budget.on_submit",
        "before_cancel": "ury.ury.approval.cancellations.before_cancel",
        "on_cancel": ["ury.ury.approval.budget.on_cancel", "ury.ury.approval.periods.on_cancel"],
    },
    "Payment Entry": {
        "before_validate": "ury.ury.approval.payments.before_validate",
        "validate": ["ury.ury.approval.payments.validate", "ury.ury.approval.periods.validate"],
        "before_submit": ["ury.ury.approval.payments.before_submit", "ury.ury.approval.periods.before_submit"],
        "before_cancel": "ury.ury.approval.cancellations.before_cancel",
        "on_cancel": ["ury.ury.approval.payments.on_cancel", "ury.ury.approval.periods.on_cancel"],
    },
    "Employee Advance": {
        "validate": [
            "ury.ury.approval.payments.validate",
            "ury.ury.approval.payments.validate_advance_payment",
            "ury.ury.approval.budget.validate",
            "ury.ury.approval.periods.validate",
        ],
        "before_submit": [
            "ury.ury.approval.payments.before_submit",
            "ury.ury.approval.budget.before_submit",
            "ury.ury.approval.periods.before_submit",
        ],
        "on_submit": "ury.ury.approval.budget.on_submit",
        "before_cancel": "ury.ury.approval.cancellations.before_cancel",
        "on_cancel": [
            "ury.ury.approval.payments.on_cancel",
            "ury.ury.approval.budget.on_cancel",
            "ury.ury.approval.periods.on_cancel",
        ],
    },
    "POS Opening Entry": {
        "validate":[
            "ury.ury.hooks.ury_pos_opening_entry.set_cashier_room",
            "ury.ury.utils.stock_count_gate.validate_pos_opening_entry",
        ],
        "before_save": [
            "ury.ury.hooks.ury_pos_opening_entry.before_save",
            "ury.ury.hooks.pos_opening.update_daily_checklists",
        ],
        # v16 runs `before_save` hooks ONLY for the save action: the POS
        # opening screen creates the entry with .submit() (action "submit"
        # runs validate + before_submit, skipping before_save), so the
        # checklist gate must also be wired to before_submit -- otherwise
        # the cashier can open the shift before the Order Taker submitted.
        "before_submit": "ury.ury.hooks.pos_opening.update_daily_checklists",
        "before_insert":"ury.ury.api.ury_kot_order_number.set_last_invoice_in_pos_open",
        },
    "POS Closing Entry": {
        "before_save": "ury.ury.hooks.ury_pos_closing_entry.before_save",
        "validate":[
            "ury.ury.hooks.ury_pos_closing_entry.validate",
            "ury.ury.utils.stock_count_gate.validate_pos_closing_entry",
            # T5 / I-10: session-scoped closing reconciliation. Runs AFTER
            # `ury_pos_closing_entry.validate`, which is what populates
            # `pos_transactions` for the custom frontend's path -- this
            # handler reads that table, so the order matters. No-op unless
            # the branch has `closing_reconciliation_enabled` (tier gate 3).
            "ury.ury.hooks.ury_pos_closing_reconciliation.validate_closing_reconciliation",
            "ury.ury.hooks.ury_pos_closing_entry.validate_daily_checklists",
        ],
        "on_submit": [
            "ury.ury.hooks.ury_pos_closing_entry.submit_stock_correction",
            "ury.ury.hooks.ury_pos_closing_entry.update_branch_avg_times",
        ],
        "on_cancel": [
            "ury.ury.hooks.ury_pos_closing_entry.update_branch_avg_times",
        ],
        },
    "Quality Review": {
        "on_update": "ury.ury.hooks.update_accounts.checklist",
    },
    "URY Menu Course": {
		"validate": "ury.ury.api.ury_menu_course_validation.validate_priority",
	},
    "URY KOT": {
        "on_submit": "ury.ury.api.ury_kot_item_execution_service.seed_kot_item_executions_on_submit",
    },
    "AI Provider": {"on_update": "ury.ury.ai_tools.agent_seeding.on_ai_provider_update"},
    "Stock Reconciliation": {
        "validate": ["ury.ury.utils.stock_reconciliation_guards.validate", "ury.ury.approval.periods.validate", "ury.ury.approval.stock.validate"],
        "before_submit": ["ury.ury.approval.periods.before_submit", "ury.ury.approval.stock.before_submit"],
        "before_cancel": "ury.ury.approval.cancellations.before_cancel",
        "on_cancel": "ury.ury.approval.periods.on_cancel",
    },
    "Customer": {"validate": "ury.ury.hooks.ury_customer.validate"},
    "BOM": {
        "before_validate": "ury.ury.hooks.ury_bom.apply_yield_back_calculation",
        "validate": "ury.ury.approval.master_data.validate",
        "before_submit": "ury.ury.approval.master_data.before_submit",
        # Redis recipe cache (ury_recipe_cache): a submitted BOM only goes
        # stale when it is cancelled or deactivated.
        "on_cancel": "ury.ury.api.ury_recipe_cache.on_bom_cancel",
        "on_update_after_submit": "ury.ury.api.ury_recipe_cache.on_bom_update_after_submit",
    },
    # Replace BOM rewrites submitted parent BOMs without BOM doc events.
    "BOM Update Log": {"on_change": "ury.ury.api.ury_recipe_cache.on_bom_update_log_change"},
    "Product Bundle": {
        "on_update": "ury.ury.api.ury_recipe_cache.on_product_bundle_change",
        "on_trash": "ury.ury.api.ury_recipe_cache.on_product_bundle_change",
    },
    "URY Item Production Configuration": {
        "on_update": "ury.ury.api.ury_recipe_cache.on_production_config_change",
        "on_trash": "ury.ury.api.ury_recipe_cache.on_production_config_change",
    },
    "Stock Entry": {
        "validate": [
            "ury.ury.api.ury_manufacture_enforcement.validate_manufacture_requires_work_order",
            "ury.ury.approval.periods.validate",
            "ury.ury.approval.stock.validate",
        ],
        "before_submit": ["ury.ury.approval.periods.before_submit", "ury.ury.approval.stock.before_submit"],
        "before_cancel": "ury.ury.approval.cancellations.before_cancel",
        "on_cancel": "ury.ury.approval.periods.on_cancel",
    },
    "Work Order": {
        "validate": "ury.ury.api.ury_work_order_hooks.validate",
    },
    "Production Plan": {
        "before_cancel": "ury.ury.api.ury_production_plan_cancel_hooks.before_cancel",
        "on_submit": "ury.ury.api.ury_sales_plan_production_plan.on_submit_generate_material_requests",
    },
}

# Scheduled Tasks
# ---------------

scheduler_events = {
    "cron":{
		"0 9 * * *": [
			"ury.ury.approval.notifications.send_pending_digests",
		],
		"* * * * *":[
			"ury.ury.api.ury_kot_validation.kotValidationThread",
			"ury.ury.api.ury_fulfilment_posting_service.recover_pending_posting_intents",
			"ury.ury.api.reservation_scheduler.process_reservation_no_shows",
			"ury.ury.printing.print_job_poller.poll_active_print_jobs",
			"ury.ury.printing.file_store.prune_expired_jobs",
		],
		"*/5 * * * *":[
			"ury.ury.services.food_cost_alerts.notify_high_food_cost"
		],
		# Backstop only. Reservations are normally closed out at the
		# consolidated Sales Invoice submit (sale) or on cancellation; this
		# sweeps rows that reached neither, so capacity is not leaked
		# forever. Hourly is ample for a job whose TTL is measured in a day.
		"0 * * * *":[
			"ury.ury.api.ury_reservation_service.expire_stale_reservations_scheduled",
			"ury.chairman_jobs.purge_chairman_whatsapp",
		],
		"5 23 * * *": [
			"ury.ury.telegram_alerts.check_pos_openings",
			"ury.ury.telegram_alerts.check_failed_bulk_production",
			"ury.ury.telegram_alerts.check_daily_production",
			"ury.ury.telegram_alerts.check_failed_stock_correction",
			"ury.ury.telegram_alerts.check_failed_daily_p_and_l",
		],
	},
	"daily": [
		"ury.ury.services.yield_check_reminders.notify_overdue_yield_checks",
		"ury.chairman_jobs.purge_chairman_audio",
	],
# 	"all": [
# 		"ury.tasks.all"
# 	],
	"hourly": [
		"ury.ury.printing.recovery.reconcile_active_print_jobs",
		"ury.ury.approval.notifications.process_pending_escalations",
		"ury.ury.approval.notifications.retry_failed_deliveries",
	],
# 	"weekly": [
# 		"ury.tasks.weekly"
# 	],
# 	"monthly": [
# 		"ury.tasks.monthly"
# 	],
}

# Demo seeding is a deliberate, on-demand action only (bench command below) —
# it must never run automatically via the scheduler.
commands = [
	"ury.commands.seed_demo_data",
]

# Testing
# -------

before_tests = "ury.install.before_tests"

# Overriding Methods
# ------------------------------
#
override_whitelisted_methods = {
	"erpnext.setup.demo.clear_demo_data": "ury.setup.demo.clear_demo_data"
}
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "ury.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

on_session_creation = [
    "ury.ury.controllers.setup_redirect.on_session_creation"
]

# Request Events
# ----------------
# before_request cannot issue a real HTTP redirect for Desk page GETs.
# website_path_resolver runs inside PathResolver, which handles frappe.Redirect.
website_path_resolver = [
    "ury.ury.controllers.setup_redirect.website_path_resolver"
]
# Sets Service-Worker-Allowed + JS content-type for the Serve PWA worker.
before_request = [
    "ury.ury.api.wa_signature.guard_whatsapp_webhook",
    "ury.ury.api.chairman_link.guard_brief_only_session",
]
after_request = ["ury.ury.controllers.serve_pwa.after_request"]

website_redirects = [
    {
        "source": "/setup-wizard",
        "target": "/ury/setup-wizard/0",
        "redirect_http_status": 302,
    },
    # /brief is the short link to URY Brief.
    {"source": "/brief", "target": "/ury/brief/", "redirect_http_status": 302},
    {"source": "/brief/", "target": "/ury/brief/", "redirect_http_status": 302},
]

extend_bootinfo = [
    "ury.ury.controllers.setup_redirect.extend_bootinfo"
]

# Job Events
# ----------
# before_job = ["ury.utils.before_job"]
# after_job = ["ury.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"ury.auth.validate"
# ]

# HUF (AI assistant app) tool registration — read only if huf is installed
# alongside this app. HUF's own `huf.ai.tool_registry.sync_app_tools`
# (registered under HUF's `after_migrate`) reads this hook across every
# installed app on `bench migrate` and syncs the listed tools into
# `Agent Tool`/`Agent Tool Function` records. Safe to define even when huf is
# not installed — an unused hook value is simply never read.
# See tracks/sa-ai-reports-dashboard/HUF_API_NOTES.md for how this was confirmed.
huf_tools = "ury.ury.ai_tools.ury_tools_registry.ALL_URY_TOOLS"
huf_brief_data_provider = "ury.ury.api.brief_provider.get_brief_data"

fixtures = [
    {
        "doctype": "Custom Field",
        "filters": [
            [
                "name",
                "in",
                {
                    "Customer-mobile_number",
                    "POS Invoice-mobile_number",
                    "POS Invoice-order_info",
                    "POS Invoice-order_type",
                    "POS Invoice-waiter",
                    "POS Invoice-custom_waiter_employee",
                    "POS Invoice-custom_closing_employee",
                    "POS Invoice-column_break_rwbwf",
                    "POS Invoice-no_of_pax",
                    "POS Invoice-cashier",
                    "POS Invoice-invoice_printed",
                    "POS Invoice-invoice_created",
                    "POS Invoice-custom_aggregator_id",
                    "POS Invoice-restaurant_info",
                    "POS Invoice-restaurant",
                    "POS Invoice-branch",
                    "POS Invoice-print",
                    "POS Invoice-restaurant_table",
                    "POS Invoice-custom_merged_tables",
                    "Production Plan Item-custom_ury_department",
                    "Production Plan Item-custom_ury_no_work_order",
                    # Present on site and in the shipped fixture, but absent
                    # from this filter, so every `bench export-fixtures` dropped
                    # them from custom_field.json. Listed here so the export is
                    # complete rather than lossy.
                    "BOM-custom_bom_revision",
                    "Item-custom_opportunity_costs",
                    "POS Invoice-custom_split_from",
                    "POS Invoice-custom_split_group",
                    "Stock Entry-custom_ury_batch_request",
                    "URY Production Unit-company",
                    "URY Production Unit-disable",
                    "URY Restaurant-tax_id",
                    "URY Room-print_format",
                    "URY Room-room_name",
                    "URY Table-table_name",
                    "Production Plan-custom_ury_section",
                    "Production Plan-custom_ury_sales_plan",
                    "Production Plan-custom_ury_department",
                    "Production Plan-custom_ury_column_break",
                    "Production Plan-custom_ury_department_warehouse",
                    "Production Plan-custom_ury_production_state",
                    "Production Plan-custom_ury_production_started_at",
                    "Production Plan-custom_ury_tab",
                    "Production Plan-custom_ury_snapshot_section",
                    "Production Plan-custom_ury_snapshot_hash",
                    "Production Plan-custom_ury_result_section",
                    "Production Plan-custom_ury_production_result",
                    "Production Plan-custom_ury_execution_section",
                    "Production Plan-custom_ury_execution_job_id",
                    "Production Plan-custom_ury_execution_attempt",
                    "Production Plan-custom_ury_execution_column",
                    "Production Plan-custom_ury_execution_heartbeat",
                    "Production Plan-custom_ury_execution_step",
                    "URY KOT Items-custom_ury_work_order",
                    "Work Order-custom_ury_kot_item",
                    "URY Sales Plan-custom_ury_production_plan",
                    "POS Invoice-custom_restaurant_room",
                    "POS Invoice-column_break_gd1mq",
                    "POS Invoice-arrived_time",
                    "POS Invoice-total_spend_time",
                    "POS Invoice-section_break_hllcp",
                    "POS Invoice-cancel_reason",
                    "POS Invoice Item-comment",
                    "POS Invoice Item-reservation_line_key",
                    "POS Invoice Item-custom_course",
                    "POS Invoice-custom_merged_total",
                    "POS Invoice-custom_merged_pos_invoice_details",
                    "POS Invoice-custom_merged_pos_invoice",
                    "POS Invoice-custom_bill_merge_details_section",
                    "POS Invoice-staff_discount_policy",
                    "POS Invoice Item-custom_entered_by_employee",
                    "Sales Invoice-mobile_number",
                    "Sales Invoice-order_info",
                    "Sales Invoice-order_type",
                    "Sales Invoice-waiter",
                    "Sales Invoice-custom_waiter_employee",
                    "Sales Invoice-custom_closing_employee",
                    "Sales Invoice-column_break_bc56k",
                    "Sales Invoice-no_of_pax",
                    "Sales Invoice-cashier",
                    "Sales Invoice-restaurant_info",
                    "Sales Invoice-restaurant",
                    "Sales Invoice-branch",
                    "Sales Invoice-restaurant_table",
                    "Sales Invoice-custom_restaurant_room",
                    "Sales Invoice-column_break_hnrk9",
                    "Sales Invoice-arrived_time",
                    "Sales Invoice-total_spend_time",
                    "Sales Invoice-custom_aggregator_id",
                    "Sales Invoice Item-custom_course",
                    "POS Profile-restaurant_info",
                    "POS Profile-restaurant",
                    "POS Profile-column_break_c10ag",
                    "POS Profile-branch",
                    "POS Profile-printer_info",
                    "POS Profile-printer_settings",
                    "POS Profile-custom_exclude_production_units_from_kot_print",
                    "POS Profile-qz_print",
                    "POS Profile-qz_host",
                    "POS Profile-section_break_tjhrm",
                    "POS Profile-transfer_role_permissions",
                    "POS Profile-role_allowed_for_table_transfer",
                    "POS Profile-role_allowed_for_billing",
                    "POS Profile-column_break_bvzw2",
                    "POS Profile-role_restricted_for_table_order",
                    "POS Profile-role_masked_for_amounts",
                    "POS Profile-role_allowed_for_serve_takeaway",
                    "POS Profile-view_all_status",
                    "POS Profile-remove_items",
                    "POS Profile-custom_qty_reduction_allowed_order_types",
                    "POS Profile-restaurant_prefix",
                    "POS Profile-show_image",
                    "POS Profile-custom_daily_pos_close",
                    "POS Profile-validate_outdated_pos_opening",
                    "POS Profile-section_break_wp1tv",
                    "POS Profile-dependent_checklist",
                    "POS Profile-paid_limit",
                    "POS Profile-table_attention_time",
                    "POS Opening Entry-restaurant_info",
                    "POS Opening Entry-restaurant",
                    "POS Opening Entry-column_break_e3dky",
                    "POS Opening Entry-branch",
                    "POS Opening Entry-custom_room",
                    "Branch-user",
                    "Branch-company",
                    "Branch-custom_aggregator_settings",
                    "Branch-custom_aggregators",
                    "Branch-custom_make_unpaid",
                    "Branch-custom_no_taxes",
                    "Branch-custom_reservation_settings_section",
                    "Branch-custom_enable_reservation",
                    "Branch-custom_buffer_time",
                    "Branch-custom_grace_period",
                    "Branch-custom_avg_table_time_last_day",
                    "Branch-custom_avg_table_time_last_week",
                    "Branch-custom_restaurant_details_section",
                    "Branch-custom_invoice_series_prefix",
                    "Branch-custom_aggregator_series_prefix",
                    "Branch-custom_active_menu",
                    "Branch-custom_default_tax_template",
                    "Branch-custom_column_break_restaurant",
                    "Branch-custom_default_room",
                    "Branch-custom_room_wise_menu",
                    "Branch-custom_menu_for_room",
                    "Branch-custom_order_type_wise_menu",
                    "Branch-custom_order_type_menu",
                    "Price List-restaurant_menu",
                    "POS Profile-custom_enable_discount",
                    "POS Invoice-custom_comments",
                    "POS Profile-custom_multiple_cashier_configuration",
                    "POS Profile-custom_enable_multiple_cashier",
                    "POS Profile User-custom_main_cashier",
                    "POS Opening Entry-custom_rooms",
                    "POS Opening Entry-custom_sub_pos_close_entry",
                    "POS Opening Entry-quality_checklist",
                    "POS Closing Entry-quality_checklist",
                    "POS Closing Entry Detail-custom_closing_amount",
                    "POS Closing Entry-branch",
                    "POS Profile-custom_edit_order_type",
                    "POS Profile-custom_order_type_customers",
                    "Printer Settings-kot_print_format_",
                    "Printer Settings-kot",
                    "POS Profile-kot_naming_series",
                    "POS Profile-custom_kot_settings",
                    "POS Profile-submit_stock_correction",
                    "POS Closing Entry-draft_stock_correction",
                    "POS Profile-custom_sales_closing_time",
                    "POS Profile-custom_wastage_time",
                    "POS Profile-custom_kot_alert",
                    "POS Profile-custom_kot_alert_sound",
                    "POS Profile-custom_kot_warning_time",
                    "POS Profile-custom_cl",
                    "POS Profile-custom_notify_kot_delay",
                    "POS Profile-custom_recipients",
                    "URY Printer Settings-custom_block_takeaway_kot",
                    "URY Printer Settings-custom_kot_reprint",
                    "URY Printer Settings-custom_kot_reprint_format",
                    "URY Printer Settings-custom_waiter_print",
                    "URY Printer Settings-custom_waiter_print_format",
                    "POS Opening Entry-custom_ury_last_invoice",
                    "POS Opening Entry-custom_ury_last_aggregator_invoice",
                    "POS Profile-custom_reset_order_number_daily",
                    "POS Invoice-custom_ury_order_number",
                    "URY Menu Course-custom_serving_priority",
                    "URY Menu Course-custom_indicate_in_kds",
                    "POS Profile-custom_enable_kot_reprint",
                    "POS Profile-custom_parcel_order_printer",
                    "POS Profile-custom_column_break_wwq3q",
                    "POS Profile-custom_table_order_printer",
                    "POS Profile-custom_reprint_kot_format",
                    "POS Invoice-custom_printing_time",
                    "POS Profile-custom_invoice_warning_time",
                    "POS Profile-buying_price_list",
                    "POS Profile-high_margin",
                    "POS Profile-low_margin",
                    "POS Profile-high_volume",
                    "POS Profile-low_volume",
                    "POS Profile-high_food_cost",
                    "POS Profile-custom_wastage_real_time_stock",
                    "POS Profile-custom_enable_opening_date",
                    "POS Profile-custom_wastage_time",
                    "Cost Center-branch",
                    "Journal Entry-branch",
                    "Employee-payment_amount",
                    "Employee-payment_type",
                    "Employee-permit_to_view",
                    "Quality Goal-custom_role",
                    "Quality Review-branch",
                    "Quality Review-employee",
                    "Item-custom_yield_check_cadence",
                    "Item-custom_yield_check_interval_days",
                    "Item-custom_yield_percent",
                    "Item-custom_yield_tracked",
                    "BOM Item-custom_yield_qty",
                    "BOM Item-custom_yield_percent",
                    "Item-disposable_items",
                    "Item-is_disposable",
                    "POS Invoice Item-is_disposable",
                    "POS Invoice Item-disposable_items",
                    "POS Profile-parcel_disposables",
                    "POS Profile-table_disposables",
                    "Stock Reconciliation-branch",
                    "Stock Entry-branch",
                    "Stock Entry-custom_ury_posting_intent",
                    "POS Profile-cash_discount_account",
                    "Sales Invoice-ury_pos_discount_account",
                    "Sales Invoice-cash_discount_journal_entry",
                    "POS Profile-validate_stock_correction",
                    "POS Profile-validate_daily_p_and_l",
                    "POS Profile-validate_attendance",
                    "POS Profile-validate_wastage",
                    "POS Profile-custom_column_break_ydn1v",
                    "POS Profile-custom_disposables",
                    "POS Profile-custom_column_break_bgzjv",
                    "POS Profile-custom_section_break_bmczy",
                    "POS Profile-custom_ury_pos_configurations",
                    "POS Profile-custom_disable_print_status_tracking",
                    "POS Profile-custom_disable_cart_kot_status",
                    "POS Profile-custom_enable_multiple_prints",
                    "POS Profile-custom_print_count",
                    "Network Printer Settings-custom_printer_queue_name"
                },
            ]
        ],
    },
    {
        "dt": "Property Setter",
        "filters": [
            [
                "name",
                "in",
                {
                    "POS Closing Entry Detail-closing_amount-label",
                    "POS Invoice Item-qty-allow_on_submit",
                    "POS Invoice-items-allow_on_submit",
                    "Stock Entry-main-field_order",
                }
            ]
        ],
    },
    {
        "dt": "Quality Goal",
    },
    # A single merged entry, not two separate ones: frappe.utils.fixtures.
    # export_fixtures() runs every hooks.fixtures entry independently and
    # writes each straight to app_path/fixtures/<scrub(doctype)>.json --
    # so two "Role" entries don't merge, the second silently OVERWRITES
    # whatever the first wrote. Two separate "Role" dicts here (one
    # "like URY %", one "in [Self Ordering Manager]") would mean any future
    # `bench export-fixtures` run drops every "URY *" role -- including
    # this file's own "URY Sales Plan Controller" -- keeping only
    # "Self Ordering Manager". or_filters is the correct way to combine
    # both conditions into the one export this doctype actually gets.
    {
        "doctype": "Role",
        "or_filters": [["role_name", "like", "URY %"], ["role_name", "in", ["Self Ordering Manager"]]],
    },
    "Client Script",
    {"doctype": "Workflow", "filters": [["name", "in", ["URY Sales Plan"]]]},
    # "Return to Draft" is a new Workflow Action introduced for "URY Sales
    # Plan" alongside its wider Supersede/Cancel reach -- unlike Desk's own
    # Workflow-editor UI (whose client JS auto-creates a matching
    # "Workflow Action Master" row the moment a new action name is typed
    # into the Transitions grid), fixture-importing the Workflow doctype
    # directly does NOT auto-create it, so the Workflow Transition child
    # row's `action` Link field fails validation with a LinkValidationError
    # on any later re-save/re-validate unless this row already exists.
    {"doctype": "Workflow Action Master", "filters": [["name", "in", ["Return to Draft"]]]},
    # POS Operations: its own module (so the cashier Module Profile can block "URY"
    # without hiding it) plus the Module Profile / Role Profile assigned to cashiers.
    {"doctype": "Module Def", "filters": [["name", "in", ["URY POS"]]]},
    {"doctype": "Role Profile", "filters": [["name", "in", ["URY Cashier"]]]},
    {"doctype": "Module Profile", "filters": [["name", "in", ["URY Cashier"]]]},
]
