import json

import frappe
from frappe import _
from frappe.utils import flt

from ury.ury.approval.config import control_enabled, get_approval_levels, select_threshold_level
from ury.ury.approval.documents import approval_branch, validate_mixed_branch
from ury.ury.approval.service import assert_approved, invalidate_requests, request_approval


def validate(doc, method=None):
	doc.flags.ury_purchase_total_approval_required = False
	branch = approval_branch(doc)
	if not branch or doc.flags.ury_mixed_branches or not control_enabled(branch, "purchase_total"):
		return

	levels = get_approval_levels(branch, "purchase_total", doc)
	if not levels:
		return

	amount = flt(doc.get("base_grand_total"))
	covered = _covered_by_approved_purchase_receipts(doc)
	net_amount = max(amount - covered, 0)

	config = frappe.get_doc("Branch", branch)
	limits = {
		row.level: flt(row.get("payment_limit"))
		for row in config.get("custom_ury_purchase_approval_levels") or []
	}
	target_level = select_threshold_level(net_amount, levels, limits)
	if target_level is None:
		invalidate_requests(
			doc, "purchase_total", remarks="Purchase total no longer requires approval", force=True
		)
		return

	selected_level = next(level for level in levels if level["level"] == target_level)
	details = {
		"amount_field": "base_grand_total",
		"amount": amount,
		"covered_by_purchase_receipts": covered,
		"amount_requiring_approval": net_amount,
		"company_currency": frappe.get_cached_value("Company", doc.company, "default_currency"),
		"transaction_currency": doc.get("currency"),
		"transaction_grand_total": flt(doc.get("grand_total")),
		"conversion_rate": flt(doc.get("conversion_rate")) or 1,
		"selected_level": target_level,
		"selected_payment_limit": limits[target_level],
	}
	request_approval(
		doc,
		"purchase_total",
		branch,
		levels=[selected_level],
		amount=net_amount,
		details=json.dumps(details, sort_keys=True),
	)
	doc.flags.ury_purchase_total_approval_required = True


def _covered_by_approved_purchase_receipts(doc):
	if doc.doctype != "Purchase Invoice":
		return 0

	receipt_items = {}
	for row in doc.get("items") or []:
		pr = row.get("purchase_receipt")
		if not pr:
			continue
		receipt_items.setdefault(pr, []).append(row)

	covered = 0
	for pr_name, rows in receipt_items.items():
		pr = frappe.db.get_value(
			"Purchase Receipt",
			pr_name,
			["docstatus", "base_grand_total"],
			as_dict=True,
		)
		if not pr or pr.docstatus != 1:
			continue
		if not frappe.db.exists(
			"URY Approval Request",
			{
				"reference_doctype": "Purchase Receipt",
				"reference_name": pr_name,
				"control_type": "purchase_total",
				"status": "Approved",
			},
		):
			continue
		covered += min(
			sum(flt(r.get("base_amount") or r.get("amount")) for r in rows),
			flt(pr.base_grand_total),
		)
	return covered


def before_submit(doc, method=None):
	validate_mixed_branch(doc)
	branch = approval_branch(doc)
	if (
		branch
		and control_enabled(branch, "purchase_total")
		and doc.flags.ury_purchase_total_approval_required
	):
		assert_approved(doc, "purchase_total")


def on_cancel(doc, method=None):
	branch = approval_branch(doc)
	if branch and control_enabled(branch, "purchase_total"):
		invalidate_requests(doc, "purchase_total", remarks="Source document cancelled", force=True)
