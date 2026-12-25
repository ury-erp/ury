import json

import frappe
from erpnext.setup.utils import get_exchange_rate
from erpnext.stock.doctype.item.item import get_purchase_voucher_details
from frappe import _
from frappe.utils import flt, getdate, nowdate

from ury.ury.approval.config import control_enabled, get_approval_levels
from ury.ury.approval.documents import approval_branch, validate_mixed_branch
from ury.ury.approval.service import assert_approved, invalidate_requests, request_approval
from ury.ury.telegram_alert import send_telegram_message

APPROVAL_LIMIT_FIELDS = ("approval_price_limit", "approval_percentage_limit")
# Price control is for buying only. Selling documents must never be checked or blocked by it.
# Orders are not checked: the receipt or invoice against them is.
PURCHASE_DOCTYPES = ("Purchase Receipt", "Purchase Invoice")


def validate_item(doc, method=None):
	if not doc.get("custom_ury_enable_price_control"):
		return
	if not _has_any_valid_threshold(doc):
		frappe.throw(
			_(
				"Please configure at least one valid Warning Limit or Approval Limit "
				"before enabling Purchase Price Control."
			)
		)
	seen_branches = set()
	for row in doc.get("custom_ury_price_warning_limits") or []:
		if not row.branch:
			frappe.throw(_("Branch is required for each branch-wise warning limit"))
		if row.branch in seen_branches:
			frappe.throw(_("Duplicate branch-wise warning limit for {0}").format(row.branch))
		seen_branches.add(row.branch)
		if not _is_valid_warning_row(row):
			frappe.throw(
				_(
					"Branch-wise warning limit for {0} must have at least a Warning Price Limit or a Warning Percentage Limit."
				).format(row.branch)
			)
	seen_levels = set()
	for row in doc.get("custom_ury_price_approval_limits") or []:
		if not row.level or row.level < 1:
			frappe.throw(_("Item price approval levels must be positive integers"))
		if row.level in seen_levels:
			frappe.throw(_("Duplicate Item price approval level {0}").format(row.level))
		seen_levels.add(row.level)
		if not row.approver_role:
			frappe.throw(_("Approval level {0} must have an Approver Role").format(row.level))
		if not _is_valid_approval_row(row):
			frappe.throw(
				_(
					"Approval level {0} must have at least an Approval Price Limit or an Approval Percentage Limit."
				).format(row.level)
			)
	_validate_item_approval_hierarchy(doc.get("custom_ury_price_approval_limits") or [])


def _has_any_valid_threshold(doc):
	for row in doc.get("custom_ury_price_warning_limits") or []:
		if row.enabled and _is_valid_warning_row(row):
			return True
	for row in doc.get("custom_ury_price_approval_limits") or []:
		if _is_valid_approval_row(row):
			return True
	return False


def _is_valid_warning_row(row):
	return flt(row.get("warning_price_limit")) > 0 or flt(row.get("warning_percentage_limit")) > 0


def _is_valid_approval_row(row):
	return flt(row.get("approval_price_limit")) > 0 or flt(row.get("approval_percentage_limit")) > 0


def _validate_item_approval_hierarchy(rows):
	"""Ensure higher authority levels have strictly higher limits than lower levels.

	Validation is scoped by company/branch override so a global Level 1 and a
	branch-specific Level 2 do not conflict.
	"""
	from collections import defaultdict

	groups = defaultdict(list)
	for row in rows:
		if not _is_valid_approval_row(row):
			continue
		key = (row.get("entity") or "", row.get("branch") or "")
		groups[key].append(row)

	for key, group_rows in groups.items():
		sorted_rows = sorted(group_rows, key=lambda row: row.level)
		previous = None
		for row in sorted_rows:
			current = _limit_value(row.approval_price_limit, row.approval_percentage_limit)
			if current <= 0:
				continue
			if previous is not None and current <= previous:
				scope = _scope_label(key)
				frappe.throw(
					_(
						"Approval limits must increase strictly with each authority level{0}. "
						"Level {1} must be higher than Level {2}."
					).format(scope, row.level, row.level - 1)
				)
			previous = current


def _limit_value(price_limit, percentage_limit):
	"""Return a single comparable value for a price/percentage pair.

	When both are provided, use the price limit; otherwise use whichever is set.
	This preserves the user's explicit primary input.
	"""
	price = flt(price_limit)
	percentage = flt(percentage_limit)
	if price > 0 and percentage > 0:
		return price
	return price or percentage


def _scope_label(key):
	entity, branch = key
	parts = []
	if entity:
		parts.append(_(" for company {0}").format(entity))
	if branch:
		parts.append(_(" for branch {0}").format(branch))
	return "".join(parts)


def before_validate(doc, method=None):
	# An order only records its reference price here. Saving it can update the price list,
	# so its receipt needs the price from before the order.
	if doc.doctype not in (*PURCHASE_DOCTYPES, "Purchase Order"):
		return
	branch = approval_branch(doc)
	if branch and not doc.flags.ury_mixed_branches and control_enabled(branch, "purchase_price"):
		_capture_price_snapshot(doc, branch)


def _send_purchase_hike_alert(subject, lines):
	"""Send a Telegram alert to the configured purchase hike recipients if enabled."""
	settings = frappe.get_doc("Alert Settings")
	if not settings.enable_purchase_hike_alert or not settings.purchase_hike_alert_recipients:
		return
	if not settings.telegram_token:
		return
	message = subject + "\n\n" + "\n".join(lines)
	send_telegram_message(text=message, table_field="purchase_hike_alert_recipients")


def validate(doc, method=None):
	if doc.doctype not in PURCHASE_DOCTYPES:
		return
	doc.flags.ury_purchase_price_approval_required = False
	branch = approval_branch(doc)
	company = doc.get("company")
	if not branch or doc.flags.ury_mixed_branches or not control_enabled(branch, "purchase_price"):
		return
	branch_levels = get_approval_levels(branch, "purchase_price", doc)
	item_levels = {}
	# hasattr is always true on doc.flags, so compare the value.
	if doc.flags.ury_purchase_price_snapshot is None:
		_capture_price_snapshot(doc, branch)
	snapshots = doc.flags.ury_purchase_price_snapshot
	violations = []
	warnings = []
	for row in doc.get("items") or []:
		if not row.get("item_code"):
			continue
		item = frappe.get_cached_doc("Item", row.item_code)
		if not item.get("custom_ury_enable_price_control"):
			continue
		levels = _price_levels(item, branch_levels, branch, company)
		item_levels[row.item_code] = levels
		result = _evaluate_row(
			row,
			item,
			levels,
			snapshots.get(row.name) or {},
			branch=branch,
			company=doc.get("company"),
		)
		if result.get("warning"):
			warnings.append(result["warning"])
		if result.get("approval_level"):
			result.update(
				{
					"item_name": row.get("item_name") or item.item_name,
					"quantity": flt(row.get("qty")),
					"uom": row.get("uom"),
					"currency": doc.get("currency")
					or frappe.get_cached_value("Company", doc.company, "default_currency"),
				}
			)
			violations.append(result)
	if not violations:
		for warning in warnings:
			frappe.msgprint(warning, indicator="orange")
		if warnings:
			_send_purchase_hike_alert(
				_("Purchase Price Warning: {0}").format(doc.name),
				warnings,
			)
		invalidate_requests(
			doc, "purchase_price", remarks="Purchase price no longer requires approval", force=True
		)
		return

	for result in violations:
		inherited = _find_inherited_approval(result, doc)
		if inherited:
			result["inherited_from"] = inherited

	new_violations = [row for row in violations if not row.get("inherited_from")]
	inherited_violations = [row for row in violations if row.get("inherited_from")]

	if inherited_violations:
		_inherit_approved_snapshot(doc, snapshots, inherited_violations)

	if not new_violations:
		for warning in warnings:
			frappe.msgprint(warning, indicator="orange")
		if warnings:
			_send_purchase_hike_alert(
				_("Purchase Price Warning: {0}").format(doc.name),
				warnings,
			)
		if inherited_violations:
			frappe.msgprint(
				_(
					"Purchase price hike is covered by approved source document(s); no new approval required."
				),
				indicator="green",
			)
		invalidate_requests(
			doc, "purchase_price", remarks="Purchase price hike covered by inherited approval", force=True
		)
		return

	# Only include non-inherited violations in the approval request
	highest = max(new_violations, key=lambda row: row["approval_level"])
	target_level = highest["approval_level"]
	levels = item_levels[highest["item_code"]]
	selected_level = next(level for level in levels if level["level"] == target_level)
	if not selected_level["approver_role"]:
		frappe.throw(
			_("Set an Approver Role for price approval level {0} on Item {1}").format(
				target_level, highest["item_code"]
			),
			title=_("Price Approver Missing"),
		)

	for warning in warnings:
		frappe.msgprint(warning, indicator="orange")
	amount = (
		doc.get("base_grand_total")
		or doc.get("grand_total")
		or sum(flt(row.get("base_amount") or row.get("amount")) for row in doc.get("items") or [])
	)
	request_doc = request_approval(
		doc,
		"purchase_price",
		branch,
		levels=[selected_level],
		amount=amount,
		details=json.dumps(new_violations, sort_keys=True),
	)
	from ury.ury.approval.notifications import send_approval_event

	event = "high_impact" if target_level == levels[-1]["level"] else "price_hike"
	send_approval_event(request_doc, event)

	approval_lines = [
		_("Document: {0} {1}").format(doc.doctype, doc.name),
		_("Branch: {0}").format(branch),
		_("Authority Level: {0}").format(target_level),
	]
	for result in new_violations:
		if result.get("missing_reference"):
			approval_lines.append(result.get("warning", ""))
			continue
		approval_lines.append(
			_(
				"Item {0}: rate {1} exceeds reference {2} by {3} ({4:.2f}%)."
			).format(
				result.get("item_code"),
				result.get("rate"),
				result.get("reference_rate"),
				result.get("difference"),
				result.get("percentage"),
			)
		)
	_send_purchase_hike_alert(
		_("Purchase Price Approval Required: {0}").format(doc.name),
		approval_lines,
	)
	doc.flags.ury_purchase_price_approval_required = True


def before_submit(doc, method=None):
	if doc.doctype not in PURCHASE_DOCTYPES:
		return
	validate_mixed_branch(doc)
	branch = approval_branch(doc)
	if not branch and not doc.flags.ury_mixed_branches:
		_require_branch_for_price_control(doc)
	if (
		branch
		and control_enabled(branch, "purchase_price")
		and doc.flags.ury_purchase_price_approval_required
	):
		assert_approved(doc, "purchase_price")


def _require_branch_for_price_control(doc):
	"""Stop a price-controlled purchase that has no branch, because its limits cannot be checked."""
	if doc.get("is_return"):
		return
	item_codes = {row.item_code for row in doc.get("items") or [] if row.get("item_code")}
	controlled = [
		code
		for code in sorted(item_codes)
		if frappe.get_cached_value("Item", code, "custom_ury_enable_price_control")
	]
	if not controlled or not frappe.db.exists(
		"Branch", {"company": doc.company, "custom_ury_master_approval_control": 1}
	):
		return
	frappe.throw(
		_("Set the URY Branch on this {0}. It is needed to check the purchase price of: {1}").format(
			_(doc.doctype), ", ".join(controlled)
		),
		title=_("Branch Missing"),
	)


def on_cancel(doc, method=None):
	if doc.doctype not in PURCHASE_DOCTYPES:
		return
	branch = approval_branch(doc)
	if branch and control_enabled(branch, "purchase_price"):
		invalidate_requests(doc, "purchase_price", remarks="Source document cancelled", force=True)


def _find_inherited_approval(result, doc):
	"""Return source approval details if the row's rate was already approved in a linked source document."""
	item_code = result.get("item_code")
	rate = flt(result.get("rate"))
	uom = result.get("uom")
	for source_doctype, source_name, source_item_name in _source_documents(doc):
		if not source_name:
			continue
		request = frappe.get_all(
			"URY Approval Request",
			filters={
				"reference_doctype": source_doctype,
				"reference_name": source_name,
				"control_type": "purchase_price",
				"status": "Approved",
			},
			fields=["name", "details"],
			order_by="creation desc",
			limit=1,
		)
		if not request:
			continue
		try:
			source_details = json.loads(request[0].details or "[]")
		except (TypeError, ValueError):
			continue
		for source_row in source_details:
			if not isinstance(source_row, dict):
				continue
			if source_row.get("item_code") != item_code:
				continue
			if flt(source_row.get("rate")) != rate:
				continue
			if uom and source_row.get("uom") and source_row.get("uom") != uom:
				continue
			return {
				"source_doctype": source_doctype,
				"source_document": source_name,
				"source_item_row": source_item_name,
				"source_approval_request": request[0].name,
				"source_approved_rate": source_row.get("rate"),
				"source_reference_rate": source_row.get("reference_rate"),
			}
	return None


def _source_documents(doc):
	"""Yield (doctype, name, item_row_name) for linked purchase source rows."""
	for row in doc.get("items") or []:
		if row.get("purchase_receipt") and row.get("pr_detail"):
			yield ("Purchase Receipt", row.purchase_receipt, row.pr_detail)


def _inherit_approved_snapshot(doc, snapshots, inherited_violations):
	"""Record inherited approval references in the price control snapshot."""
	for violation in inherited_violations:
		row_name = violation.get("item_row")
		if row_name and row_name in snapshots:
			snapshots[row_name]["inherited_from"] = violation.get("inherited_from")
	doc.custom_ury_price_control_snapshot = json.dumps(snapshots, sort_keys=True)


def _capture_price_snapshot(doc, branch):
	raw_snapshot = "{}"
	if doc.name and not doc.get("__islocal") and frappe.db.exists(doc.doctype, doc.name):
		raw_snapshot = frappe.db.get_value(doc.doctype, doc.name, "custom_ury_price_control_snapshot") or "{}"
	try:
		existing = json.loads(raw_snapshot)
	except (TypeError, ValueError):
		existing = {}
	posting_date = getdate(doc.get("posting_date") or doc.get("transaction_date") or nowdate())
	snapshots = {}
	for row in doc.get("items") or []:
		if not row.get("item_code"):
			continue
		item = frappe.get_cached_doc("Item", row.item_code)
		if not item.get("custom_ury_enable_price_control"):
			continue
		last_purchase_rate = last_bought_rate(
			row.item_code, doc.name, doc.get("conversion_rate"), row.get("conversion_factor")
		)
		price_list = None
		price = None
		price_list_reference_rate = 0
		if last_purchase_rate <= 0:
			price_list, price = _resolve_price_list_price(doc, row)
			price_list_reference_rate = _document_currency_rate(doc, price) if price else 0
			if price and price_list_reference_rate and price.uom != row.get("uom"):
				price_list_reference_rate *= flt(row.get("conversion_factor")) or 1
			price_list_reference_rate = _ordered_reference_rate(doc, row) or price_list_reference_rate
		identity = {
			"branch": branch,
			"item_code": row.item_code,
			"uom": row.get("uom"),
			"conversion_factor": flt(row.get("conversion_factor")) or 1,
			"supplier": doc.get("supplier"),
			"price_list": price_list,
			"posting_date": str(posting_date),
			"currency": doc.get("currency"),
			"conversion_rate": flt(doc.get("conversion_rate")),
			"reference_policy": "last_purchase_then_price_list",
		}
		previous = existing.get(row.name) or {}
		if previous.get("identity") == identity:
			snapshots[row.name] = previous
			continue
		snapshots[row.name] = {
			"identity": identity,
			"price_list": price_list,
			"price_list_rate": flt(price.price_list_rate) if price else 0,
			"price_list_reference_rate": price_list_reference_rate,
			"last_purchase_rate": last_purchase_rate,
			"reference_rate": last_purchase_rate or price_list_reference_rate,
			"reference_source": (
				"Last Purchase Rate"
				if last_purchase_rate > 0
				else ("Price List" if price_list_reference_rate else "None")
			),
		}
	doc.custom_ury_price_control_snapshot = json.dumps(snapshots, sort_keys=True)
	doc.flags.ury_purchase_price_snapshot = snapshots


def _ordered_reference_rate(doc, row):
	"""Return the price list rate recorded by the linked order, in this row's UOM and currency."""
	order_item = row.get("purchase_order_item") or row.get("po_detail")
	if not row.get("purchase_order") or not order_item:
		return 0
	snapshot = frappe.db.get_value(
		"Purchase Order", row.get("purchase_order"), "custom_ury_price_control_snapshot"
	)
	ordered = json.loads(snapshot or "{}").get(order_item) or {}
	if not ordered or ordered["identity"]["item_code"] != row.item_code:
		return 0
	identity = ordered["identity"]
	company_rate = flt(ordered.get("price_list_reference_rate")) * (flt(identity["conversion_rate"]) or 1)
	stock_uom_rate = company_rate / (flt(identity["conversion_factor"]) or 1)
	return stock_uom_rate * (flt(row.get("conversion_factor")) or 1) / (flt(doc.get("conversion_rate")) or 1)


def last_bought_rate(item_code, document_name=None, conversion_rate=1, conversion_factor=1):
	"""Return the rate of the latest submitted receipt or invoice, or 0.

	ERPNext's own last purchase rate also counts orders. An order needs no approval,
	so its rate would hide the price hike on its own receipt.
	"""
	latest = None
	for doctype in PURCHASE_DOCTYPES:
		for voucher in get_purchase_voucher_details(doctype, item_code, document_name):
			if not latest or voucher.posting_date > latest.posting_date:
				latest = voucher
	if latest:
		stock_uom_rate = flt(latest.base_net_rate) / (flt(latest.conversion_factor) or 1)
	elif frappe.db.exists("Purchase Order Item", {"item_code": item_code, "docstatus": 1}):
		# The rate on the Item was written by an order.
		stock_uom_rate = 0
	else:
		stock_uom_rate = flt(frappe.get_cached_value("Item", item_code, "last_purchase_rate"))
	return stock_uom_rate * (flt(conversion_factor) or 1) / (flt(conversion_rate) or 1)


def _evaluate_row(row, item, levels, snapshot, branch=None, company=None):
	reference_rate = flt(snapshot.get("reference_rate"))
	if reference_rate <= 0:
		if not levels:
			return {
				"warning": _(
					"Item {0} has no Last Purchase Rate or Price List price, so its price increase was not checked."
				).format(row.item_code)
			}
		return {
			"item_code": row.item_code,
			"approval_level": levels[-1]["level"],
			"missing_reference": True,
			"warning": _(
				"No Last Purchase Rate or Price List price exists for Item {0} in {1}; purchase price requires exception approval."
			).format(row.item_code, snapshot.get("price_list") or _("the configured buying price list")),
		}
	rate = flt(row.get("rate"))
	difference = max(rate - reference_rate, 0)
	if difference <= 0:
		return {}
	percentage = difference / reference_rate * 100
	reference_source = snapshot.get("reference_source") or "Price List"
	if reference_source == "Last Purchase Rate":
		warning = _("Item {0}: rate {1} exceeds the Last Purchase Rate {2} by {3} ({4:.2f}%).").format(
			row.item_code, rate, reference_rate, difference, percentage
		)
	else:
		warning = _("Item {0}: rate {1} exceeds the {2} price {3} by {4} ({5:.2f}%).").format(
			row.item_code, rate, snapshot.get("price_list"), reference_rate, difference, percentage
		)
	warning_limits = _warning_limits_for_context(item, branch)
	warning_crossed = _crosses(
		difference,
		percentage,
		warning_limits.get("warning_price_limit"),
		warning_limits.get("warning_percentage_limit"),
	)
	limits = _approval_limits_for_context(item, levels, branch, company)
	if not limits:
		return {"warning": warning} if warning_crossed else {}

	# Only consider authority levels that this item actually defines.
	item_levels = sorted(limits.keys())
	first_level = item_levels[0]
	if not _crosses_limit(difference, percentage, limits[first_level]):
		return {"warning": warning} if warning_crossed else {}
	approval_level = item_levels[-1]
	for lvl in item_levels[1:]:
		if not _crosses_limit(difference, percentage, limits[lvl]):
			approval_level = lvl
			break
	return {
		"item_code": row.item_code,
		"item_row": row.name,
		"price_list": snapshot.get("price_list"),
		"price_list_rate": flt(snapshot.get("price_list_rate")),
		"price_list_reference_rate": flt(snapshot.get("price_list_reference_rate")),
		"last_purchase_rate": flt(snapshot.get("last_purchase_rate")),
		"reference_source": reference_source,
		"reference_rate": reference_rate,
		"rate": rate,
		"difference": difference,
		"percentage": percentage,
		"approval_level": approval_level,
		"warning_limits": {
			"price_limit": flt(warning_limits.get("warning_price_limit")),
			"percentage_limit": flt(warning_limits.get("warning_percentage_limit")),
		},
		"approval_limits": [
			{
				"level": level["level"],
				"price_limit": flt(limits[level["level"]].approval_price_limit),
				"percentage_limit": flt(limits[level["level"]].approval_percentage_limit),
				"amount_crossed": flt(limits[level["level"]].approval_price_limit) > 0
				and difference >= flt(limits[level["level"]].approval_price_limit),
				"percentage_crossed": flt(limits[level["level"]].approval_percentage_limit) > 0
				and percentage >= flt(limits[level["level"]].approval_percentage_limit),
			}
			for level in levels
			if level["level"] in limits
		],
		"warning": warning,
	}


def _price_levels(item, branch_levels, branch, company):
	"""Return the approval levels set on the Item.

	Older items have no approver role on their rows, so the Branch levels fill it in.
	"""
	branch_roles = {level["level"]: level["approver_role"] for level in branch_levels}
	rows = _score_item_approval_rows(item.custom_ury_price_approval_limits or [], branch, company)
	levels = [
		{
			"level": number,
			"approver_role": _approver_role_for_item_level(item, number, branch, company)
			or branch_roles.get(number),
			"approver_user": None,
		}
		for number in sorted({row.level for _score, row in rows})
	]
	return levels or branch_levels


def _approval_limits_for_context(item, levels, branch, company):
	limits = {}
	for level in levels:
		candidates = [row for row in item.custom_ury_price_approval_limits if row.level == level["level"]]
		if not candidates:
			continue

		scored = _score_item_approval_rows(candidates, branch, company)
		if scored:
			limits[level["level"]] = max(scored, key=lambda pair: pair[0])[1]
	return limits


def _approver_role_for_item_level(item, level, branch, company):
	candidates = [row for row in item.custom_ury_price_approval_limits if row.level == level]
	scored = _score_item_approval_rows(candidates, branch, company)
	if not scored:
		return None
	best = max(scored, key=lambda pair: pair[0])[1]
	return best.get("approver_role")


def _score_item_approval_rows(rows, branch, company):
	def scope_score(row):
		if branch and row.get("branch") == branch:
			return 3
		if company and row.get("entity") == company:
			return 2
		if not row.get("branch") and not row.get("entity"):
			return 1
		return 0

	scored = [(scope_score(row), row) for row in rows]
	return [(score, row) for score, row in scored if score]


def _warning_limits_for_context(item, branch):
	candidates = [row for row in item.custom_ury_price_warning_limits if row.enabled and _is_valid_warning_row(row)]
	for row in candidates:
		if row.branch == branch:
			return {
				"warning_price_limit": row.warning_price_limit,
				"warning_percentage_limit": row.warning_percentage_limit,
			}
	return {"warning_price_limit": 0, "warning_percentage_limit": 0}


def _crosses_limit(difference, percentage, limit):
	return _crosses(difference, percentage, limit.approval_price_limit, limit.approval_percentage_limit)


def _crosses(difference, percentage, amount_limit, percentage_limit):
	amount_limit = flt(amount_limit)
	percentage_limit = flt(percentage_limit)
	amount_crossed = amount_limit > 0 and difference >= amount_limit
	percentage_crossed = percentage_limit > 0 and percentage >= percentage_limit
	return amount_crossed or percentage_crossed


def _resolve_price_list_price(doc, row):
	for price_list in (doc.get("buying_price_list"), "Standard Buying"):
		if not price_list:
			continue
		price = _price_list_price(doc, row, price_list)
		if price:
			return price_list, price
	return None, None


def _price_list_price(doc, row, price_list):
	if not price_list:
		return None
	posting_date = getdate(doc.get("posting_date") or doc.get("transaction_date") or nowdate())
	stock_uom = frappe.db.get_value("Item", row.item_code, "stock_uom")
	uoms = list(dict.fromkeys(uom for uom in (row.get("uom"), stock_uom) if uom))
	filters = {"item_code": row.item_code, "price_list": price_list, "buying": 1, "uom": ["in", uoms]}
	if doc.creation:
		filters["creation"] = ["<=", doc.creation]
	candidates = frappe.get_all(
		"Item Price",
		filters=filters,
		fields=[
			"name",
			"price_list",
			"price_list_rate",
			"currency",
			"uom",
			"supplier",
			"valid_from",
			"valid_upto",
			"creation",
		],
		order_by="valid_from desc, creation desc",
	)
	valid = []
	for candidate in candidates:
		if candidate.supplier and candidate.supplier != doc.get("supplier"):
			continue
		if candidate.valid_from and getdate(candidate.valid_from) > posting_date:
			continue
		if candidate.valid_upto and getdate(candidate.valid_upto) < posting_date:
			continue
		valid.append(candidate)
	if not valid:
		return None
	preferred_uom = row.get("uom") or stock_uom
	valid.sort(
		key=lambda price: (
			price.uom == preferred_uom,
			price.supplier == doc.get("supplier") and bool(doc.get("supplier")),
			getdate(price.valid_from or "1900-01-01"),
			price.creation,
		),
		reverse=True,
	)
	return valid[0]


@frappe.whitelist()
def get_item_reference_price(item_code: str):
	"""Return a reference purchase price for Item-master auto-calculation.

	Priority: last purchase rate → Standard Buying price list.
	Returns 0 if no reference is available.
	"""
	last_purchase_rate = last_bought_rate(item_code)
	if last_purchase_rate > 0:
		return last_purchase_rate
	price = frappe.get_all(
		"Item Price",
		filters={"item_code": item_code, "price_list": "Standard Buying", "buying": 1},
		fields=["price_list_rate"],
		order_by="valid_from desc, creation desc",
		limit=1,
	)
	return flt(price[0].price_list_rate) if price else 0


def _document_currency_rate(doc, price):
	document_currency = doc.get("currency") or frappe.get_cached_value(
		"Company", doc.company, "default_currency"
	)
	if price.currency == document_currency:
		return flt(price.price_list_rate)
	company_currency = frappe.get_cached_value("Company", doc.company, "default_currency")
	if price.currency == company_currency and flt(doc.get("conversion_rate")):
		return flt(price.price_list_rate) / flt(doc.conversion_rate)
	posting_date = getdate(doc.get("posting_date") or doc.get("transaction_date") or nowdate())
	exchange_rate = get_exchange_rate(price.currency, document_currency, posting_date, "for_buying")
	return flt(price.price_list_rate) * flt(exchange_rate) if exchange_rate else 0
