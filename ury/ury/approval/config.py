import json

import frappe
from frappe import _
from frappe.database import get_db
from frappe.utils import flt

CONTROL_FIELDS = {
	"purchase_price": "custom_ury_purchase_approval_levels",
	"purchase_total": "custom_ury_purchase_approval_levels",
	"expense": "custom_ury_expense_approval_levels",
	"backdated": "custom_ury_backdated_approval_levels",
}

ENABLE_FIELDS = {
	"purchase_total": "custom_ury_enable_purchase_approval",
	"payment": "custom_ury_enable_payment_approval",
	"expense": "custom_ury_enable_expense_approval",
	"backdated": "custom_ury_enable_backdated_control",
}


def control_enabled(branch, control_type):
	if not branch:
		return False
	config = frappe.get_cached_doc("Branch", branch)
	if not config.get("custom_ury_master_approval_control"):
		return False
	if control_type == "purchase_price":
		return True
	return bool(config.get(ENABLE_FIELDS[control_type]))


def validate_branch(doc, method=None):
	for control_type, fieldname in CONTROL_FIELDS.items():
		if control_type == "purchase_price":
			continue
		if doc.get(ENABLE_FIELDS[control_type]):
			_validate_levels(doc.get(fieldname) or [], control_type)
	purchase_levels = doc.get("custom_ury_purchase_approval_levels") or []
	if purchase_levels and not doc.get(ENABLE_FIELDS["purchase_total"]):
		_validate_levels(purchase_levels, "purchase_price")
	if doc.get(ENABLE_FIELDS["purchase_total"]):
		_validate_purchase_total_limits(purchase_levels)
	if doc.get("custom_ury_enable_payment_approval"):
		_validate_levels(doc.get("custom_ury_payment_approval_levels") or [], "payment")
	lock_day = doc.get("custom_ury_backdated_lock_day")
	if lock_day and not 1 <= lock_day <= 31:
		frappe.throw(_("Backdated Lock Day must be between 1 and 31"))


def _validate_purchase_total_limits(rows):
	rows = sorted(rows, key=lambda row: row.level)
	if len(rows) > 1:
		rows[-1].payment_limit = 0
	limited_rows = rows if len(rows) == 1 else rows[:-1]
	previous_limit = None
	for row in limited_rows:
		raw_limit = row.get("payment_limit")
		if raw_limit not in (None, "") and flt(raw_limit) < 0:
			frappe.throw(_("Payment Limit cannot be negative"))
		if raw_limit in (None, "") or (len(rows) > 1 and not flt(raw_limit)):
			if row.level == 1:
				frappe.throw(
					_("Payment Limit is mandatory at Level 1 when Purchase Total Approval is enabled")
				)
			frappe.throw(
				_("Payment Limit is required at Level {0} before adding Level {1}").format(
					row.level, row.level + 1
				)
			)
		limit = flt(raw_limit)
		if previous_limit is not None and limit <= previous_limit:
			frappe.throw(_("Payment Limits must increase with each non-final approval level"))
		previous_limit = limit


def _validate_levels(rows, control_type):
	if not rows:
		frappe.throw(
			_("At least one approver is required when {0} is enabled").format(
				control_type.replace("_", " ").title()
			)
		)
	seen = set()
	groups = {}
	for row in rows:
		if not row.approver_role:
			frappe.throw(_("Every approval level must have an Approver Role"))
		if not row.level or row.level < 1:
			frappe.throw(_("Approval levels must be positive integers"))
		if row.get("threshold") and row.get("threshold") < 0:
			frappe.throw(_("Payment Limits cannot be negative"))
		key = (row.get("payment_type") or "", row.get("mode_of_payment") or "", row.level)
		if key in seen:
			frappe.throw(
				_("Duplicate approval level {0} for {1}").format(
					row.level, row.get("payment_type") or control_type
				)
			)
		seen.add(key)
		group_key = key[:2] if control_type == "payment" else ("", "")
		groups.setdefault(group_key, []).append(row.level)

	for (payment_type, mode_of_payment), levels in groups.items():
		expected = list(range(1, len(levels) + 1))
		if sorted(levels) == expected:
			continue
		rule = control_type.replace("_", " ").title()
		if control_type == "payment":
			rule = payment_type or rule
			if mode_of_payment:
				rule = f"{rule} / {mode_of_payment}"
		frappe.throw(
			_(
				"{0} approval levels must start at Level 1 and continue sequentially without gaps "
				"(1, 2, 3, ...). Found: {1}."
			).format(rule, ", ".join(str(level) for level in sorted(levels)))
		)


def get_approval_levels(branch, control_type, doc=None):
	config = frappe.get_doc("Branch", branch)
	if control_type == "payment":
		return get_payment_levels(config, doc)
	rows = config.get(CONTROL_FIELDS[control_type]) or []
	return [_level_dict(row) for row in sorted(rows, key=lambda row: row.level)]


def get_payment_levels(config, doc):
	payment_type = get_payment_type(doc)
	exposures = _invoice_exposures(doc)
	_set_payment_exposure_snapshot(doc, payment_type, exposures)
	candidate_rows = [
		row
		for row in (config.get("custom_ury_payment_approval_levels") or [])
		if row.payment_type == payment_type
		and (not row.mode_of_payment or row.mode_of_payment == doc.get("mode_of_payment"))
	]
	specific_rows = [row for row in candidate_rows if row.mode_of_payment]
	rows = specific_rows or candidate_rows
	if not rows and payment_type in {"Cash", "Employee Advance", "Supplier Advance"}:
		fieldname = (
			"custom_ury_advance_approver_role"
			if payment_type in {"Employee Advance", "Supplier Advance"}
			else "custom_ury_cash_approver_role"
		)
		return [{"level": 1, "approver_role": config.get(fieldname), "approver_user": None}]
	if not rows:
		frappe.throw(
			_("No {0} payment approval rule is configured for branch {1}").format(payment_type, config.name)
		)
	amount = _payment_amount(doc)
	rows = sorted(rows, key=lambda row: row.level)
	for row in rows:
		threshold = row.threshold
		if payment_type == "Bank" and threshold in (None, 0):
			threshold = config.get("custom_ury_default_bank_threshold")
		if threshold and (
			all(exposure["cumulative_amount"] <= threshold for exposure in exposures)
			if exposures
			else amount <= threshold
		):
			return [_level_dict(row)]
	if rows[-1].level != 1 or len(rows) == 1:
		return [_level_dict(rows[-1])]
	return [_level_dict(rows[-1])]


def get_payment_type(doc):
	if doc.doctype == "Employee Advance":
		return "Employee Advance"
	if doc.get("custom_ury_payment_category"):
		return doc.custom_ury_payment_category
	if (
		doc.doctype == "Payment Entry"
		and doc.get("payment_type") == "Pay"
		and doc.get("party_type") == "Supplier"
		and (
			flt(doc.get("unallocated_amount")) > 0
			or any(row.reference_doctype == "Purchase Order" for row in doc.get("references") or [])
		)
	):
		return "Supplier Advance"
	mode = doc.get("mode_of_payment")
	mode_type = frappe.db.get_value("Mode of Payment", mode, "type") if mode else None
	if mode_type == "Cash":
		return "Cash"
	if mode_type == "Phone":
		return "UPI"
	return "Bank"


def _invoice_exposures(doc):
	if doc.doctype != "Payment Entry":
		return []
	current = {}
	for row in doc.get("references") or []:
		if row.reference_doctype not in {"Purchase Invoice", "Sales Invoice"} or not row.reference_name:
			continue
		key = (row.reference_doctype, row.reference_name)
		exchange_rate = flt(
			doc.get("source_exchange_rate") if doc.payment_type == "Receive" else doc.get("target_exchange_rate")
		) or 1
		exposure = current.setdefault(
			key,
			{
				"reference_doctype": row.reference_doctype,
				"reference_name": row.reference_name,
				"current_allocated_amount": 0,
			},
		)
		exposure["current_allocated_amount"] += flt(row.allocated_amount) * exchange_rate
	if not current:
		return []

	lock_payment_invoices(doc)
	submitted = _submitted_invoice_payments(doc, tuple(current))
	exposures = []
	for key in sorted(current):
		exposure = current[key]
		existing = flt(submitted.get(key))
		exposure["existing_submitted_amount"] = existing
		exposure["cumulative_amount"] = existing + flt(exposure["current_allocated_amount"])
		exposures.append(exposure)
	return exposures


def lock_payment_invoices(doc):
	if doc.doctype != "Payment Entry":
		return
	references = sorted(
		{
			(row.reference_doctype, row.reference_name)
			for row in doc.get("references") or []
			if row.reference_doctype in {"Purchase Invoice", "Sales Invoice"} and row.reference_name
		}
	)
	for reference_doctype, reference_name in references:
		frappe.db.get_value(reference_doctype, reference_name, "name", for_update=True)


def _submitted_invoice_payments(doc, references):
	conditions = []
	values = []
	for reference_doctype, reference_name in references:
		conditions.append("(reference_doctype = %s AND reference_name = %s)")
		values.extend([reference_doctype, reference_name])
	where = "docstatus = 1 AND (" + " OR ".join(conditions) + ")"
	if doc.name:
		where += " AND parent != %s"
		values.append(doc.name)
	read_db = get_db(
		socket=frappe.db.socket,
		host=frappe.db.host,
		user=frappe.db.user,
		password=frappe.db.password,
		port=frappe.db.port,
		cur_db_name=frappe.db.cur_db_name,
	)
	try:
		rows = read_db.sql(
			"SELECT parent, reference_doctype, reference_name, allocated_amount "
			f"FROM `tabPayment Entry Reference` WHERE {where}",
			values,
			as_dict=True,
		)
		if not rows:
			return {}
		parents = list({row.parent for row in rows})
		placeholders = ", ".join(["%s"] * len(parents))
		payment_rows = read_db.sql(
			"SELECT name, payment_type, source_exchange_rate, target_exchange_rate "
			f"FROM `tabPayment Entry` WHERE name IN ({placeholders})",
			parents,
			as_dict=True,
		)
	finally:
		read_db.close()
	exchange_rates = {
		row.name: flt(
			row.source_exchange_rate if row.payment_type == "Receive" else row.target_exchange_rate
		)
		or 1
		for row in payment_rows
	}
	totals = {}
	for row in rows:
		key = (row.reference_doctype, row.reference_name)
		totals[key] = totals.get(key, 0) + flt(row.allocated_amount) * exchange_rates.get(row.parent, 1)
	return totals


def _set_payment_exposure_snapshot(doc, payment_type, exposures):
	if doc.doctype != "Payment Entry" or not doc.meta.has_field("custom_ury_payment_exposure_snapshot"):
		return
	exchange_rate = flt(
		doc.get("source_exchange_rate") if doc.payment_type == "Receive" else doc.get("target_exchange_rate")
	) or 1
	payload = {
		"payment_classification": payment_type,
		"party_type": doc.get("party_type"),
		"party": doc.get("party"),
		"currency": frappe.get_cached_value("Company", doc.company, "default_currency"),
		"unallocated_advance_amount": flt(doc.get("unallocated_amount")) * exchange_rate,
		"invoice_exposures": exposures,
	}
	if payment_type == "Supplier Advance" and exposures and flt(doc.get("unallocated_amount")):
		payload["accounting_treatment"] = (
			"Allocate only up to each invoice outstanding amount; the unallocated excess remains a supplier advance."
		)
	doc.custom_ury_payment_exposure_snapshot = json.dumps(payload, sort_keys=True, separators=(",", ":"))


def _payment_amount(doc):
	from frappe.utils import flt

	return flt(
		doc.get("advance_amount") if doc.doctype == "Employee Advance" else doc.get("base_paid_amount")
	)


def _level_dict(row):
	return {
		"level": row.level,
		"approver_role": row.approver_role,
		"approver_user": None,
	}
