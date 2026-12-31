import frappe
from frappe import _, bold, json, msgprint
from frappe.query_builder.functions import CombineDatetime, Sum
from frappe.utils import add_to_date, cint, cstr, flt, strip_html
from erpnext.controllers.queries import item_query
from erpnext.controllers.stock_controller import StockController
from datetime import datetime, timedelta

from frappe.utils.background_jobs import is_job_enqueued
from ury.ury.utils.department_scope import (
	get_incoming_rate,
	get_stock_balance,
	records_every_warehouse,
	validate_department_stock_entry,
)

# Corrections with this many rows or more post their Stock Entries in the background.
BACKGROUND_ROW_COUNT = 10
MAX_POSTING_ATTEMPTS = 3


class OpeningEntryAccountError(frappe.ValidationError):
	pass


class EmptyStockReconciliationItemsError(frappe.ValidationError):
	pass


class StockCorrection(StockController):
	pass
	
	def __init__(self, *args, **kwargs):
		super().__init__(*args, **kwargs)
		self.head_row = ["Item Code", "Warehouse", "Quantity", "Valuation Rate"]

	def validate(self):
		validate_department_stock_entry(self, [item.warehouse for item in self.items])
		self.set_department_cost_center()
		self.validate_correction_type()
		if self.edit_posting_date == 0:
			self.validate_posting_time()
		self.validate_data()
		self.set_total_qty_and_amount()
		# self.remove_items_with_no_change()

	def set_department_cost_center(self):
		if self.department and not self.cost_center:
			self.cost_center = frappe.get_cached_value(
				"URY Production Department", self.department, "cost_center"
			)

	def validate_correction_type(self):
		if not (self.correction_type and self.branch):
			return
		processed = get_processed_items(self.branch)
		mismatched = [
			_("Row #{0}: {1}").format(row.idx, bold(row.item_code))
			for row in self.items
			if (row.item_code in processed) != (self.correction_type == "Processed")
		]
		if mismatched:
			frappe.throw(
				_("These items do not belong to a {0} correction:").format(_(self.correction_type))
				+ "<br>"
				+ "<br>".join(mismatched),
				title=_("Correction Type Mismatch"),
			)



	def before_save(self):
		self.refresh_current_stock()

	def before_submit(self):
		self.refresh_current_stock()

	def refresh_current_stock(self):
		"""Re-read live stock for every row. Quantities come first because the
		amounts set by `set_rate_for_outgoing_items` depend on them."""
		for item in self.items:
			stock = get_stock_balance_for(
				item_code=item.item_code,
				warehouse=item.warehouse,
				posting_date=self.posting_date,
				posting_time=self.posting_time,
				with_valuation_rate=True,
			)
			item.current_qty = flt(stock.get("qty"))
			item.quantity_difference = flt(item.qty) - flt(item.current_qty)
		self.set_rate_for_outgoing_items()

	def submit(self):
		self._submit()
		# `create_stock_entries` saves the submitted document again to record its
		# entries, with the status already moved on, so it does not re-enter here.
		if self.status not in ["Queued", "Submitted"]:
			self.enqueue_create_stock_entries()

	def cancel(self):
		# A job lost with its worker leaves the status Queued; that must stay cancellable.
		if self.status == "Queued" and is_posting_in_background(self.name):
			frappe.throw(
				_("Stock Correction {0} is still posting its Stock Entries. Try again when it has finished.").format(
					bold(self.name)
				),
				title=_("Stock Correction Is Posting"),
			)
		self._cancel()
		self.cancel_stock_entry()
		self.db_set("status", "Cancelled")

	def cancel_stock_entry(self):
		"""Reverse every Stock Entry this correction created. Any failure is raised
		so the correction is never left Cancelled with its stock still posted."""
		for row in self.correction_stock_entries:
			if not row.stock_entry:
				continue
			stock_entry = frappe.get_doc("Stock Entry", row.stock_entry)
			if stock_entry.docstatus == 1:
				# Cancel permission was checked on this Stock Correction; users who
				# may cancel it do not need cancel rights on every Stock Entry.
				stock_entry.flags.ignore_permissions = True
				stock_entry.cancel()

	def enqueue_create_stock_entries(self):
		if len(self.items) < BACKGROUND_ROW_COUNT:
			self.create_stock_entries()
			return
		self.db_set("status", "Queued", update_modified=False)
		enqueue_stock_entries(self.name)

	def set_rate_for_outgoing_items(self, reset_outgoing_rate=True, raise_error_if_no_rate=True):
		for d in self.get("items"):
			if d.warehouse:
				if reset_outgoing_rate:
					args = self.get_args_for_incoming_rate(d)
					rate = get_incoming_rate(args, raise_error_if_no_rate)
					
					if rate >= 0:
						if d.edit_valuation_rate == 1:
							d.valuation_rate = flt(d.valuation_rate)
						else:
							d.valuation_rate = flt(rate)
						d.current_valuation_rate = rate
						d.current_amount = flt((d.current_valuation_rate)) * flt(d.current_qty)
						d.amount = (flt(d.qty) * flt(d.valuation_rate) )
						d.amount_difference = flt(d.amount) - flt(d.current_amount)
				
	def get_args_for_incoming_rate(self, item):
		return frappe._dict(
			{
				"item_code": item.item_code,
				"warehouse": item.warehouse,
				"posting_date": self.posting_date,
				"posting_time": self.posting_time,
				"qty": item.qty,
				"voucher_type": self.doctype,
				"voucher_no": self.name,
				"company": self.company,
				"allow_zero_valuation": 1,
				"voucher_detail_no": item.name
			}
		)

	def create_stock_entries(self):
		"""Post one Stock Entry per row whose count differs from current stock."""
		stock = frappe.get_doc("Stock Correction", self.name)
		stock.correction_stock_entries = []
		for item in self.items:
			stock_entry = self.make_stock_entry(item)
			if stock_entry:
				stock.append(
					"correction_stock_entries",
					{"item_code": item.item_code, "stock_entry": stock_entry.name},
				)
		stock.status = "Submitted"
		stock.error = ""
		stock.submit()
		self.status = stock.status

	def make_stock_entry(self, item):
		current_qty = flt(
			get_stock_balance_for(item.item_code, item.warehouse, self.posting_date, self.posting_time).get("qty"),
			item.precision("qty"),
		)
		if flt(item.qty) == current_qty:
			return None

		is_receipt = flt(item.qty) > current_qty
		qty_difference = abs(flt(item.qty) - current_qty)
		# Rows never bought or received have no valuation; fall back to item cost.
		basic_rate = flt(item.valuation_rate, 2) or get_fallback_rate(item.item_code)

		stock_entry = frappe.new_doc("Stock Entry")
		stock_entry.stock_entry_type = "Material Receipt" if is_receipt else "Material Issue"
		stock_entry.naming_series = "MAT-STK-CRCTN-.FY.-"
		stock_entry.company = self.company
		stock_entry.branch = self.branch
		if self.edit_posting_date == 1:
			stock_entry.set_posting_time = 1
		stock_entry.posting_date = self.posting_date
		stock_entry.posting_time = self.posting_time
		stock_entry.flags.is_correction_of_correction = True
		stock_entry.cost_center = self.cost_center
		stock_entry.append(
			"items",
			{
				"item_code": item.item_code,
				"t_warehouse" if is_receipt else "s_warehouse": item.warehouse,
				"qty": qty_difference,
				"basic_rate": basic_rate,
				"set_basic_rate_manually": 1,
				"basic_amount": flt(basic_rate) * qty_difference,
			},
		)
		# This correction was permission-checked; a URY Manager may use every warehouse.
		stock_entry.insert(ignore_permissions=records_every_warehouse())
		stock_entry.submit()
		return stock_entry

	def remove_items_with_no_change(self):
		"""Remove items if qty or rate is not changed"""
		self.difference_amount = 0.0

		def _changed(item):
			inventory_dimensions_dict = {}

			item_dict = get_stock_balance_for(
				item.item_code,
				item.warehouse,
				self.posting_date,
				self.posting_time,
				row=item,
			)

			if (
				(item.qty is None or item.qty == item_dict.get("qty"))
				and (item.valuation_rate is None or item.valuation_rate == item_dict.get("rate"))
			):
				return False
			else:
				# set default as current rates
				if item.qty is None:
					item.qty = item_dict.get("qty")

				if item.valuation_rate is None:
					item.valuation_rate = item_dict.get("rate")

				item.current_qty = item_dict.get("qty")
				item.current_valuation_rate = item_dict.get("rate")
				self.calculate_difference_amount(item, item_dict)
				return True
		items = list(filter(lambda d: _changed(d), self.items))
		self.items = items

	def calculate_difference_amount(self, item, item_dict):
		qty_precision = item.precision("qty")
		val_precision = item.precision("valuation_rate")
		new_qty = flt(item.qty, qty_precision)
		new_valuation_rate = flt(item.valuation_rate or item_dict.get("rate"), val_precision)

		current_qty = flt(item_dict.get("qty"), qty_precision)
		current_valuation_rate = flt(item_dict.get("rate"), val_precision)

		self.difference_amount += (new_qty * new_valuation_rate) - (current_qty * current_valuation_rate)

	def validate_data(self):
		def _get_msg(row_num, msg):
			return _("Row # {0}:").format(row_num + 1) + " " + msg

		self.validation_messages = []
		item_warehouse_combinations = []

		default_currency = frappe.db.get_default("currency")

		for row_num, row in enumerate(self.items):
			# find duplicates
			key = [row.item_code, row.warehouse]

			if key in item_warehouse_combinations:
				self.validation_messages.append(
					_get_msg(row_num, _("Same item and warehouse combination already entered."))
				)
			else:
				item_warehouse_combinations.append(key)

			self.validate_item(row.item_code, row)

			# validate warehouse
			if not frappe.db.get_value("Warehouse", row.warehouse):
				self.validation_messages.append(_get_msg(row_num, _("Warehouse not found in the system")))

			# if both not specified
			if row.qty in ["", None] and row.valuation_rate in ["", None]:
				self.validation_messages.append(
					_get_msg(row_num, _("Please specify either Quantity or Valuation Rate or both"))
				)

			# do not allow negative quantity
			if flt(row.qty) < 0:
				self.validation_messages.append(_get_msg(row_num, _("Negative Quantity is not allowed")))

			# do not allow negative valuation
			if flt(row.valuation_rate) < 0:
				self.validation_messages.append(
					_get_msg(row_num, _("Negative Valuation Rate is not allowed"))
				)

			if row.qty and row.valuation_rate in ["", None]:
				row.valuation_rate = get_stock_balance(
					row.item_code,
					row.warehouse,
					self.posting_date,
					self.posting_time,
					with_valuation_rate=True,
				)[1]
				if not row.valuation_rate:
					# try if there is a buying price list in default currency
					buying_rate = frappe.db.get_value(
						"Item Price",
						{"item_code": row.item_code, "buying": 1, "currency": default_currency},
						"price_list_rate",
					)
					if buying_rate:
						row.valuation_rate = buying_rate

					else:
						# get valuation rate from Item
						row.valuation_rate = frappe.get_value("Item", row.item_code, "valuation_rate")

		# throw all validation messages
		if self.validation_messages:
			for msg in self.validation_messages:
				msgprint(msg)

			raise frappe.ValidationError(self.validation_messages)

	def validate_item(self, item_code, row):
		from erpnext.stock.doctype.item.item import (
			validate_cancelled_item,
			validate_end_of_life,
			validate_is_stock_item,
		)

		# using try except to catch all validation msgs and display together

		try:
			item = frappe.get_doc("Item", item_code)

			# end of life and stock item
			validate_end_of_life(item_code, item.end_of_life, item.disabled)
			validate_is_stock_item(item_code, item.is_stock_item)

			# docstatus should be < 2
			validate_cancelled_item(item_code, item.docstatus)

		except Exception as e:
			self.validation_messages.append(_("Row #") + " " + ("%d: " % (row.idx)) + cstr(e))

	
	def set_total_qty_and_amount(self):
		for d in self.get("items"):
			d.amount = flt(d.qty, d.precision("qty")) * flt(d.valuation_rate, d.precision("valuation_rate"))
			d.current_amount = flt(d.current_qty, d.precision("current_qty")) * flt(
				d.current_valuation_rate, d.precision("current_valuation_rate")
			)

			d.quantity_difference = flt(d.qty) - flt(d.current_qty)
			d.amount_difference = flt(d.amount) - flt(d.current_amount)

	def get_items_for(self, warehouse):
		self.items = []
		for item in get_items(warehouse, self.posting_date, self.posting_time, self.company):
			self.append("items", item)

	
	def has_negative_stock_allowed(self):
		allow_negative_stock = cint(frappe.db.get_single_value("Stock Settings", "allow_negative_stock"))
		if allow_negative_stock:
			return True

		if any(
			((d.serial_and_batch_bundle or d.batch_no) and flt(d.qty) == flt(d.current_qty))
			for d in self.items
		):
			allow_negative_stock = True

		return allow_negative_stock


def get_processed_items(branch):
	"""Items the branch's kitchens prepare. Every other stock item is raw."""
	return frappe.get_all(
		"URY Item Production Configuration",
		filters={"branch": branch, "active": 1, "production_policy": ["in", ["PRE_PRODUCED", "MADE_TO_ORDER"]]},
		pluck="item",
	)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def correction_item_query(
	doctype: str, txt: str, searchfield: str, start: int, page_len: int, filters: dict | None = None
):
	"""Item options for the rows: stock items of the correction's type, or all when it has none."""
	filters = frappe._dict(filters)
	item_filters = {"is_stock_item": 1}
	if filters.correction_type and filters.branch:
		processed = get_processed_items(filters.branch)
		is_processed = filters.correction_type == "Processed"
		if processed:
			item_filters["name"] = ["in" if is_processed else "not in", processed]
		elif is_processed:
			return []
	return item_query(doctype, txt, searchfield, start, page_len, item_filters)


def get_plain_error(error):
	"""The message of an exception for the `error` field, which shows HTML as typed."""
	return strip_html(cstr(error).replace("<br>", "\n"))


def get_fallback_rate(item_code):
	bom = frappe.db.get_value("BOM", {"item": item_code, "is_active": 1}, ["total_cost", "quantity"], as_dict=True)
	if bom and flt(bom.quantity):
		return flt(bom.total_cost) / flt(bom.quantity)
	return flt(frappe.db.get_value("Item", item_code, "last_purchase_rate"))


def get_posting_job_id(correction, attempt):
	return f"stock_correction_posting::{correction}::{attempt}"


def is_posting_in_background(correction):
	return any(
		is_job_enqueued(get_posting_job_id(correction, attempt))
		for attempt in range(1, MAX_POSTING_ATTEMPTS + 1)
	)


def enqueue_stock_entries(correction, attempt=1):
	frappe.enqueue(
		create_stock_entries_job,
		job_id=get_posting_job_id(correction, attempt),
		queue="long",
		timeout=4600,
		enqueue_after_commit=True,
		correction=correction,
		attempt=attempt,
	)


def create_stock_entries_job(correction, attempt=1):
	"""Post a queued correction. Retries lock conflicts a few times; anything else
	is recorded on the correction as Failed, with no Stock Entry left behind."""
	doc = frappe.get_doc("Stock Correction", correction)
	if doc.docstatus != 1 or doc.status != "Queued":
		return
	try:
		doc.create_stock_entries()
	except Exception as e:
		frappe.db.rollback()
		is_lock_conflict = isinstance(e, frappe.QueryDeadlockError | frappe.QueryTimeoutError)
		if is_lock_conflict and attempt < MAX_POSTING_ATTEMPTS:
			enqueue_stock_entries(correction, attempt + 1)
			return
		doc.log_error("Stock Correction posting failed")
		frappe.db.set_value(
			"Stock Correction",
			correction,
			{"status": "Failed", "error": _("Could not create the Stock Entries: {0}").format(get_plain_error(e))},
			update_modified=False,
		)


@frappe.whitelist()
def get_items(warehouse, posting_date, posting_time, company, item_code=None, ignore_empty_stock=False):
	ignore_empty_stock = cint(ignore_empty_stock)
	items = []
	if item_code and warehouse:
		items = get_item_and_warehouses(item_code, warehouse)

	if not item_code:
		items = get_items_for_stock_reco(warehouse, company)

	res = []
	
	for d in items:
		stock_bal = get_stock_balance(
			d.item_code,
			d.warehouse,
			posting_date,
			posting_time,
			with_valuation_rate=True,
			with_serial_no=cint(d.has_serial_no),
		)
		qty, valuation_rate, serial_no = (
			stock_bal[0],
			stock_bal[1],
			stock_bal[2] if cint(d.has_serial_no) else "",
		)

		if ignore_empty_stock and not stock_bal[0]:
			continue

		args = get_item_data(d, qty, valuation_rate, serial_no)

		res.append(args)

	return res


def get_item_and_warehouses(item_code, warehouse):
	from frappe.utils.nestedset import get_descendants_of

	items = []
	if frappe.get_cached_value("Warehouse", warehouse, "is_group"):
		childrens = get_descendants_of("Warehouse", warehouse, ignore_permissions=True, order_by="lft")
		for ch_warehouse in childrens:
			items.append(frappe._dict({"item_code": item_code, "warehouse": ch_warehouse}))
	else:
		items = [frappe._dict({"item_code": item_code, "warehouse": warehouse})]

	return items


def get_items_for_stock_reco(warehouse, company):
	lft, rgt = frappe.db.get_value("Warehouse", warehouse, ["lft", "rgt"])
	items = frappe.db.sql(
		f"""
		select
			i.name as item_code, i.item_name, bin.warehouse as warehouse, i.has_serial_no, i.has_batch_no
		from
			`tabBin` bin, `tabItem` i
		where
			i.name = bin.item_code
			and IFNULL(i.disabled, 0) = 0
			and i.is_stock_item = 1
			and i.has_variants = 0
			and exists(
				select name from `tabWarehouse` where lft >= {lft} and rgt <= {rgt} and name = bin.warehouse and is_group = 0
			)
	""",
		as_dict=1,
	)

	items += frappe.db.sql(
		"""
		select
			i.name as item_code, i.item_name, id.default_warehouse as warehouse, i.has_serial_no, i.has_batch_no
		from
			`tabItem` i, `tabItem Default` id
		where
			i.name = id.parent
			and exists(
				select name from `tabWarehouse` where lft >= %s and rgt <= %s and name=id.default_warehouse and is_group = 0
			)
			and i.is_stock_item = 1
			and i.has_variants = 0
			and IFNULL(i.disabled, 0) = 0
			and id.company = %s
		group by i.name
	""",
		(lft, rgt, company),
		as_dict=1,
	)

	# remove duplicates
	# check if item-warehouse key extracted from each entry exists in set iw_keys
	# and update iw_keys
	iw_keys = set()
	items = [
		item
		for item in items
		if [
			(item.item_code, item.warehouse) not in iw_keys,
			iw_keys.add((item.item_code, item.warehouse)),
		][0]
	]

	return items


def get_item_data(row, qty, valuation_rate):
	return {
		"item_code": row.item_code,
		"warehouse": row.warehouse,
		"qty": qty,
		"item_name": row.item_name,
		"valuation_rate": valuation_rate,
		"current_qty": qty,
		"current_valuation_rate": valuation_rate
	}

@frappe.whitelist()
def get_rate_for(
	item_code: str,
	warehouse: str | None = None,
	posting_date: str | None = None,
	posting_time: str | None = None,
	company: str | None = None,
	qty: float = 0,
):
	"""Valuation rate for a row on the Desk form."""
	frappe.has_permission("Stock Correction", "write", throw=True)
	return get_incoming_rate(
		{
			"item_code": item_code,
			"warehouse": warehouse,
			"posting_date": posting_date,
			"posting_time": posting_time,
			"company": company,
			"qty": flt(qty),
			"allow_zero_valuation": 0,
		}
	)


@frappe.whitelist()
def get_stock_balance_for(
	item_code: str,
	warehouse: str,
	posting_date,
	posting_time,
	with_valuation_rate: bool = True,
	row=None,
):
	frappe.has_permission("Stock Correction", "write", throw=True)

	item_dict = frappe.get_cached_value("Item", item_code, ["has_serial_no", "has_batch_no"], as_dict=1)

	if isinstance(row, str):
		row = json.loads(row)

	if isinstance(row, dict):
		row = frappe._dict(row)

	if not item_dict:
		# In cases of data upload to Items table
		msg = _("Item {} does not exist.").format(item_code)
		frappe.throw(msg, title=_("Missing"))

	data = get_stock_balance(
		item_code,
		warehouse,
		posting_date,
		posting_time,
		with_valuation_rate=with_valuation_rate,
	)

	qty, rate = data


	return {
		"qty": qty,
		"rate": rate,
	}

@frappe.whitelist()
def cancel_selected_stock_entries(doc_name, entries):
    """
    Cancel selected stock entries and update the Stock Correction document
    
    Args:
        doc_name (str): Name of the Stock Correction document
        entries (list): List of selected entries to cancel
    """
    if isinstance(entries, str):
        import json
        entries = json.loads(entries)
    
    stock_correction_doc = frappe.get_doc("Stock Correction", doc_name)
    for entry in entries:
        stock_entry_name = entry.get("stock_entry")
        item_name = entry.get("item_name")
        try:
            stock_correction_items = frappe.db.get_all(
                "Correction Stock Entries",
                filters={
                    "parent": stock_correction_doc.name,
                    "stock_entry": stock_entry_name
                },
                fields=["name"]
            )
            
            for item in stock_correction_items:
                frappe.db.delete("Correction Stock Entries", item.name)
            
            if stock_entry_name:
                stock_entry_doc = frappe.get_doc("Stock Entry", stock_entry_name)
                if stock_entry_doc.docstatus == 2:
                    continue
            
                if stock_entry_doc.docstatus == 1:
                    stock_entry_doc.cancel()
                
                    new_cancelled_entry = frappe.new_doc("Cancelled Stock Correction Entry")
                    new_cancelled_entry.update({
                        "parent": stock_correction_doc.name,
                        "parenttype": "Stock Correction",
                        "parentfield": "cancelled_stock_correction_entry",
                        "item_code": item_name,
                        "stock_entry": stock_entry_name
                    })
                    new_cancelled_entry.insert(ignore_permissions=True)
                                
            frappe.db.commit()
            
        except Exception as e:
            frappe.db.rollback()
            frappe.log_error(
                message=f"Error cancelling stock entry {stock_entry_name}: {str(e)}", 
                title="Stock entry Cancellation Error"
            )
            frappe.throw(f"Error cancelling {stock_entry_name}: {str(e)}")
    
    stock_correction_doc = frappe.get_doc("Stock Correction", doc_name)
    stock_correction_doc.save()
    
    return True