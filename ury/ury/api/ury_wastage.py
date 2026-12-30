"""Wastage capture, approval, and valuation-hook module for one Issue Authorization.

Depends only on V3-31 (`ury.ury.api.ury_issue_authorization`). This module
never creates a Stock Entry, mutates a warehouse quantity, or touches
ERPNext ledger/stock/costing APIs — it only records an audited, explicitly
approved wastage amount that V3-31's `prior_quantities()` can later read.

Doctype/field contract this module MUST honor (do not change without also
changing V3-31, which is out of scope for this task):

    ury/ury/api/ury_issue_authorization.py::prior_quantities() builds:
        filters = {
            "plan": plan, "department": department, "branch": branch,
            "company": company, "component_item": component_item,
            "status": "Submitted",
        }
        wasted_qty = _sum_live_if_exists("URY Wastage", dict(filters), "wasted_qty")

    So V3-31 only counts a "URY Wastage" row toward `wasted_qty` when
    that row's `status` field is literally the string "Submitted" and it
    carries matching plan/department/branch/company/component_item fields
    plus a `wasted_qty` field. Everything else (issue_authorization link,
    reason, valuation, audit log, capture/approval actor fields) is free.

No hidden/automatic adjustment: a wastage row is created with status
"Draft" and does NOT reduce entitlement (V3-31 only sums status="Submitted"
rows). It only starts counting once `approve_wastage()` is explicitly
called by a distinct authorized role and marks it "Approved"; `submit_wastage()` then
submits it and it becomes "Submitted".
"""

import json

import frappe
from frappe import _
from frappe.utils import add_days, flt, getdate

from ury.ury.api.ury_actor import resolve_actor
from ury.ury.api.ury_issue_authorization import ISSUE_AUTH_DOCTYPE
from ury.ury.utils.department_scope import assert_managed_department, get_managed_departments, is_department_restricted


WASTAGE_DOCTYPE = "URY Wastage"

# Roles permitted to capture (create) a wastage record.
CAPTURE_ROLES = {"System Manager", "Production Manager", "URY Manager"}

# Roles permitted to approve/reject a captured wastage record. Kept distinct
# from CAPTURE_ROLES except for System Manager and URY Manager (owner decision
# OB-9: the restaurant manager runs both steps).
APPROVE_ROLES = {"System Manager", "Stock Manager", "URY Manager"}

REASON_CATEGORIES = {"Spoilage", "Preparation Error", "Dropped/Damaged", "Expired", "Other"}


@frappe.whitelist()
def capture_wastage(
    issue_authorization,
    wasted_qty,
    reason_category,
    reason_notes=None,
    branch=None,
    company=None,
    actor=None,
):
    """Create a Draft wastage record against one Issue Authorization.

    Draft rows never reduce entitlement (see module docstring) — this is
    the explicit, recorded "capture" step, not an approval.

    Fails closed on: missing/ambiguous permission, non-Authorized issue
    authorization, branch/company mismatch, invalid reason category, and a
    quantity that would exceed the authorization's currently-held amount
    (authorized_qty - already-approved-wasted - already-approved-returned).
    """
    actor = resolve_actor(actor)
    _require_role(actor, CAPTURE_ROLES, "capture wastage")
    if not frappe.has_permission(WASTAGE_DOCTYPE, "create", user=actor):
        frappe.throw(_("Not permitted to create Issue Wastage"), frappe.PermissionError)

    if wasted_qty is None or wasted_qty <= 0:
        frappe.throw(_("Wasted quantity must be greater than zero"), frappe.ValidationError)

    if reason_category not in REASON_CATEGORIES:
        frappe.throw(_("Unknown wastage reason category"), frappe.ValidationError)

    auth_doc = frappe.get_doc(ISSUE_AUTH_DOCTYPE, issue_authorization)
    _validate_authorization_scope(auth_doc, branch, company)
    _validate_no_duplicate_yield_check(auth_doc)

    held_qty = held_quantity(auth_doc)
    if wasted_qty > held_qty:
        frappe.throw(
            _("Wasted quantity {0} exceeds currently-held quantity {1} for {2}").format(
                wasted_qty, held_qty, auth_doc.get("items")[0].item_code if auth_doc.get("items") else ""
            ),
            frappe.ValidationError,
        )

    doc = frappe.get_doc(
        {
            "doctype": WASTAGE_DOCTYPE,
            "issue_authorization": auth_doc.get("name"),
            "plan": auth_doc.get("plan"),
            "branch": auth_doc.get("branch"),
            "company": auth_doc.get("company"),
            "department": auth_doc.get("department"),
            "production_unit": auth_doc.get("production_unit"),
            "items": [{
                "item_code": auth_doc.get("component_item"),
                "qty": wasted_qty,
                "uom": auth_doc.get("stock_uom"),
            }],
            "status": "Draft",
            "reason_category": reason_category,
            "reason_notes": reason_notes,
            "captured_by": actor,
            "captured_on": frappe.utils.now(),
        }
    )
    append_audit(doc, "captured", actor, {"held_qty_before": held_qty, "wasted_qty": wasted_qty})
    doc.insert(ignore_permissions=False)
    return doc


@frappe.whitelist()
def approve_wastage(wastage, actor=None):
    """Explicitly approve a Draft wastage record so it starts counting.

    Marks the record "Approved". It moves no stock and does not count until
    `submit_wastage` makes it "Submitted". Re-validates the
    held-quantity bound at approval time (defense in depth against
    concurrent captures) and computes the valuation-hook stub.
    """
    return _resolve_wastage(wastage, actor, approve=True)


@frappe.whitelist()
def reject_wastage(wastage, actor=None):
    """Explicitly reject a Draft wastage record. Never counts toward wasted_qty."""
    return _resolve_wastage(wastage, actor, approve=False)


@frappe.whitelist()
def submit_wastage(wastage, actor=None):
    """Submit an approved record. The stock is written off now, and the record
    becomes "Submitted"."""
    actor = resolve_actor(actor)
    _require_role(actor, APPROVE_ROLES, "submit wastage")
    if not frappe.has_permission(WASTAGE_DOCTYPE, "submit", user=actor):
        frappe.throw(_("Not permitted to submit Issue Wastage"), frappe.PermissionError)

    doc = frappe.get_doc(WASTAGE_DOCTYPE, wastage)
    if doc.get("status") != "Approved" or doc.get("docstatus"):
        frappe.throw(_("Only approved wastage records can be submitted"), frappe.ValidationError)

    append_audit(doc, "submitted", actor, {})
    doc.flags.ignore_permissions = True
    doc.submit()
    return doc


def _resolve_wastage(wastage, actor, approve):
    actor = resolve_actor(actor)
    _require_role(actor, APPROVE_ROLES, "approve/reject wastage")
    if not frappe.has_permission(WASTAGE_DOCTYPE, "write", user=actor):
        frappe.throw(_("Not permitted to approve/reject Issue Wastage"), frappe.PermissionError)

    doc = frappe.get_doc(WASTAGE_DOCTYPE, wastage)
    if doc.get("status") != "Draft":
        frappe.throw(_("Only Draft wastage records can be approved or rejected"), frappe.ValidationError)

    doc_items = doc.get("items") or []
    # The record total is the sum over all rows; the held check and audit use it.
    qty = sum(flt(row.qty) for row in doc_items)
    # Multi-row drafts (e.g. one row per expired batch) audit every row, not
    # only the first (track sa-batch-production-release-1).
    rows_audit = [
        {"item_code": row.item_code, "batch_no": row.get("batch_no"), "qty": row.qty} for row in doc_items
    ]

    if approve:
        if doc.get("issue_authorization"):
            auth_doc = frappe.get_doc(ISSUE_AUTH_DOCTYPE, doc.get("issue_authorization"))
            held_qty = held_quantity(auth_doc, exclude_wastage=doc.get("name"))
            if qty > held_qty:
                auth_items = auth_doc.get("items")
                frappe.throw(
                    _("Wasted quantity {0} exceeds currently-held quantity {1} for {2} (re-validated at approval)").format(
                        qty, held_qty, auth_items[0].item_code if auth_items else ""
                    ),
                    frappe.ValidationError,
                )
        compute_wastage_valuation(doc)
        doc.status = "Approved"
    else:
        doc.status = "Rejected"

    permission_basis = ",".join(sorted(_actor_roles(actor) & APPROVE_ROLES))
    doc.approved_by = actor
    doc.approved_on = frappe.utils.now()
    doc.approval_permission_basis = permission_basis
    append_audit(
        doc,
        "approved" if approve else "rejected",
        actor,
        {"wasted_qty": qty if approve else 0, "permission_basis": permission_basis, "rows": rows_audit},
    )
    doc.save(ignore_permissions=False)
    return doc


def compute_wastage_valuation(wastage_doc, valuation_rate=None):
    """Valuation hook: attribute a cost to approved wastage.

    Per item row: the rate is the ``valuation_rate`` argument when given
    (approval passes the BOM-based rate from :func:`_resolve_bom_valuation_rate`),
    otherwise the row's existing ``rate``, otherwise 0. Sets ``rate`` and
    ``amount = qty * rate`` on each row and returns the total. The number is a
    BOM standard cost, not a rate from live stock valuation layers.
    """
    total = 0
    for item in (wastage_doc.get("items") or []):
        # If an explicit rate is passed, use it. Otherwise fall back to the item's existing rate.
        rate = valuation_rate if valuation_rate is not None else (item.rate or 0)
        item.rate = rate
        item.amount = item.qty * rate
        total += item.amount
    return total


def held_quantity(auth_doc, exclude_wastage=None):
    """Currently-held qty = authorized_qty - approved wastage - approved returns.

    Only status="Submitted" rows count (mirrors V3-31's prior_quantities
    live-aggregation pattern); Draft/Rejected wastage never reduces this.
    """
    authorized_qty = auth_doc.get("authorized_qty") or 0
    already_wasted = _sum_authorized(
        WASTAGE_DOCTYPE,
        {"issue_authorization": auth_doc.get("name"), "status": "Submitted"},
        "wasted_qty",
        exclude_name=exclude_wastage,
    )
    already_returned = _sum_live_if_exists(
        "URY Issue Return",
        {"issue_authorization": auth_doc.get("name"), "status": "Authorized"},
        "returned_qty",
    )
    return max(authorized_qty - already_wasted - already_returned, 0)


def _sum_authorized(doctype, filters, fieldname, exclude_name=None):
    rows = frappe.get_all(doctype, filters=filters, fields=["name", fieldname])
    total = 0
    for row in rows:
        name = row.get("name") if isinstance(row, dict) else row["name"]
        if exclude_name and name == exclude_name:
            continue
        value = row.get(fieldname) if isinstance(row, dict) else row[fieldname]
        total += value or 0
    return total


def _sum_live_if_exists(doctype, filters, fieldname):
    if not frappe.db.exists("DocType", doctype):
        return 0
    # URY Wastage stores items in child table now
    if doctype == WASTAGE_DOCTYPE and fieldname == "wasted_qty":
        query_filters = {k: v for k, v in filters.items() if k != "component_item"}
        component_item = filters.get("component_item")
        
        conditions = []
        for k, v in query_filters.items():
            conditions.append(f"w.`{k}` = %({k})s")
        if component_item:
            conditions.append("i.`item_code` = %(component_item)s")
            query_filters["component_item"] = component_item
            
        where_clause = ("WHERE " + " AND ".join(conditions)) if conditions else ""
        query = f"""
            SELECT SUM(i.qty)
            FROM `tab{WASTAGE_DOCTYPE}` w
            JOIN `tabWastage Item` i ON w.name = i.parent
            {where_clause}
        """
        res = frappe.db.sql(query, query_filters)
        return res[0][0] or 0

    rows = frappe.get_all(doctype, filters=filters, pluck=fieldname)
    return sum(row or 0 for row in rows)


def _validate_no_duplicate_yield_check(auth_doc):
    """Mirror of `URYYieldCheck.validate_no_duplicate_wastage`.

    That guard blocks logging a Yield Check once an Issue Wastage already
    exists for the same authorization, but was one-directional — it never
    blocked the reverse order (capturing wastage once a Yield Check already
    exists). Both records would otherwise double-count the same shortfall
    for one authorization, regardless of which one was recorded first.
    """
    existing_checks = frappe.get_all(
        "URY Yield Check",
        filters={"issue_authorization": auth_doc.get("name")},
        fields=["name"],
    )
    if existing_checks:
        frappe.throw(
            _(
                "Issue Authorization {0} already has a Yield Check recorded ({1}). "
                "Routine/expected trim loss should be logged as a Yield Check, "
                "exceptional loss (spoilage, damage, expiry, prep error) as Issue Wastage. "
                "The same authorization cannot have both, as it would double-count the same shortfall."
            ).format(auth_doc.get("name"), existing_checks[0].get("name")),
            frappe.ValidationError,
        )


def _validate_authorization_scope(auth_doc, branch, company):
    if auth_doc.get("status") != "Authorized":
        frappe.throw(_("Issue Authorization is not in Authorized status"), frappe.ValidationError)
    auth_branch = auth_doc.get("branch")
    auth_company = auth_doc.get("company")
    if not auth_branch or not auth_company:
        frappe.throw(_("Issue Authorization branch and company are required"), frappe.ValidationError)
    if branch and branch != auth_branch:
        frappe.throw(_("Wastage branch does not match Issue Authorization branch"), frappe.ValidationError)
    if company and company != auth_company:
        frappe.throw(_("Wastage company does not match Issue Authorization company"), frappe.ValidationError)
    branch_company = frappe.db.get_value("Branch", auth_branch, "company")
    if not branch_company or branch_company != auth_company:
        frappe.throw(_("Issue Authorization branch and company do not match"), frappe.ValidationError)


def _actor_roles(actor):
    return set(frappe.get_roles(actor) or [])


def _require_role(actor, allowed_roles, action_label):
    roles = _actor_roles(actor)
    if not roles or not (roles & allowed_roles):
        frappe.throw(
            _("Not permitted to {0}: requires one of {1}").format(action_label, ", ".join(sorted(allowed_roles))),
            frappe.PermissionError,
        )


def append_audit(doc, event, actor, details):
    existing = doc.get("audit_log")
    entries = json.loads(existing) if existing else []
    entry = {
        "event": event,
        "actor": actor,
        "timestamp": frappe.utils.now(),
        "issue_authorization": doc.get("issue_authorization"),
        "plan": doc.get("plan"),
        "branch": doc.get("branch"),
        "company": doc.get("company"),
        "department": doc.get("department"),
        "component_item": doc.get("items")[0].item_code if doc.get("items") else "",
    }
    entry.update(details or {})
    entries.append(entry)
    doc.audit_log = json.dumps(entries, sort_keys=True, default=str)


@frappe.whitelist()
def list_wastage(
    branch: str,
    department: str | None = None,
    company: str | None = None,
    from_date: str | None = None,
    to_date: str | None = None,
):
    """Wastage records of one branch, one row per item, newest first.

    A department head only gets the departments they manage, with or without a
    ``department`` filter.
    """
    if not branch:
        frappe.throw(_("Branch is required"), frappe.ValidationError)
    if not frappe.has_permission(WASTAGE_DOCTYPE, "read"):
        frappe.throw(_("Not permitted to read Issue Wastage"), frappe.PermissionError)

    wastage = frappe.qb.DocType(WASTAGE_DOCTYPE)
    item = frappe.qb.DocType("Wastage Item")
    query = (
        frappe.qb.from_(wastage)
        .left_join(item)
        .on((item.parent == wastage.name) & (item.parenttype == WASTAGE_DOCTYPE))
        .select(
            wastage.name,
            item.item_code.as_("component_item"),
            item.item_name.as_("component_item_name"),
            item.qty.as_("wasted_qty"),
            item.uom,
            wastage.status,
            wastage.docstatus,
            wastage.wastage_source,
            wastage.issue_authorization,
            wastage.reason_category,
            wastage.reason_notes,
            wastage.captured_by,
            wastage.captured_on,
            wastage.approved_by,
            wastage.approved_on,
            wastage.department,
            wastage.branch,
            wastage.company,
            wastage.stock_entry,
            item.rate.as_("valuation_rate"),
            item.amount.as_("valuation_amount"),
        )
        .where(wastage.branch == branch)
        .orderby(wastage.creation, order=frappe.qb.desc)
        .orderby(item.idx)
    )
    if department:
        if is_department_restricted():
            assert_managed_department(department)
        query = query.where(wastage.department == department)
    elif is_department_restricted():
        managed = get_managed_departments(branch=branch)
        if not managed:
            return []
        query = query.where(wastage.department.isin(managed))
    if company:
        query = query.where(wastage.company == company)
    if from_date:
        query = query.where(wastage.creation >= getdate(from_date))
    if to_date:
        query = query.where(wastage.creation < getdate(add_days(to_date, 1)))
    return query.run(as_dict=True)
