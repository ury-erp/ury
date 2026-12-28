"""Start Batch / Receive Batch: the real stock-posting trigger for pre-produced items.

sa-arch-item1-manufacturing (see
tracks/sa-architecture-closure/item1-pre-produced-manufacturing-plan.md).

Before this module, `ury_batch_work_order_adapter.py` only produced a
read-only, never-persisted draft dict for what a batch Work Order *would*
look like -- nothing in the repo ever actually posted stock for a
pre-produced batch. This module is the first thing that does: a manual,
kitchen-triggered whitelisted action (not automatic off a Sales Plan
approval -- see the plan doc's "3.2 Trigger point" section for why) that
posts a real, submitted `Stock Entry` for one `URY Item Production
Configuration` row.

Two branches, selected by the config row's `sourcing_mode`:

- IN_HOUSE (`start_batch`): resolves the item's active BOM (reusing
  `ury_batch_work_order_adapter._resolve_active_bom`), creates and submits a
  real ERPNext `Work Order` for that BOM/item/qty, then generates the
  `Manufacture` Stock Entry through ERPNext's own
  `erpnext.manufacturing.doctype.work_order.work_order.make_stock_entry` --
  raw-material components as `s_warehouse` rows sourced from the production
  unit/department warehouse, the finished item as a `t_warehouse` row
  landing in the config's *department warehouse* (D13: the Department
  Warehouse is the PRE_PRODUCED stock authority -- `direct_retail_warehouse`
  is for DIRECT_RETAIL goods only and is no longer read here). This is the
  same warehouse `ury_production_context.resolve_production_context` and
  `ury_availability._fill_pre_produced` already treat as the PRE_PRODUCED
  finished-goods location, so this batch path and the Production Plan path
  land finished goods in the same place instead of splitting stock across
  two warehouses. As of Track-Item N3, this is no longer a hand-built
  entry: the generated Stock Entry always carries a `work_order` link, and
  `ury_manufacture_enforcement.validate_manufacture_requires_work_order`
  (a `Stock Entry.validate` hook) rejects any *other* Manufacture Stock
  Entry for a PRE_PRODUCED/IN_HOUSE item that lacks one. This deliberately
  diverges from `ury_fulfilment_posting_service._submit_stock_entry`/
  `_stock_entry_items`'s MADE_TO_ORDER pattern (still a hand-built entry --
  see that module's docstring for why -- and explicitly out of scope for
  this migration/enforcement).
- EXTERNAL_RECEIPT (`receive_batch`): no BOM, no component consumption. A
  plain `Material Receipt` Stock Entry receives the finished item directly
  into the config's `external_receiving_warehouse`.

Authorization and locking conventions are copied from
`ury_fulfilment_posting_service.py`:

- `_authorize_batch_action` mirrors `_authorize_posting` (role check against
  a fixed set, Administrator bypass, plus a `frappe.has_permission` read
  check on the config row being acted on).
- The `URY Item Production Configuration` row is locked `FOR UPDATE` for the
  duration of the request (`_lock_config`), so two concurrent "Start Batch"
  clicks for the *same config row* (e.g. a double-tap on a kitchen tablet)
  serialize instead of racing -- the second call observes the first
  request's effects (if any) once it acquires the lock.
- Every call carries a client-supplied `idempotency_key` (for example a UUID
  generated once per tap and resent on retry). The row lock only queues calls
  that overlap; the key is what recognises a later repeat.
  `_find_existing_stock_entry` performs the same indexed, `FOR UPDATE`
  exact-match dedupe lookup `ury_fulfilment_posting_service.py` uses (the
  `custom_ury_batch_request` field: an indexed equality lookup, never a
  leading-wildcard LIKE scan) and replays the existing Stock Entry instead of
  posting a second one. A key sent again for another configuration or quantity
  is refused. A cancelled Stock Entry does not count, so its key can be used
  again.
"""

from __future__ import annotations

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.manufacturing.doctype.work_order.work_order import make_stock_entry as _wo_make_stock_entry

from ury.ury.api.ury_batch_service import get_produced_batches, validate_batch_config
from ury.ury.api.ury_batch_work_order_adapter import _resolve_active_bom
from ury.ury.api.ury_fulfilment_posting_service import _service_mutation


CONFIG_DOCTYPE = "URY Item Production Configuration"

PRE_PRODUCED = "PRE_PRODUCED"
IN_HOUSE = "IN_HOUSE"
EXTERNAL_RECEIPT = "EXTERNAL_RECEIPT"

BATCH_ROLES = {"System Manager", "Stock Manager", "Production Manager", "Chef"}


class BatchManufactureError(frappe.ValidationError):
	def __init__(self, reason_code, message=None):
		self.reason_code = reason_code
		super().__init__(message or reason_code)


def _authorize_batch_action(actor, config_name):
	if actor == "Administrator":
		return
	roles = set(frappe.get_roles(actor))
	if not roles.intersection(BATCH_ROLES):
		raise frappe.PermissionError(_("You are not permitted to start or receive a production batch"))
	if not frappe.has_permission(CONFIG_DOCTYPE, "read", config_name, user=actor):
		raise frappe.PermissionError(_("You are not permitted to act on this production configuration"))


def _lock_config(config_name):
	"""Row-lock one `URY Item Production Configuration` for the request.

	Serializes concurrent Start Batch/Receive Batch calls for the *same*
	config row (e.g. a double-tap) against each other, same `FOR UPDATE`
	convention `ury_fulfilment_posting_service._lock_intent` uses.
	"""
	rows = frappe.db.sql(
		f"""
		SELECT name, active, item, branch, department, production_unit,
		       production_policy, sourcing_mode, direct_retail_warehouse,
		       external_receiving_warehouse
		FROM `tab{CONFIG_DOCTYPE}`
		WHERE name = %(name)s
		FOR UPDATE
		""",
		{"name": config_name},
		as_dict=True,
	)
	if not rows:
		raise BatchManufactureError(
			"CONFIGURATION_NOT_FOUND", _("Production configuration {0} not found").format(config_name)
		)
	return rows[0]


def _resolve_company(branch):
	company = frappe.db.get_value("Branch", branch, "company")
	if not company:
		raise BatchManufactureError(
			"COMPANY_NOT_RESOLVED", _("Could not resolve a company for branch {0}").format(branch)
		)
	return company


def _resolve_source_warehouse(config_row):
	"""Same resolution order as `ury_production_context.resolve_production_context`
	uses for MADE_TO_ORDER: production unit warehouse, falling back to the
	department warehouse."""
	warehouse = None
	if config_row.get("production_unit"):
		warehouse = frappe.db.get_value("URY Production Unit", config_row["production_unit"], "warehouse")
	if not warehouse and config_row.get("department"):
		warehouse = frappe.db.get_value("URY Production Department", config_row["department"], "department_warehouse")
	if not warehouse:
		raise BatchManufactureError(
			"SOURCE_WAREHOUSE_NOT_CONFIGURED",
			_("Production configuration {0} has no production unit/department warehouse configured").format(
				config_row["name"]
			),
		)
	return warehouse


def _resolve_target_warehouse(config_row):
	"""Finished-goods warehouse for a PRE_PRODUCED batch (D13).

	The Department Warehouse is the PRE_PRODUCED stock authority --
	`direct_retail_warehouse` is for DIRECT_RETAIL goods only (bought in,
	not prepared). Resolving to the department warehouse here, the same
	warehouse `ury_production_context.resolve_production_context` resolves
	for PRE_PRODUCED and the Production Plan path already uses, keeps this
	batch path and the Production Plan path agreeing on where pre-produced
	stock lives -- otherwise a site running both paths would split its
	pre-produced stock across two warehouses and POS would read only one.
	"""
	warehouse = None
	if config_row.get("department"):
		warehouse = frappe.db.get_value(
			"URY Production Department", config_row["department"], "department_warehouse"
		)
	if not warehouse:
		raise BatchManufactureError(
			"TARGET_WAREHOUSE_NOT_CONFIGURED",
			_("Production configuration {0} has no department warehouse configured").format(
				config_row["name"]
			),
		)
	return warehouse


def _find_existing_stock_entry(idempotency_key):
	"""Locking, indexed dedupe lookup keyed on `custom_ury_batch_request`,
	same rationale/shape as
	`ury_fulfilment_posting_service._find_existing_stock_entry`."""
	if not idempotency_key:
		return None
	rows = frappe.db.sql(
		"""
		SELECT name
		FROM `tabStock Entry`
		WHERE docstatus = 1 AND custom_ury_batch_request = %(key)s
		ORDER BY creation DESC
		LIMIT 1
		FOR UPDATE
		""",
		{"key": idempotency_key},
		as_dict=True,
	)
	return rows[0].get("name") if rows else None


def _require_idempotency_key(idempotency_key):
	max_length = 140  # `custom_ury_batch_request` is a Data field
	if not isinstance(idempotency_key, str) or not 0 < len(idempotency_key.strip()) <= max_length:
		raise BatchManufactureError(
			"IDEMPOTENCY_KEY_REQUIRED",
			_("Send idempotency_key, a text of up to {0} characters that is new for each batch").format(max_length),
		)


def _batch_remarks(stock_entry_type, config_name):
	return "URY Batch {0}: {1}".format(stock_entry_type, config_name)


def _received_rows(stock_entry, item_code):
	return frappe.get_all(
		"Stock Entry Detail",
		filters={"parent": stock_entry, "item_code": item_code, "t_warehouse": ["is", "set"]},
		fields=["qty", "basic_rate"],
	)


def _check_replay_matches(stock_entry, *, stock_entry_type, config_name, item_code, qty, rate=None):
	"""Refuse a key that was used for another request, instead of answering
	as if this one had been posted."""
	remarks = frappe.db.get_value("Stock Entry", stock_entry, "remarks") or ""
	rows = _received_rows(stock_entry, item_code)
	posted_qty = sum(flt(row.qty) for row in rows)
	same_rate = rate is None or all(flt(row.basic_rate, 6) == flt(rate, 6) for row in rows)
	same_batch = remarks.split(" (BOM ")[0] == _batch_remarks(stock_entry_type, config_name)
	if not same_batch or not same_rate or flt(posted_qty, 6) != flt(qty, 6):
		raise BatchManufactureError(
			"IDEMPOTENCY_KEY_REUSED",
			_("This idempotency_key was already used for Stock Entry {0}, a different batch").format(stock_entry),
		)


def _create_and_submit_work_order(*, item_code, bom_no, qty, company, source_warehouse, target_warehouse):
	"""Create and submit a real ERPNext Work Order for the resolved BOM/item/
	qty, so `start_batch`'s Manufacture Stock Entry can be generated through
	ERPNext's own `work_order.make_stock_entry` instead of a hand-built dict.

	`skip_transfer=1` matches the previous hand-built-entry behaviour: raw
	material consumption and finished-item receipt happen in a single
	Manufacture Stock Entry (no separate Material Transfer for Manufacture
	step), same as `_in_house_stock_entry_items` used to build directly.
	"""
	wo = frappe.get_doc(
		{
			"doctype": "Work Order",
			"production_item": item_code,
			"bom_no": bom_no,
			"qty": flt(qty),
			"company": company,
			"wip_warehouse": source_warehouse,
			"fg_warehouse": target_warehouse,
			"skip_transfer": 1,
		}
	)
	with _service_mutation():
		wo.insert(ignore_permissions=False)
		wo.submit()
	return wo


def _work_order_stock_entry_doc(*, work_order_name, qty, source_warehouse, target_warehouse):
	"""Build the (unsaved) Manufacture Stock Entry for `work_order_name` via
	ERPNext's own `work_order.make_stock_entry`, then pin its item rows onto
	the same source/target warehouses `start_batch` has always used (the
	production unit/department warehouse in, `direct_retail_warehouse` out) --
	`make_stock_entry` defaults to the Work Order's own `wip_warehouse`/
	`fg_warehouse`, which we already set to the same values, but rows are
	repointed explicitly here in case ERPNext ever changes that default.

	`work_order.make_stock_entry` ends with `return stock_entry.as_dict()` --
	a plain `frappe._dict`, not a bound Document -- so it must be wrapped with
	`frappe.get_doc()` before any `.items` iteration, attribute assignment, or
	`.insert()`/`.submit()` call treats it as one."""
	stock_entry_dict = _wo_make_stock_entry(work_order_name, purpose="Manufacture", qty=flt(qty))
	doc = frappe.get_doc(stock_entry_dict)
	for item_row in doc.items:
		if item_row.get("is_finished_item"):
			item_row.t_warehouse = target_warehouse
			item_row.s_warehouse = None
		else:
			item_row.s_warehouse = source_warehouse
			item_row.t_warehouse = None
	return doc


def _submit_work_order_stock_entry(*, doc, config_name, idempotency_key, extra_remarks=None):
	existing = _find_existing_stock_entry(idempotency_key)
	if existing:
		# Reached only when another request took the key after `start_batch`
		# looked for it; raising also undoes this request's Work Order.
		finished = next(row for row in doc.items if row.get("is_finished_item"))
		_check_replay_matches(
			existing,
			stock_entry_type="Manufacture",
			config_name=config_name,
			item_code=finished.item_code,
			qty=finished.qty,
		)
		return existing, True

	remarks = _batch_remarks("Manufacture", config_name)
	if extra_remarks:
		remarks = "{0} ({1})".format(remarks, extra_remarks)
	doc.remarks = remarks
	doc.custom_ury_batch_request = idempotency_key

	with _service_mutation():
		doc.insert(ignore_permissions=False)
		doc.submit()
	return doc.name, False


def _submit_stock_entry(*, company, stock_entry_type, items, config_name, idempotency_key, extra_remarks=None):
	existing = _find_existing_stock_entry(idempotency_key)
	if existing:
		_check_replay_matches(
			existing,
			stock_entry_type=stock_entry_type,
			config_name=config_name,
			item_code=items[0]["item_code"],
			qty=items[0]["qty"],
			rate=items[0].get("basic_rate"),
		)
		return existing, True

	remarks = _batch_remarks(stock_entry_type, config_name)
	if extra_remarks:
		remarks = "{0} ({1})".format(remarks, extra_remarks)

	doc = frappe.get_doc(
		{
			"doctype": "Stock Entry",
			"company": company,
			"stock_entry_type": stock_entry_type,
			"purpose": stock_entry_type,
			"items": items,
			"remarks": remarks,
			"custom_ury_batch_request": idempotency_key,
		}
	)
	with _service_mutation():
		doc.insert(ignore_permissions=False)
		doc.submit()
	return doc.name, False


def _load_and_validate_config(config_name, expected_sourcing_mode):
	# Always the signed-in user: both callers are whitelisted, so a user name
	# passed in by the request cannot be trusted for the permission check.
	_authorize_batch_action(frappe.session.user, config_name)

	config_row = _lock_config(config_name)

	if not config_row.get("active"):
		raise BatchManufactureError(
			"CONFIGURATION_INACTIVE", _("Production configuration {0} is not active").format(config_name)
		)

	policy = (config_row.get("production_policy") or "").upper()
	if policy != PRE_PRODUCED:
		raise BatchManufactureError(
			"NOT_PRE_PRODUCED",
			_("Production configuration {0} has policy {1}; batch posting only applies to PRE_PRODUCED").format(
				config_name, policy or "UNSET"
			),
		)

	sourcing_mode = (config_row.get("sourcing_mode") or IN_HOUSE).upper()
	if sourcing_mode != expected_sourcing_mode:
		raise BatchManufactureError(
			"SOURCING_MODE_MISMATCH",
			_("Production configuration {0} has sourcing_mode {1}; expected {2}").format(
				config_name, sourcing_mode, expected_sourcing_mode
			),
		)

	return config_row


@frappe.whitelist()
def start_batch(production_configuration, qty, idempotency_key=None):
	"""IN_HOUSE path: post a real BOM-based Manufacture Stock Entry, backed by
	a real, submitted ERPNext Work Order.

	Raw-material components are issued from the production unit/department
	warehouse; the finished pre-produced item is received into the config's
	department warehouse (D13 -- the same warehouse availability reads FG
	stock from, and the same warehouse the Production Plan path receives
	into). Fails closed if `sourcing_mode` is not IN_HOUSE, if the
	configuration is inactive, or if no active BOM/source/target warehouse
	can be resolved.

	A Work Order is created and submitted for the resolved BOM/item/qty, and
	the Manufacture Stock Entry is generated through ERPNext's own
	`work_order.make_stock_entry` (never hand-built), so the resulting entry
	always carries a `work_order` link -- see
	`ury_manufacture_enforcement.validate_manufacture_requires_work_order`,
	which now rejects any Manufacture Stock Entry for a PRE_PRODUCED/IN_HOUSE
	item that is *not* linked to a Work Order.

	On an idempotent replay (same `idempotency_key` as an already-submitted
	Stock Entry), no new Work Order is created -- the existing Stock Entry
	name is returned directly, same as before this migration.
	"""
	qty = flt(qty)
	if qty <= 0:
		raise BatchManufactureError("INVALID_QTY", _("Quantity must be greater than zero"))
	_require_idempotency_key(idempotency_key)

	config_row = _load_and_validate_config(production_configuration, IN_HOUSE)

	item_code = config_row["item"]
	# Batch-tracked items get their ERPNext Batch from the Manufacture entry's
	# finished row at submit; refuse a configuration that cannot produce one.
	validate_batch_config(item_code)
	company = _resolve_company(config_row["branch"])
	source_warehouse = _resolve_source_warehouse(config_row)
	target_warehouse = _resolve_target_warehouse(config_row)

	# Reuses the same active-BOM resolution contract as
	# ury_batch_work_order_adapter._resolve_active_bom / ury_bom_compiler --
	# fails closed (frappe.throw) if no active BOM exists for this item/company.
	bom_no = _resolve_active_bom(item_code, company)

	existing = _find_existing_stock_entry(idempotency_key)
	if existing:
		_check_replay_matches(
			existing,
			stock_entry_type="Manufacture",
			config_name=production_configuration,
			item_code=item_code,
			qty=qty,
		)
		return {
			"stock_entry": existing,
			"idempotent_replay": True,
			"item_code": item_code,
			"qty": qty,
			"bom": bom_no,
			"batches": get_produced_batches(existing, item_code),
			"source_warehouse": source_warehouse,
			"target_warehouse": target_warehouse,
		}

	work_order = _create_and_submit_work_order(
		item_code=item_code,
		bom_no=bom_no,
		qty=qty,
		company=company,
		source_warehouse=source_warehouse,
		target_warehouse=target_warehouse,
	)

	stock_entry_doc = _work_order_stock_entry_doc(
		work_order_name=work_order.name,
		qty=qty,
		source_warehouse=source_warehouse,
		target_warehouse=target_warehouse,
	)

	stock_entry, idempotent = _submit_work_order_stock_entry(
		doc=stock_entry_doc,
		config_name=production_configuration,
		idempotency_key=idempotency_key,
		extra_remarks="BOM {0}, Work Order {1}".format(bom_no, work_order.name),
	)
	return {
		"stock_entry": stock_entry,
		"idempotent_replay": idempotent,
		"item_code": item_code,
		"qty": qty,
		"bom": bom_no,
		"work_order": work_order.name,
		"batches": get_produced_batches(stock_entry, item_code),
		"source_warehouse": source_warehouse,
		"target_warehouse": target_warehouse,
	}


@frappe.whitelist()
def receive_batch(production_configuration, qty, idempotency_key=None, rate=None):
	"""EXTERNAL_RECEIPT path: post a plain Material Receipt Stock Entry.

	No BOM, no component consumption -- the finished item is received
	directly into the config's `external_receiving_warehouse`. Fails closed
	if `sourcing_mode` is not EXTERNAL_RECEIPT, if the configuration is
	inactive, or if no `external_receiving_warehouse` is configured.

	`rate` is the price paid per stock unit, in company currency. Without it
	ERPNext values the receipt at the item's last known cost. The reply carries
	the rate that was booked.
	"""
	qty = flt(qty)
	if qty <= 0:
		raise BatchManufactureError("INVALID_QTY", _("Quantity must be greater than zero"))
	_require_idempotency_key(idempotency_key)
	if rate in (None, ""):
		rate = None
	else:
		rate = flt(rate)
		if flt(rate, 6) <= 0:  # would be booked as free
			raise BatchManufactureError("INVALID_RATE", _("Rate must be greater than zero"))

	config_row = _load_and_validate_config(production_configuration, EXTERNAL_RECEIPT)

	item_code = config_row["item"]
	validate_batch_config(item_code)
	company = _resolve_company(config_row["branch"])
	target_warehouse = config_row.get("external_receiving_warehouse")
	if not target_warehouse:
		raise BatchManufactureError(
			"EXTERNAL_RECEIVING_WAREHOUSE_NOT_CONFIGURED",
			_("Production configuration {0} has no external_receiving_warehouse configured").format(
				production_configuration
			),
		)

	items = [
		{
			"item_code": item_code,
			"qty": qty,
			"t_warehouse": target_warehouse,
		}
	]
	if rate:
		items[0].update(basic_rate=rate, set_basic_rate_manually=1)

	stock_entry, idempotent = _submit_stock_entry(
		company=company,
		stock_entry_type="Material Receipt",
		items=items,
		config_name=production_configuration,
		idempotency_key=idempotency_key,
	)
	return {
		"stock_entry": stock_entry,
		"idempotent_replay": idempotent,
		"item_code": item_code,
		"qty": qty,
		"target_warehouse": target_warehouse,
		"batches": get_produced_batches(stock_entry, item_code),
		"rate": frappe.db.get_value(
			"Stock Entry Detail", {"parent": stock_entry, "item_code": item_code}, "basic_rate"
		),
	}
