# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
from frappe import _


CONFIG_DOCTYPE = "URY Item Production Configuration"

PRE_PRODUCED = "PRE_PRODUCED"
MADE_TO_ORDER = "MADE_TO_ORDER"
DIRECT_RETAIL = "DIRECT_RETAIL"
BUNDLE = "BUNDLE"

POLICY_ALIASES = {
    "PRE_PRODUCED": PRE_PRODUCED,
    "MAKE_TO_STOCK": PRE_PRODUCED,
    "MAKE TO STOCK": PRE_PRODUCED,
    "MADE_TO_ORDER": MADE_TO_ORDER,
    "MAKE_TO_ORDER": MADE_TO_ORDER,
    "MAKE TO ORDER": MADE_TO_ORDER,
    "DIRECT_RETAIL": DIRECT_RETAIL,
    "DIRECT RETAIL": DIRECT_RETAIL,
    "BUNDLE": BUNDLE,
}


def validate_item_production_configuration(item, branch, _bundle_path=()):
    """Validate one item's active production configuration for ``branch``.

    ``_bundle_path`` is internal: the chain of BUNDLE items being validated
    above this one, used to detect a bundle that contains itself.
    """
    _validate_read_permission()
    config = get_active_item_production_configuration(item, branch)
    policy = normalize_production_policy(config.get("production_policy"))

    _validate_required_scope(config, item, branch)
    branch_company = _get_branch_company(branch)

    if not policy:
        _fail(
            _("Production policy is not set for Item {0} in Branch {1}").format(item, branch)
        )

    if policy == DIRECT_RETAIL:
        _validate_direct_retail(config, branch_company)
    elif policy in (PRE_PRODUCED, MADE_TO_ORDER):
        _validate_manufactured_item(config, branch_company)
    elif policy == BUNDLE:
        _validate_bundle(config)
        _validate_bundle_children(config, branch, _bundle_path)
    else:
        _fail(
            _("Unrecognised production policy '{0}' for Item {1} in Branch {2}").format(
                policy, item, branch
            )
        )

    return {
        "item": item,
        "branch": branch,
        "production_policy": policy,
        "department": config.get("department"),
        "production_unit": config.get("production_unit"),
        "bom": config.get("bom"),
        "warehouse": _resolve_warehouse_for_policy(config, policy),
        "configuration": config.get("name"),
        "product_bundle": config.get("product_bundle"),
    }


def collect_item_production_issue(item, branch):
    """Run validate_item_production_configuration without raising.

    Returns None when the item passes, else the validation message. Used for
    draft-time reporting of items that would fail approval, so the rules stay
    in one place. Messages are muted so a caught failure does not leak into
    the response's _server_messages. PermissionError is not swallowed.
    """
    previous = frappe.flags.mute_messages
    frappe.flags.mute_messages = True
    try:
        validate_item_production_configuration(item, branch)
    except frappe.PermissionError:
        raise
    except frappe.ValidationError as exc:
        return str(exc)
    finally:
        frappe.flags.mute_messages = previous
    return None


def _resolve_warehouse_for_policy(config, policy):
    """D13: the Department Warehouse is the PRE_PRODUCED stock authority.

    `direct_retail_warehouse` is for DIRECT_RETAIL goods only (bought in,
    not prepared). A PRE_PRODUCED configuration's finished-goods warehouse
    is its department's `department_warehouse`, matching
    `ury_production_context.resolve_production_context`.

    MADE_TO_ORDER's warehouse here is left exactly as before (always
    `direct_retail_warehouse`, which is not populated for MTO rows in
    practice) -- this function's contract, unlike the production-context
    resolver's, was never MTO-aware, and D13 only requires PRE_PRODUCED to
    stop resolving against `direct_retail_warehouse`.
    """
    if policy == PRE_PRODUCED:
        return frappe.db.get_value(
            "URY Production Department", config.get("department"), "department_warehouse"
        )
    return config.get("direct_retail_warehouse")


def get_active_item_production_configuration(item, branch):
    if not item:
        _fail(_("Item is required for production validation"))
    if not branch:
        _fail(_("Branch is required for production validation"))

    configs = frappe.get_all(
        CONFIG_DOCTYPE,
        fields=[
            "name",
            "item",
            "branch",
            "department",
            "production_unit",
            "production_policy",
            "bom",
            "direct_retail_warehouse",
            "product_bundle",
        ],
        filters={
            "item": item,
            "branch": branch,
            "active": 1,
        },
        limit=2,
    )

    if not configs:
        _fail(_("Active production configuration is required for Item {0} in Branch {1}").format(item, branch))

    if len(configs) > 1:
        _fail(_("Multiple active production configurations found for Item {0} in Branch {1}").format(item, branch))

    return configs[0]


def normalize_production_policy(policy):
    if not policy:
        return None

    normalized = str(policy).strip().upper().replace("-", "_")
    normalized = " ".join(normalized.split())
    normalized = normalized.replace("_", " ")
    return POLICY_ALIASES.get(normalized) or POLICY_ALIASES.get(normalized.replace(" ", "_"))


def _validate_required_scope(config, item, branch):
    if config.get("item") != item:
        _fail(_("Production configuration {0} does not belong to Item {1}").format(config.get("name"), item))

    if config.get("branch") != branch:
        _fail(_("Production configuration {0} does not belong to Branch {1}").format(config.get("name"), branch))


def _validate_manufactured_item(config, branch_company):
    _require_field(config, "department", _("Department is required for manufactured Item {0}").format(config.get("item")))
    _require_field(
        config,
        "production_unit",
        _("Production Unit is required for manufactured Item {0}").format(config.get("item")),
    )
    _require_field(config, "bom", _("BOM is required for manufactured Item {0}").format(config.get("item")))
    _validate_department(config, branch_company)
    _validate_production_unit(config, branch_company)
    _validate_bom(config, branch_company)


def _validate_direct_retail(config, branch_company):
    _require_field(
        config,
        "direct_retail_warehouse",
        _("Direct Retail Warehouse is required for direct-retail Item {0}").format(config.get("item")),
    )

    if config.get("bom"):
        _fail(_("Direct-retail Item {0} must not use a BOM").format(config.get("item")))

    _validate_direct_retail_warehouse(config, branch_company)

    if config.get("department"):
        _validate_department(config, branch_company)

    if config.get("production_unit"):
        _validate_production_unit(config, branch_company)


def _validate_bundle(config):
    """A BUNDLE item must have a Product Bundle link and must not carry its own BOM."""
    _require_field(
        config,
        "product_bundle",
        _("Product Bundle is required for bundle Item {0}").format(config.get("item")),
    )

    if config.get("bom"):
        _fail(_("Bundle Item {0} must not use a BOM — define components on the Product Bundle instead").format(config.get("item")))

    product_bundle_exists = frappe.db.exists("Product Bundle", config.get("product_bundle"))
    if not product_bundle_exists:
        _fail(
            _("Product Bundle {0} linked to Item {1} does not exist").format(
                config.get("product_bundle"), config.get("item")
            )
        )


def _validate_bundle_children(config, branch, bundle_path):
    """Each Product Bundle child must itself pass production validation.

    The target compiler re-seeds every child as a direct Sales Plan row
    using the child's own configuration (``_seed_bundle_row``), so a child
    with no configuration, or a manufactured child with no department or
    BOM, would otherwise pass approval and only fail when Production Plans
    are created.
    """
    item = config.get("item")
    product_bundle = config.get("product_bundle")
    path = tuple(bundle_path) + (item,)

    children = frappe.get_all(
        "Product Bundle Item",
        filters={"parent": product_bundle, "parenttype": "Product Bundle"},
        pluck="item_code",
        order_by="idx asc",
    )
    if not children:
        _fail(_("Product Bundle {0} for Item {1} has no child items").format(product_bundle, item))

    for child in dict.fromkeys(children):
        if child in path:
            _fail(_("Bundle Item {0} contains itself through component {1}").format(path[0], child))
        reason = _bundle_child_issue(child, branch, path)
        if reason:
            _fail(_("Bundle Item {0} component {1}: {2}").format(item, child, reason))


def _bundle_child_issue(child, branch, path):
    """Validate one bundle child with messages muted; return the failure
    message, or None. PermissionError is not swallowed."""
    previous = frappe.flags.mute_messages
    frappe.flags.mute_messages = True
    try:
        validate_item_production_configuration(child, branch, _bundle_path=path)
    except frappe.PermissionError:
        raise
    except frappe.ValidationError as exc:
        return str(exc)
    finally:
        frappe.flags.mute_messages = previous
    return None


def _require_field(config, fieldname, message):
    if not config.get(fieldname):
        _fail(message)


def _validate_read_permission():
    if not frappe.has_permission(CONFIG_DOCTYPE, "read"):
        frappe.throw(_("Not permitted to validate production configuration"), frappe.PermissionError)


def _get_branch_company(branch):
    branch_company = frappe.db.get_value("Branch", branch, "company")

    if not branch_company:
        _fail(_("Branch {0} cannot be used for production validation until it has a Company").format(branch))

    return branch_company


def _validate_department(config, branch_company):
    department = frappe.db.get_value(
        "URY Production Department",
        config.get("department"),
        ["branch", "company", "enabled"],
        as_dict=True,
    )

    if not department:
        _fail(_("Department {0} is required").format(config.get("department")))

    if department.get("branch") != config.get("branch"):
        _fail(
            _("Department {0} does not belong to Branch {1}").format(
                config.get("department"), config.get("branch")
            )
        )

    _validate_company_scope("Department", config.get("department"), department.get("company"), branch_company)

    if not department.get("enabled"):
        _fail(_("Department {0} is disabled").format(config.get("department")))


def _validate_production_unit(config, branch_company):
    production_unit = frappe.db.get_value(
        "URY Production Unit",
        config.get("production_unit"),
        ["branch", "company"],
        as_dict=True,
    )

    if not production_unit:
        _fail(_("Production Unit {0} is required").format(config.get("production_unit")))

    if production_unit.get("branch") != config.get("branch"):
        _fail(
            _("Production Unit {0} does not belong to Branch {1}").format(
                config.get("production_unit"), config.get("branch")
            )
        )

    _validate_company_scope(
        "Production Unit",
        config.get("production_unit"),
        production_unit.get("company"),
        branch_company,
    )


def _validate_bom(config, branch_company):
    bom = frappe.db.get_value(
        "BOM",
        config.get("bom"),
        ["item", "company", "is_active", "docstatus"],
        as_dict=True,
    )

    if not bom:
        _fail(_("BOM {0} is required").format(config.get("bom")))

    if bom.get("item") != config.get("item"):
        _fail(_("BOM {0} does not belong to Item {1}").format(config.get("bom"), config.get("item")))

    _validate_company_scope("BOM", config.get("bom"), bom.get("company"), branch_company)

    if not bom.get("is_active") or bom.get("docstatus") != 1:
        _fail(_("BOM {0} must be active and submitted").format(config.get("bom")))


def _validate_direct_retail_warehouse(config, branch_company):
    warehouse_company = frappe.db.get_value("Warehouse", config.get("direct_retail_warehouse"), "company")

    if not warehouse_company:
        _fail(_("Direct Retail Warehouse {0} is required").format(config.get("direct_retail_warehouse")))

    _validate_company_scope(
        "Direct Retail Warehouse",
        config.get("direct_retail_warehouse"),
        warehouse_company,
        branch_company,
    )


def _validate_company_scope(label, link_name, linked_company, branch_company):
    if not linked_company:
        _fail(_("{0} {1} must belong to Company {2}").format(label, link_name, branch_company))

    if linked_company != branch_company:
        _fail(_("{0} {1} does not belong to Company {2}").format(label, link_name, branch_company))


def _fail(message):
    frappe.throw(message, frappe.ValidationError)
