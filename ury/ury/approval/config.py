import json

import frappe
from frappe import _
from frappe.database import get_db
from frappe.utils import flt

from ury.ury.approval import journal_payments

CONTROL_FIELDS = {
	"purchase_price": "custom_ury_purchase_approval_levels",
	"purchase_total": "custom_ury_purchase_approval_levels",
	"backdated": "custom_ury_backdated_approval_roles",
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
	purchase_levels = doc.get("custom_ury_purchase_approval_levels") or []
	if doc.get(ENABLE_FIELDS["purchase_total"]):
		_validate_ascending_limits(
			sorted(purchase_levels, key=lambda row: row.level),
			_("Purchase Approval"),
		)
	elif purchase_levels:
		_validate_sequential_levels(
			sorted(purchase_levels, key=lambda row: row.level),
			_("Purchase Approval"),
		)

	if doc.get(ENABLE_FIELDS["payment"]):
		_validate_payment_groups(doc.get("custom_ury_payment_approval_levels") or [])

	if doc.get(ENABLE_FIELDS["backdated"]):
		roles = doc.get("custom_ury_backdated_approval_roles") or []
		if not roles:
			frappe.throw(_("At least one Backdated Exception Approval Role is required when Backdated Control is enabled"))
		seen = set()
		for row in roles:
			if not row.role:
				frappe.throw(_("Every Backdated Exception Approval Role row must have a Role"))
			if row.role in seen:
				frappe.throw(_("Duplicate role {0} in Backdated Exception Approval Roles").format(row.role))
			seen.add(row.role)

	if doc.get(ENABLE_FIELDS["expense"]):
		if not doc.get("custom_ury_expense_up_to_budget_approval"):
			frappe.throw(_("Expense Up to Budget Approval role is required when Expense Approval is enabled"))
		if not doc.get("custom_ury_expense_above_budget_approval"):
			frappe.throw(_("Expense Above Budget Approval role is required when Expense Approval is enabled"))

	lock_day = doc.get("custom_ury_backdated_lock_day")
	if lock_day and not 1 <= lock_day <= 31:
		frappe.throw(_("Month Lock Day must be between 1 and 31"))


def _validate_payment_groups(rows):
	groups = {}
	for row in rows:
		if not row.approver_role:
			frappe.throw(_("Every Payment Approval level must have an Approver Role"))
		if not row.level or row.level < 1:
			frappe.throw(_("Payment Approval levels must be positive integers"))
		key = (row.get("payment_type") or "", row.get("mode_of_payment") or "")
		groups.setdefault(key, []).append(row)
	for key, group_rows in groups.items():
		label = " ".join(filter(None, key)) or _("Default Payment Approval")
		sorted_rows = sorted(group_rows, key=lambda row: row.level)
		_validate_sequential_levels(sorted_rows, label)
		_validate_ascending_limits(sorted_rows, label)


def _validate_sequential_levels(rows, label):
	if not rows:
		frappe.throw(_("At least one approver is required when {0} is enabled").format(label))
	seen = set()
	for row in rows:
		if not row.approver_role:
			frappe.throw(_("Every {0} level must have an Approver Role").format(label))
		if not row.level or row.level < 1:
			frappe.throw(_("{0} levels must be positive integers").format(label))
		if row.level in seen:
			frappe.throw(_("Duplicate level {0} in {1}").format(row.level, label))
		seen.add(row.level)
	expected = list(range(1, len(rows) + 1))
	if sorted(seen) != expected:
		frappe.throw(
			_(
				"{0} levels must start at Level 1 and continue sequentially without gaps "
				"(1, 2, 3, ...). Found: {1}."
			).format(label, ", ".join(str(level) for level in sorted(seen)))
		)


def _validate_ascending_limits(rows, label):
	if not rows:
		return
	seen_levels = set()
	previous_limit = None
	for row in rows:
		if not row.approver_role:
			frappe.throw(_("Every {0} level must have an Approver Role").format(label))
		if not row.level or row.level < 1:
			frappe.throw(_("{0} levels must be positive integers").format(label))
		if row.level in seen_levels:
			frappe.throw(_("Duplicate level {0} in {1}").format(row.level, label))
		seen_levels.add(row.level)
		limit = flt(row.get("payment_limit") or row.get("threshold"))
		if limit <= 0:
			frappe.throw(_("{0} at Level {1} must have a positive limit").format(label, row.level))
		if previous_limit is not None and limit <= previous_limit:
			frappe.throw(_("{0} limits must increase strictly with each level").format(label))
		previous_limit = limit


def _level_value(level):
	return level.level if hasattr(level, "level") else level["level"]


def select_threshold_level(amount, levels, limits):
	if not levels:
		return None
	first_level = _level_value(levels[0])
	if amount < limits[first_level]:
		return None
	selected = first_level
	for level in levels[1:]:
		level_number = _level_value(level)
		if amount >= limits[level_number]:
			selected = level_number
	return selected


def get_approval_levels(branch, control_type, doc=None):
	config = frappe.get_doc("Branch", branch)
	if control_type == "payment":
		return get_payment_levels(config, doc)
	if control_type == "backdated":
		return _backdated_levels(config)
	rows = config.get(CONTROL_FIELDS[control_type]) or []
	return [_level_dict(row) for row in sorted(rows, key=lambda row: row.level)]


def _backdated_levels(config):
	roles = config.get("custom_ury_backdated_approval_roles") or []
	return [
		{"level": index + 1, "approver_role": row.role, "approver_user": None}
		for index, row in enumerate(roles)
	]


def get_payment_levels(config, doc):
	payment_type = get_payment_type(doc)
	exposures = _invoice_exposures(doc)
	_set_payment_exposure_snapshot(doc, payment_type, exposures)
	rows = config.get("custom_ury_payment_approval_levels") or []
	candidate_rows = _matching_payment_rows(rows, payment_type, doc.get("mode_of_payment"))
	if candidate_rows:
		return _select_payment_levels(candidate_rows, config, doc, payment_type, exposures)

	threshold = _default_threshold(config, payment_type)
	role = _default_payment_approver_role(config, payment_type)
	if threshold > 0 and role:
		if _payment_approval_amount(doc, exposures) >= threshold:
			return [{"level": 1, "approver_role": role, "approver_user": None}]
	return []


def _matching_payment_rows(rows, payment_type, mode_of_payment):
	exact_type_mode = []
	exact_type_blank_mode = []
	blank_type_exact_mode = []
	blank_type_blank_mode = []
	for row in rows:
		row_type = row.get("payment_type") or ""
		row_mode = row.get("mode_of_payment") or ""
		if row_type == payment_type and row_mode == mode_of_payment:
			exact_type_mode.append(row)
		elif row_type == payment_type and not row_mode:
			exact_type_blank_mode.append(row)
		elif not row_type and row_mode == mode_of_payment:
			blank_type_exact_mode.append(row)
		elif not row_type and not row_mode:
			blank_type_blank_mode.append(row)
	for group in (exact_type_mode, exact_type_blank_mode, blank_type_exact_mode, blank_type_blank_mode):
		if group:
			return group
	return []


def _select_payment_levels(rows, config, doc, payment_type, exposures):
	rows = sorted(rows, key=lambda row: row.level)
	limits = {
		row.level: flt(row.get("threshold") or _default_threshold(config, payment_type)) for row in rows
	}
	target_level = select_threshold_level(_payment_approval_amount(doc, exposures), rows, limits)
	if target_level is None:
		return []
	selected = next(level for level in rows if _level_value(level) == target_level)
	return _level_dicts([selected])


def _default_threshold(config, payment_type=None):
	return flt(config.get("custom_ury_default_bank_threshold"))


def _default_payment_approver_role(config, payment_type):
	if payment_type == "Cash":
		return config.get("custom_ury_cash_approver_role")
	if payment_type in {"Employee Advance", "Supplier Advance"}:
		return config.get("custom_ury_advance_approver_role")
	return config.get("custom_ury_default_payment_approver_role")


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
	if doc.doctype == "Journal Entry" and not mode:
		return journal_payments.payment_type(doc)
	mode_type = frappe.db.get_value("Mode of Payment", mode, "type") if mode else None
	if mode_type == "Cash":
		return "Cash"
	if mode_type == "Phone":
		return "UPI"
	return "Bank"


def _invoice_exposures(doc):
	if doc.doctype == "Journal Entry":
		current = {
			key: {"reference_doctype": key[0], "reference_name": key[1], "current_allocated_amount": amount}
			for key, amount in journal_payments.invoice_payments(doc).items()
		}
	elif doc.doctype == "Payment Entry":
		current = _payment_entry_allocations(doc)
	else:
		return []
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


def _payment_entry_allocations(doc):
	current = {}
	for row in doc.get("references") or []:
		if row.reference_doctype not in {"Purchase Invoice", "Sales Invoice"} or not row.reference_name:
			continue
		key = (row.reference_doctype, row.reference_name)
		exchange_rate = (
			flt(
				doc.get("source_exchange_rate")
				if doc.payment_type == "Receive"
				else doc.get("target_exchange_rate")
			)
			or 1
		)
		exposure = current.setdefault(
			key,
			{
				"reference_doctype": row.reference_doctype,
				"reference_name": row.reference_name,
				"current_allocated_amount": 0,
			},
		)
		exposure["current_allocated_amount"] += flt(row.allocated_amount) * exchange_rate
	return current


def lock_payment_invoices(doc):
	if doc.doctype == "Journal Entry":
		_lock_invoices(journal_payments.paid_invoices(doc))
		return
	if doc.doctype != "Payment Entry":
		return
	references = sorted(
		{
			(row.reference_doctype, row.reference_name)
			for row in doc.get("references") or []
			if row.reference_doctype in {"Purchase Invoice", "Sales Invoice"} and row.reference_name
		}
	)
	_lock_invoices(references)


def _lock_invoices(references):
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
		totals = journal_payments.submitted_invoice_payments(
			read_db, [name for doctype, name in references if doctype == "Purchase Invoice"], doc.name
		)
		if not rows:
			return totals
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
		row.name: flt(row.source_exchange_rate if row.payment_type == "Receive" else row.target_exchange_rate)
		or 1
		for row in payment_rows
	}
	for row in rows:
		key = (row.reference_doctype, row.reference_name)
		totals[key] = totals.get(key, 0) + flt(row.allocated_amount) * exchange_rates.get(row.parent, 1)
	return totals


def _set_payment_exposure_snapshot(doc, payment_type, exposures):
	if doc.doctype == "Journal Entry":
		doc.flags.ury_payment_exposure_snapshot = json.dumps(
			{"payment_classification": payment_type, "invoice_exposures": exposures}, sort_keys=True
		)
		return
	if doc.doctype != "Payment Entry" or not doc.meta.has_field("custom_ury_payment_exposure_snapshot"):
		return
	exchange_rate = (
		flt(
			doc.get("source_exchange_rate")
			if doc.payment_type == "Receive"
			else doc.get("target_exchange_rate")
		)
		or 1
	)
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


def _payment_approval_amount(doc, exposures):
	"""Return the amount to check against the limits.

	The payment total catches one payment split over many bills. The cumulative
	amount catches one bill split over many payments.
	"""
	return max([_payment_amount(doc), *(flt(row["cumulative_amount"]) for row in exposures)])


def _payment_amount(doc):
	if doc.doctype == "Journal Entry":
		return journal_payments.paid_amount(doc)
	return flt(
		doc.get("advance_amount") if doc.doctype == "Employee Advance" else doc.get("base_paid_amount")
	)


def _level_dicts(rows):
	levels = []
	seen = set()
	for row in rows:
		level = _level_dict(row)
		identity = (level["approver_role"], level["approver_user"])
		if identity not in seen:
			levels.append(level)
			seen.add(identity)
	return levels


def _level_dict(row):
	return {
		"level": row.level,
		"approver_role": row.approver_role,
		"approver_user": None,
	}
