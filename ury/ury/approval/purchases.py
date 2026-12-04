import json

import frappe
from erpnext.buying.doctype.purchase_order.purchase_order import item_last_purchase_rate
from erpnext.setup.utils import get_exchange_rate
from frappe import _
from frappe.utils import flt, getdate, nowdate

from ury.ury.approval.config import control_enabled, get_approval_levels
from ury.ury.approval.documents import approval_branch, validate_mixed_branch
from ury.ury.approval.service import assert_approved, invalidate_requests, request_approval

WARNING_FIELDS = (
	"custom_ury_warning_price_limit",
	"custom_ury_warning_percentage_limit",
)
APPROVAL_LIMIT_FIELDS = ("approval_price_limit", "approval_percentage_limit")


def validate_item(doc, method=None):
	if not doc.get("custom_ury_enable_price_control"):
		return
	for fieldname in WARNING_FIELDS:
		_require_limit(doc.get(fieldname), doc.meta.get_label(fieldname))
	rows = doc.get("custom_ury_price_approval_limits") or []
	if not rows:
		frappe.throw(_("At least one Item price approval limit is required when Price Control is enabled"))
	seen = set()
	for row in rows:
		if not row.level or row.level < 1:
			frappe.throw(_("Item price approval levels must be positive integers"))
		if row.level in seen:
			frappe.throw(_("Duplicate Item price approval level {0}").format(row.level))
		seen.add(row.level)
		for fieldname in APPROVAL_LIMIT_FIELDS:
			_require_limit(row.get(fieldname), row.meta.get_label(fieldname), row.level)


def _require_limit(value, label, level=None):
	if value in (None, ""):
		frappe.throw(
			_("{0} is mandatory when Item Price Control is enabled{1}").format(
				label, _(" at level {0}").format(level) if level else ""
			)
		)
	if flt(value) < 0:
		frappe.throw(_("{0} cannot be negative").format(label))


def before_validate(doc, method=None):
	branch = approval_branch(doc)
	if branch and not doc.flags.ury_mixed_branches and control_enabled(branch, "purchase_price"):
		_capture_price_snapshot(doc, branch)


def validate(doc, method=None):
	doc.flags.ury_purchase_price_approval_required = False
	branch = approval_branch(doc)
	if not branch or doc.flags.ury_mixed_branches or not control_enabled(branch, "purchase_price"):
		return
	levels = get_approval_levels(branch, "purchase_price", doc)
	if not hasattr(doc.flags, "ury_purchase_price_snapshot"):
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
		invalidate_requests(
			doc, "purchase_price", remarks="Purchase price no longer requires approval", force=True
		)
		return
	target_level = max(row["approval_level"] for row in violations)
	selected_levels = [level for level in levels if level["level"] == target_level]
	if not selected_levels:
		frappe.throw(_("No approver is configured for purchase price level {0}").format(target_level))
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
		levels=selected_levels,
		amount=amount,
		details=json.dumps(violations, sort_keys=True),
	)
	from ury.ury.approval.notifications import send_approval_event

	event = "high_impact" if target_level == levels[-1]["level"] else "price_hike"
	send_approval_event(request_doc, event)
	doc.flags.ury_purchase_price_approval_required = True


def before_submit(doc, method=None):
	validate_mixed_branch(doc)
	branch = approval_branch(doc)
	if (
		branch
		and control_enabled(branch, "purchase_price")
		and doc.flags.ury_purchase_price_approval_required
	):
		assert_approved(doc, "purchase_price")


def on_cancel(doc, method=None):
	branch = approval_branch(doc)
	if branch and control_enabled(branch, "purchase_price"):
		invalidate_requests(doc, "purchase_price", remarks="Source document cancelled", force=True)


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
		last_purchase_rate = flt(
			item_last_purchase_rate(
				doc.name, doc.get("conversion_rate"), row.item_code, row.get("conversion_factor")
			)
		)
		price_list = None
		price = None
		price_list_reference_rate = 0
		if last_purchase_rate <= 0:
			price_list, price = _resolve_price_list_price(doc, row)
			price_list_reference_rate = _document_currency_rate(doc, price) if price else 0
			if price and price_list_reference_rate and price.uom != row.get("uom"):
				price_list_reference_rate *= flt(row.get("conversion_factor")) or 1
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
				"Last Purchase Rate" if last_purchase_rate > 0 else ("Price List" if price else "None")
			),
		}
	doc.custom_ury_price_control_snapshot = json.dumps(snapshots, sort_keys=True)
	doc.flags.ury_purchase_price_snapshot = snapshots


def _evaluate_row(row, item, levels, snapshot, branch=None, company=None):
	reference_rate = flt(snapshot.get("reference_rate"))
	if reference_rate <= 0:
		return {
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
	warning_crossed = _crosses(
		difference,
		percentage,
		item.custom_ury_warning_price_limit,
		item.custom_ury_warning_percentage_limit,
	)
	limits = _approval_limits_for_context(item, levels, branch, company)
	first_level = levels[0]["level"]
	if first_level not in limits:
		frappe.throw(
			_("Item {0} has no approval limits for branch level {1}").format(row.item_code, first_level)
		)
	if not _crosses_limit(difference, percentage, limits[first_level]):
		return {"warning": warning} if warning_crossed else {}
	approval_level = levels[-1]["level"]
	for level in levels[1:]:
		if level["level"] not in limits:
			frappe.throw(
				_("Item {0} has no approval limits for branch level {1}").format(
					row.item_code, level["level"]
				)
			)
		if not _crosses_limit(difference, percentage, limits[level["level"]]):
			approval_level = level["level"]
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
			"price_limit": flt(item.custom_ury_warning_price_limit),
			"percentage_limit": flt(item.custom_ury_warning_percentage_limit),
		},
		"approval_limits": [
			{
				"level": level["level"],
				"price_limit": flt(limits[level["level"]].approval_price_limit),
				"percentage_limit": flt(limits[level["level"]].approval_percentage_limit),
				"amount_crossed": difference > flt(limits[level["level"]].approval_price_limit),
				"percentage_crossed": percentage > flt(limits[level["level"]].approval_percentage_limit),
			}
			for level in levels
			if level["level"] in limits
		],
		"warning": warning,
	}


def _approval_limits_for_context(item, levels, branch, company):
	limits = {}
	for level in levels:
		candidates = [row for row in item.custom_ury_price_approval_limits if row.level == level["level"]]
		if not candidates:
			continue

		def scope_score(row):
			if branch and row.get("branch") == branch:
				return 3
			if company and row.get("entity") == company:
				return 2
			if not row.get("branch") and not row.get("entity"):
				return 1
			return 0

		scored = [(scope_score(row), row) for row in candidates]
		scored = [(score, row) for score, row in scored if score]
		if scored:
			limits[level["level"]] = max(scored, key=lambda pair: pair[0])[1]
	return limits


def _crosses_limit(difference, percentage, limit):
	return _crosses(difference, percentage, limit.approval_price_limit, limit.approval_percentage_limit)


def _crosses(difference, percentage, amount_limit, percentage_limit):
	return difference > flt(amount_limit) or percentage > flt(percentage_limit)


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
