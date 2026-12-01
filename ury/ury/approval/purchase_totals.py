import json

import frappe
from frappe import _
from frappe.utils import flt

from ury.ury.approval.config import control_enabled, get_approval_levels
from ury.ury.approval.documents import approval_branch, validate_mixed_branch
from ury.ury.approval.service import assert_approved, invalidate_requests, request_approval


def validate(doc, method=None):
	doc.flags.ury_purchase_total_approval_required = False
	branch = approval_branch(doc)
	if not branch or doc.flags.ury_mixed_branches or not control_enabled(branch, "purchase_total"):
		return

	levels = get_approval_levels(branch, "purchase_total", doc)
	config = frappe.get_doc("Branch", branch)
	limits = {
		row.level: flt(row.get("payment_limit"))
		for row in config.get("custom_ury_purchase_approval_levels") or []
	}
	amount = flt(doc.get("base_grand_total"))
	target_level = _target_level(amount, levels, limits)
	if not target_level:
		invalidate_requests(
			doc, "purchase_total", remarks="Purchase total no longer requires approval", force=True
		)
		return

	selected_level = next(level for level in levels if level["level"] == target_level)
	details = {
		"amount_field": "base_grand_total",
		"amount": amount,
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
		amount=amount,
		details=json.dumps(details, sort_keys=True),
	)
	doc.flags.ury_purchase_total_approval_required = True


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


def _target_level(amount, levels, limits):
	if not levels:
		frappe.throw(_("No approvers are configured for Purchase Total Approval"))
	if amount <= limits[levels[0]["level"]]:
		return None
	if len(levels) == 1:
		return levels[0]["level"]
	for level in levels[1:-1]:
		if amount <= limits[level["level"]]:
			return level["level"]
	return levels[-1]["level"]
