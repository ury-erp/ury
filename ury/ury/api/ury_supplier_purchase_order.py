# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Draft Purchase Orders from Purchase Material Requests, grouped by default supplier.

Entry points

    enqueue_supplier_purchase_orders(sales_plan)       # after Purchase MR generation, never raises
    generate_supplier_purchase_orders(sales_plan)      # whitelisted manual endpoint
    run_supplier_purchase_order_job(sales_plan, ...)   # background job body
    generate_supplier_purchase_orders_now(sales_plan)  # Sales Plan synchronous path
    create_draft_purchase_orders_for_material_requests(mr_names, supplier_overrides, context)  # reusable core
    enqueue_draft_purchase_orders_for_material_requests(mr_names, supplier_overrides, job_key)

## Scope

One draft Purchase Order per (Material Request, supplier, currency, schedule date).
Department Material Requests are never merged (D1). POs are inserted, never submitted (D5).

## Pending quantity

    pending_stock = stock_qty - max(ordered_qty, received_qty) - draft PO stock_qty
    pending_qty   = pending_stock / conversion_factor

Draft PO quantity is derived from linked Purchase Order Item rows with docstatus 0, so a
re-run creates nothing new and a deleted draft frees its quantity again.

## Supplier eligibility

A supplier is blocked when disabled, or on hold for All / Invoices / no hold type with a
release date that has not passed. A Material Request with any blocked pending row is
skipped as a whole (D6).
"""

import frappe
from frappe import _
from frappe.query_builder import Order
from frappe.query_builder.functions import Sum
from frappe.utils import escape_html, flt, get_link_to_form, getdate, nowdate

from erpnext.accounts.party import get_party_account_currency

try:
	from erpnext.stock.doctype.material_request.mapper import (
		get_default_supplier_for_item,
		make_purchase_order,
	)
except ImportError:  # ERPNext 16
	from erpnext.stock.doctype.material_request.material_request import (
		get_default_supplier_for_item,
		make_purchase_order,
	)

JOB_METHOD = "ury.ury.api.ury_supplier_purchase_order.run_supplier_purchase_order_job"
JOB_ID_PREFIX = "ury_supplier_po::"
MR_JOB_METHOD = "ury.ury.api.ury_supplier_purchase_order.run_material_request_purchase_order_job"
MR_JOB_ID_PREFIX = "ury_supplier_po_mr::"
SAVEPOINT_NAME = "ury_supplier_po"
QTY_PRECISION = 6
COMMENT_PREFIX = "URY Supplier Purchase Orders:"
BLOCKING_HOLD_TYPES = ("All", "Invoices", "", None)

REASON_NO_DEFAULT_SUPPLIER = "no_default_supplier"
REASON_SUPPLIER_DISABLED = "supplier_disabled"
REASON_SUPPLIER_ON_HOLD = "supplier_on_hold"
REASON_SUPPLIER_NOT_FOUND = "supplier_not_found"
REASON_PO_CREATION_FAILED = "purchase_order_creation_failed"

EXCEPTION_NO_PO_PERMISSION = "no_purchase_order_permission"


def enqueue_supplier_purchase_orders(sales_plan):
	"""Queue the PO job for ``sales_plan``. Deduplicated on ``job_id``. Never raises."""
	try:
		frappe.enqueue(
			JOB_METHOD,
			queue="default",
			job_id=f"{JOB_ID_PREFIX}{sales_plan}",
			deduplicate=True,
			enqueue_after_commit=True,
			sales_plan=sales_plan,
			triggered_by=frappe.session.user,
		)
	except Exception:
		frappe.log_error(
			title="URY supplier Purchase Order enqueue failed", message=frappe.get_traceback()
		)
		return False
	return True


@frappe.whitelist(methods=["POST"])
def generate_supplier_purchase_orders(sales_plan):
	"""Manual trigger. Runs regardless of the auto-generation setting."""
	frappe.has_permission("URY Sales Plan", "read", sales_plan, throw=True)
	return {"queued": enqueue_supplier_purchase_orders(sales_plan)}


def run_supplier_purchase_order_job(sales_plan, triggered_by=None):
	result = generate_supplier_purchase_orders_now(sales_plan)
	_report(sales_plan, result, triggered_by)
	return result


def generate_supplier_purchase_orders_now(sales_plan):
	"""Sales Plan path: select the plan's source Purchase MRs, then run the shared core."""
	if not frappe.has_permission("Purchase Order", "create"):
		return create_draft_purchase_orders_for_material_requests([], context={"sales_plan": sales_plan})

	try:
		material_request_names = _source_material_request_names(sales_plan)
	except Exception as exc:
		frappe.log_error(title="URY supplier Purchase Order source query failed", message=frappe.get_traceback())
		result = _empty_result(sales_plan)
		result["exceptions"].append({"type": type(exc).__name__, "message": str(exc)})
		return result

	return create_draft_purchase_orders_for_material_requests(
		material_request_names, context={"sales_plan": sales_plan}
	)


def enqueue_draft_purchase_orders_for_material_requests(
	mr_names, supplier_overrides=None, job_key=None, context=None
):
	"""Queue the PO core for explicit Material Requests. Deduplicated on ``job_id``. Never raises."""
	mr_names = list(mr_names or [])
	job_key = job_key or ",".join(sorted(mr_names))
	try:
		frappe.enqueue(
			MR_JOB_METHOD,
			queue="default",
			job_id=f"{MR_JOB_ID_PREFIX}{job_key}",
			deduplicate=True,
			enqueue_after_commit=True,
			mr_names=mr_names,
			supplier_overrides=dict(supplier_overrides or {}),
			context=context,
			triggered_by=frappe.session.user,
		)
	except Exception:
		frappe.log_error(
			title="URY supplier Purchase Order enqueue failed", message=frappe.get_traceback()
		)
		return False
	return True


def run_material_request_purchase_order_job(
	mr_names, supplier_overrides=None, context=None, triggered_by=None
):
	"""Background job body for ``enqueue_draft_purchase_orders_for_material_requests``."""
	result = create_draft_purchase_orders_for_material_requests(mr_names, supplier_overrides, context)
	_report(
		(context or {}).get("sales_plan"),
		result,
		triggered_by,
		material_request=(context or {}).get("material_request"),
	)
	return result


def create_draft_purchase_orders_for_material_requests(mr_names, supplier_overrides=None, context=None):
	"""Create draft POs for submitted Purchase Material Requests.

	``supplier_overrides`` is ``{material_request_item_name: supplier}``; it replaces the default
	supplier for that row and is checked with ``supplier_block_reason`` like any other supplier.
	``context`` labels the result (``{"sales_plan": name}`` for the Sales Plan path).
	"""
	context = context or {}
	result = _empty_result(context.get("sales_plan"))

	if not frappe.has_permission("Purchase Order", "create"):
		result["exceptions"].append(
			{
				"type": EXCEPTION_NO_PO_PERMISSION,
				"message": _(
					"No Purchase Orders were created: you do not have permission to create Purchase Orders. "
					"A user with Purchase Order create permission must run Generate Supplier POs for this Sales Plan."
				),
			}
		)
		return result

	ctx = {
		"supplier": {},
		"default_supplier": {},
		"currency": {},
		"today": getdate(nowdate()),
		"overrides": dict(supplier_overrides or {}),
	}
	for mr_name in mr_names or []:
		try:
			outcome = _process_material_request(mr_name, ctx)
		except Exception as exc:
			frappe.log_error(title="URY supplier Purchase Order run failed", message=frappe.get_traceback())
			result["exceptions"].append({"type": type(exc).__name__, "message": str(exc)})
			continue

		result["purchase_orders"].extend(outcome["purchase_orders"])
		result["failures"].extend(outcome["failures"])
		if outcome["blocked"]:
			result["blocked"].append(outcome["blocked"])

	return result


def _empty_result(sales_plan):
	return {
		"sales_plan": sales_plan,
		"purchase_orders": [],
		"blocked": [],
		"failures": [],
		"exceptions": [],
	}


def _source_material_request_names(sales_plan):
	"""Submitted, non-stopped Purchase MRs with at least one row on a live plan of the Sales Plan."""
	# Lazy import: ury_sales_plan_production_plan imports this app's production plan modules.
	from ury.ury.api.ury_sales_plan_production_plan import get_live_production_plans

	plan_names = [plan.name for plan in get_live_production_plans(sales_plan)]
	if not plan_names:
		return []

	MaterialRequest = frappe.qb.DocType("Material Request")
	MaterialRequestItem = frappe.qb.DocType("Material Request Item")

	return (
		frappe.qb.from_(MaterialRequest)
		.inner_join(MaterialRequestItem)
		.on(MaterialRequestItem.parent == MaterialRequest.name)
		.select(MaterialRequest.name)
		.distinct()
		.where(MaterialRequest.material_request_type == "Purchase")
		.where(MaterialRequest.docstatus == 1)
		.where(MaterialRequest.status != "Stopped")
		.where(MaterialRequestItem.production_plan.isin(plan_names))
		.orderby(MaterialRequest.name)
	).run(pluck=True)


def _process_material_request(mr_name, ctx):
	outcome = {"purchase_orders": [], "failures": [], "blocked": None}

	_lock_material_request(mr_name)
	mr = _load_material_request(mr_name)

	pending = _pending_rows(mr)
	if not pending:
		return outcome

	resolved, blocked_items = _resolve_suppliers(mr, pending, ctx)
	if blocked_items:
		outcome["blocked"] = {"material_request": mr.name, "items": blocked_items}
		return outcome

	for group in _group_rows(mr, resolved, ctx):
		row_names = [row.name for row, _pending_qty in group["rows"]]
		requested_qty = {row.name: pending_qty for row, pending_qty in group["rows"]}

		frappe.db.savepoint(SAVEPOINT_NAME)
		try:
			po = _create_draft_purchase_order(
				mr.name, group["supplier"], row_names, requested_qty, group["schedule_date"]
			)
		except Exception as exc:
			frappe.db.rollback(save_point=SAVEPOINT_NAME)
			frappe.log_error(title="URY supplier Purchase Order generation failed", message=frappe.get_traceback())
			outcome["failures"].append(
				{
					"material_request": mr.name,
					"supplier": group["supplier"],
					"items": [
						_item_entry(row, group["supplier"], REASON_PO_CREATION_FAILED, str(exc))
						for row, _pending_qty in group["rows"]
					],
					"message": str(exc),
				}
			)
			continue

		outcome["purchase_orders"].append(
			{
				"purchase_order": po.name,
				"supplier": group["supplier"],
				"material_request": mr.name,
				"items": len(row_names),
			}
		)

	return outcome


def _lock_material_request(mr_name):
	frappe.db.get_value("Material Request", mr_name, "name", for_update=True)


def _load_material_request(mr_name):
	return frappe.get_doc("Material Request", mr_name)


def _pending_rows(mr):
	"""``[(row, pending_qty)]`` for rows that still need a PO, in MR row order."""
	draft_qty_by_row = _draft_po_stock_qty_by_row([row.name for row in mr.items])

	pending = []
	for row in mr.items:
		pending_qty = pending_qty_for_row(row, draft_qty_by_row.get(row.name, 0))
		if pending_qty > 0:
			pending.append((row, pending_qty))
	return pending


def pending_qty_for_row(row, draft_po_stock_qty=0.0):
	"""Pending quantity in the MR row's UOM. Zero or less means nothing is pending."""
	pending_stock = (
		flt(row.stock_qty)
		- max(flt(row.ordered_qty), flt(row.received_qty))
		- flt(draft_po_stock_qty)
	)
	pending_qty = flt(pending_stock / (flt(row.conversion_factor) or 1), QTY_PRECISION)
	return pending_qty if pending_qty > 0 else 0.0


def _draft_po_stock_qty_by_row(row_names):
	"""Sum of ``stock_qty`` on draft Purchase Order rows, keyed by Material Request Item name."""
	if not row_names:
		return {}

	PurchaseOrder = frappe.qb.DocType("Purchase Order")
	PurchaseOrderItem = frappe.qb.DocType("Purchase Order Item")

	rows = (
		frappe.qb.from_(PurchaseOrderItem)
		.inner_join(PurchaseOrder)
		.on(PurchaseOrder.name == PurchaseOrderItem.parent)
		.select(PurchaseOrderItem.material_request_item, Sum(PurchaseOrderItem.stock_qty).as_("qty"))
		.where(PurchaseOrder.docstatus == 0)
		.where(PurchaseOrderItem.material_request_item.isin(row_names))
		.groupby(PurchaseOrderItem.material_request_item)
	).run(as_dict=True)

	return {row.material_request_item: flt(row.qty) for row in rows}


def _resolve_suppliers(mr, pending, ctx):
	"""Return ``(resolved, blocked_items)``.

	``resolved`` is ``[(row, pending_qty, supplier)]``. ``blocked_items`` lists every pending row
	without an eligible supplier. Any blocked row blocks the whole Material Request (D6).
	"""
	resolved = []
	blocked_items = []
	for row, pending_qty in pending:
		supplier = ctx.get("overrides", {}).get(row.name) or _default_supplier(row.item_code, mr.company, ctx)
		if not supplier:
			blocked_items.append(
				_item_entry(
					row,
					None,
					REASON_NO_DEFAULT_SUPPLIER,
					_(
						"Item {0} has no default supplier for company {1} (checked Item Defaults, Item Group defaults and Brand defaults)."
					).format(row.item_code, mr.company),
				)
			)
			continue

		reason = supplier_block_reason(_supplier_info(supplier, ctx), ctx["today"])
		if reason:
			blocked_items.append(_item_entry(row, supplier, reason, _block_message(reason, supplier)))
			continue

		resolved.append((row, pending_qty, supplier))

	return resolved, blocked_items


def _default_supplier(item_code, company, ctx):
	key = (item_code, company)
	cache = ctx["default_supplier"]
	if key not in cache:
		cache[key] = get_default_supplier_for_item(item_code, company)
	return cache[key]


def _supplier_info(supplier, ctx):
	cache = ctx["supplier"]
	if supplier not in cache:
		cache[supplier] = frappe.db.get_value(
			"Supplier",
			supplier,
			["disabled", "on_hold", "hold_type", "release_date"],
			as_dict=True,
		)
	return cache[supplier]


def supplier_block_reason(info, today=None):
	"""Reason a supplier cannot receive POs, or ``None`` when eligible (D4)."""
	if not info:
		return REASON_SUPPLIER_NOT_FOUND
	if info.disabled:
		return REASON_SUPPLIER_DISABLED

	today = getdate(today or nowdate())
	release_passed = bool(info.release_date) and getdate(info.release_date) <= today
	if info.on_hold and info.hold_type in BLOCKING_HOLD_TYPES and not release_passed:
		return REASON_SUPPLIER_ON_HOLD

	return None


def _block_message(reason, supplier):
	if reason == REASON_SUPPLIER_DISABLED:
		return _("Supplier {0} is disabled.").format(supplier)
	if reason == REASON_SUPPLIER_ON_HOLD:
		return _("Supplier {0} is on hold.").format(supplier)
	return _("Supplier {0} does not exist.").format(supplier)


def _group_rows(mr, resolved, ctx):
	"""Group resolved rows by (supplier, currency, schedule date) (D1)."""
	groups = {}
	for row, pending_qty, supplier in resolved:
		currency = _party_currency(supplier, mr.company, ctx)
		schedule_date = schedule_date_for_row(row.schedule_date, ctx["today"])
		key = group_key(supplier, currency, schedule_date)
		group = groups.setdefault(
			key, {"supplier": supplier, "schedule_date": schedule_date, "rows": []}
		)
		group["rows"].append((row, pending_qty))
	return list(groups.values())


def _party_currency(supplier, company, ctx):
	key = (supplier, company)
	cache = ctx["currency"]
	if key not in cache:
		cache[key] = get_party_account_currency("Supplier", supplier, company)
	return cache[key]


def schedule_date_for_row(row_schedule_date, today):
	"""Row schedule date, never earlier than ``today``. Empty means ``today``."""
	today = getdate(today)
	if not row_schedule_date:
		return today
	return max(getdate(row_schedule_date), today)


def group_key(supplier, currency, schedule_date):
	return (supplier, currency, getdate(schedule_date))


def _create_draft_purchase_order(mr_name, supplier, row_names, requested_qty, schedule_date):
	"""Map the selected MR rows to one draft PO (insert only, D5). Permissions are not bypassed (D3)."""
	po = make_purchase_order(
		mr_name,
		args={
			"supplier": supplier,
			"filtered_children": list(row_names),
			"requested_qty": dict(requested_qty),
		},
	)

	# Past and empty dates collapse to the group's schedule date, which matches the grouping key.
	for item in po.items:
		item.schedule_date = schedule_date
	if not po.schedule_date:
		po.schedule_date = min(item.schedule_date for item in po.items)

	po.insert()
	return po


def _item_entry(row, supplier, reason, message):
	return {
		"material_request_item": row.name,
		"item_code": row.item_code,
		"supplier": supplier,
		"reason": reason,
		"message": message,
	}


def _report(sales_plan, result, triggered_by, material_request=None):
	"""Notify the triggering user and comment on affected Material Requests. Never raises."""
	try:
		if triggered_by and _has_activity(result):
			if material_request:
				_notify_user(sales_plan, result, triggered_by, material_request=material_request)
			else:
				_notify_user(sales_plan, result, triggered_by)
	except Exception:
		frappe.log_error(title="URY supplier Purchase Order notification failed", message=frappe.get_traceback())

	for mr_name, lines in _comment_lines_by_material_request(result).items():
		try:
			_add_comment_once(mr_name, _comment_text(lines))
		except Exception:
			frappe.log_error(title="URY supplier Purchase Order comment failed", message=frappe.get_traceback())


def _has_activity(result):
	return bool(
		result["purchase_orders"] or result["blocked"] or result["failures"] or result["exceptions"]
	)


def _notify_user(sales_plan, result, triggered_by, material_request=None):
	if sales_plan:
		subject = _("Supplier Purchase Orders for {0}: {1} created, {2} Material Requests blocked").format(
			sales_plan, len(result["purchase_orders"]), len(result["blocked"])
		)
	else:
		subject = _("Supplier Purchase Orders: {0} created, {1} Material Requests blocked").format(
			len(result["purchase_orders"]), len(result["blocked"])
		)
	html = _notification_html(result)

	log = {
		"doctype": "Notification Log",
		"subject": subject,
		"for_user": triggered_by,
		"type": "Alert",
		"email_content": html,
	}
	if sales_plan:
		log.update(document_type="URY Sales Plan", document_name=sales_plan)
	elif material_request:
		log.update(document_type="Material Request", document_name=material_request)
	frappe.get_doc(log).insert(ignore_permissions=True)

	frappe.publish_realtime("msgprint", html, user=triggered_by)


def _notification_html(result):
	parts = []

	for exc in result["exceptions"]:
		parts.append(f"<p>{escape_html(str(exc['message']))}</p>")

	if result["purchase_orders"]:
		parts.append(f"<p>{_('Purchase Orders created as Draft:')}</p><ul>")
		for po in result["purchase_orders"]:
			parts.append(
				"<li>"
				f"{get_link_to_form('Purchase Order', po['purchase_order'])} "
				f"({escape_html(po['supplier'])}, {po['items']} items, from "
				f"{get_link_to_form('Material Request', po['material_request'])})"
				"</li>"
			)
		parts.append("</ul>")

	for blocked in result["blocked"]:
		parts.append(
			f"<p>{_('Blocked Material Request')} {get_link_to_form('Material Request', blocked['material_request'])}:</p><ul>"
		)
		for item in blocked["items"]:
			parts.append(f"<li>{escape_html(item['item_code'])}: {escape_html(item['message'])}</li>")
		parts.append("</ul>")

	for failure in result["failures"]:
		parts.append(
			f"<p>{_('Purchase Order not created from Material Request')} "
			f"{get_link_to_form('Material Request', failure['material_request'])} "
			f"({escape_html(failure['supplier'])}): {escape_html(failure['message'])}</p>"
		)

	return "".join(parts)


def _comment_lines_by_material_request(result):
	lines_by_mr = {}
	for blocked in result["blocked"]:
		lines = lines_by_mr.setdefault(blocked["material_request"], [])
		lines.extend(f"{item['item_code']}: {item['message']}" for item in blocked["items"])
	for failure in result["failures"]:
		lines = lines_by_mr.setdefault(failure["material_request"], [])
		lines.extend(f"{item['item_code']}: {item['message']}" for item in failure["items"])
	return lines_by_mr


def _comment_text(lines):
	return COMMENT_PREFIX + "<br>" + "<br>".join(escape_html(line) for line in lines)


def _add_comment_once(mr_name, text):
	"""Add the comment unless the latest URY supplier comment on the MR has the same text."""
	if _latest_supplier_comment(mr_name) == text:
		return False
	frappe.get_doc("Material Request", mr_name).add_comment("Comment", text)
	return True


def _latest_supplier_comment(mr_name):
	Comment = frappe.qb.DocType("Comment")
	rows = (
		frappe.qb.from_(Comment)
		.select(Comment.content)
		.where(Comment.comment_type == "Comment")
		.where(Comment.reference_doctype == "Material Request")
		.where(Comment.reference_name == mr_name)
		.where(Comment.content.like(f"{COMMENT_PREFIX}%"))
		.orderby(Comment.creation, order=Order.desc)
		.limit(1)
	).run(as_dict=True)
	return rows[0].content if rows else None
