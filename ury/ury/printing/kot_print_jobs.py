# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""KOT and waiter-slip printing after commit, in one priority RQ job per order.

Printing renders a PDF and submits it to CUPS per printer (about 1.3 s each),
which held the order request (`sync_order`) open. Printing now runs in a
background job instead:

- `URY KOT.on_submit` calls `queue_kot_print(kot_name)` and `kot_execute` calls
  `queue_waiter_slip(...)`. Both only record the work on `frappe.local`.
- After commit, the flush enqueues one `print_order` job per order, with `at_front=True`
  on the dedicated `pos` queue, which carries printing only. Its workers
  (`workers.pos` in common_site_config.json) never sit behind Work Order, posting or
  menu availability update jobs. The job gets a list of `{type, id}` items: one
  `kot` item per KOT, then one `waiter_slip` item per slip. The request does no
  database work for printing.
- `print_order` resolves each KOT's printers (`URY KOT.get_kot_print_targets`,
  2 queries for all KOTs), prints every KOT in submit order, then prints the
  waiter slips, all in that one job. Prints of one order are sequential, so an
  order's prints never interleave.
- If routing fails inside `print_order`, the same KOTs and slips are printed by
  `print_pending` in that same job.
- A site without a `pos` worker configured falls back to `short`, because a job
  on a queue no worker listens to would never print.
- A rollback discards the queue, so a rolled-back order never prints.
- If the enqueue itself fails (Redis down), the flush prints inline so a KOT is
  never silently left unprinted.

The menu availability update job (`ury_bom_compiler`) stays `at_front` on `short`.
On the `short` fallback the print job still runs first: the menu availability update flush is
registered earlier in the order transaction (during reservation), and
`after_commit` callbacks run in order of registration, so the print job is
enqueued last and sits ahead of it.

See tracks/sa-sync-order-performance (Plan v2).
"""

import frappe
from rq.timeouts import BaseTimeoutException

PRINT_QUEUE = "pos"
FALLBACK_QUEUE = "short"
# Seconds a job may spend per print (PDF render + CUPS submit take 1-6 s; the rest is
# headroom for a slow Chromium start). A job gets this per print so one stuck print frees the
# worker in about a minute instead of the queue default (300 s) plus the 60 s RQ kill delay.
PRINT_TIMEOUT_SECONDS = 60
ORDER_PRINT_JOB = "ury.ury.printing.kot_print_jobs.print_order"
_PENDING = "ury_pending_kot_prints"
_PRINTER_FIELDS = [
	"parent",
	"parenttype",
	"printer",
	"custom_kot_print_format",
	"custom_kot_print",
	"custom_block_takeaway_kot",
]


def queue_kot_print(kot_name):
	"""Print `kot_name` after the current transaction commits."""
	if kot_name:
		_pending()["kots"].append(kot_name)


def queue_waiter_slip(invoice_id, kot_names, restaurant_table):
	"""Print the combined waiter slip after the current transaction commits."""
	if invoice_id and kot_names:
		_pending()["waiter_slips"].append(
			{
				"invoice_id": invoice_id,
				"kot_names": list(kot_names),
				"restaurant_table": restaurant_table,
			}
		)


def _pending():
	pending = getattr(frappe.local, _PENDING, None)
	if pending is None:
		pending = {"kots": [], "waiter_slips": []}
		setattr(frappe.local, _PENDING, pending)
		frappe.db.after_commit.add(_flush)
		frappe.db.after_rollback.add(_discard)
	return pending


def _take():
	pending = getattr(frappe.local, _PENDING, None)
	setattr(frappe.local, _PENDING, None)
	return pending


def _discard():
	_take()


def get_print_queue():
	"""`pos` when the site has a `pos` worker configured, else `short`."""
	workers = frappe.get_conf().get("workers") or {}
	return PRINT_QUEUE if PRINT_QUEUE in workers else FALLBACK_QUEUE


def _flush():
	pending = _take()
	if not pending or not (pending["kots"] or pending["waiter_slips"]):
		return
	kot_names = list(dict.fromkeys(pending["kots"]))
	waiter_slips = pending["waiter_slips"]
	items = [{"type": "kot", "id": name} for name in kot_names]
	items += [
		{
			"type": "waiter_slip",
			"id": slip["invoice_id"],
			"kot_names": slip["kot_names"],
			"restaurant_table": slip["restaurant_table"],
		}
		for slip in waiter_slips
	]
	_enqueue_or_run(
		ORDER_PRINT_JOB,
		get_print_queue(),
		print_order,
		_job_timeout(len(kot_names) * 2 + len(waiter_slips)),
		items=items,
	)


def print_order(items):
	"""Background job: print one order's KOTs in submit order, then its waiter slips.

	`items` are {"type": "kot", "id": kot_name} and {"type": "waiter_slip", "id": invoice_id,
	"kot_names": [...], "restaurant_table": table} dicts. Printers are resolved here, not in
	the request. If routing fails, the same prints run through `print_pending` in this job.
	Items of an unknown type are ignored.
	"""
	kot_names = []
	waiter_slips = []
	for item in items or []:
		if item.get("type") == "kot":
			kot_names.append(item["id"])
		elif item.get("type") == "waiter_slip":
			waiter_slips.append(
				{
					"invoice_id": item["id"],
					"kot_names": item.get("kot_names"),
					"restaurant_table": item.get("restaurant_table"),
				}
			)
	kot_names = list(dict.fromkeys(kot_names))

	try:
		by_printer = _prints_by_printer(kot_names)
	except BaseTimeoutException:
		# End the job: swallowing it leaves later prints with no alarm and RQ kills the horse.
		raise
	except Exception:
		frappe.log_error(
			title="URY KOT print: routing failed, printing in one job",
			message=frappe.get_traceback(),
		)
		print_pending(kot_names=kot_names, waiter_slips=waiter_slips)
		return

	for printer, prints in by_printer.items():
		print_on_printer(printer, prints)
	print_waiter_slips(waiter_slips)


def _job_timeout(print_count):
	"""RQ timeout for a job that makes `print_count` prints."""
	return PRINT_TIMEOUT_SECONDS * max(1, print_count)


def _enqueue_or_run(method, queue, func, timeout, **kwargs):
	"""Enqueue at the front of `queue`; if Redis refuses, print inline so nothing is lost."""
	try:
		frappe.enqueue(method, queue=queue, at_front=True, timeout=timeout, **kwargs)
	except Exception:
		frappe.log_error(
			title="URY KOT print: enqueue failed, printing inline",
			message=frappe.get_traceback(),
		)
		func(**kwargs)


def _prints_by_printer(kot_names):
	"""{printer: [[kot_name, print_format], ...]} in KOT submit order, first printer first."""
	kot_docs = [frappe.get_doc("URY KOT", name) for name in kot_names]
	printer_rows = _prefetch_kot_printer_rows(kot_docs)
	by_printer = {}
	for kot_doc in kot_docs:
		for printer, print_format in kot_doc.get_kot_print_targets(printer_rows=printer_rows):
			by_printer.setdefault(printer, []).append([kot_doc.name, print_format])
	return by_printer


def print_on_printer(printer, prints):
	"""Background job: print `prints` ([kot_name, print_format] pairs) on one printer, in order.

	Each print is isolated: a failure is logged and the rest still print.
	"""
	docs = {}
	for kot_name, print_format in prints or []:
		try:
			kot_doc = docs.get(kot_name) or docs.setdefault(kot_name, frappe.get_doc("URY KOT", kot_name))
			kot_doc.print_kot_on_printer(printer, print_format)
		except BaseTimeoutException:
			# End the job: swallowing it leaves later prints with no alarm and RQ kills the horse.
			raise
		except Exception:
			frappe.log_error(title=f"URY KOT print failed: {kot_name} on {printer}", message=frappe.get_traceback())


def print_waiter_slips(waiter_slips):
	"""Background job: print the combined waiter slips."""
	from ury.ury.api.ury_waiter_print import print_combined_waiter_order_slip

	for slip in waiter_slips or []:
		try:
			print_combined_waiter_order_slip(
				slip.get("invoice_id"), slip.get("kot_names"), slip.get("restaurant_table")
			)
		except BaseTimeoutException:
			# End the job: swallowing it leaves later prints with no alarm and RQ kills the horse.
			raise
		except Exception:
			frappe.log_error(
				title=f"URY waiter slip print failed: {slip.get('invoice_id')}",
				message=frappe.get_traceback(),
			)


def print_pending(kot_names=None, waiter_slips=None):
	"""Background job: print KOTs in the given order, then the waiter slips.

	Fallback when per-printer routing fails in the flush. Each print is
	isolated: one failure is logged and the rest still print.
	"""
	kot_docs = []
	for kot_name in kot_names or []:
		try:
			kot_docs.append(frappe.get_doc("URY KOT", kot_name))
		except BaseTimeoutException:
			# End the job: swallowing it leaves later prints with no alarm and RQ kills the horse.
			raise
		except Exception:
			frappe.log_error(title=f"URY KOT print: cannot load {kot_name}", message=frappe.get_traceback())

	printer_rows = _prefetch_kot_printer_rows(kot_docs)
	for kot_doc in kot_docs:
		try:
			kot_doc.multi_print_kot(printer_rows=printer_rows)
		except BaseTimeoutException:
			# End the job: swallowing it leaves later prints with no alarm and RQ kills the horse.
			raise
		except Exception:
			frappe.log_error(title=f"URY KOT print failed: {kot_doc.name}", message=frappe.get_traceback())

	print_waiter_slips(waiter_slips)


def _prefetch_kot_printer_rows(kot_docs):
	"""KOT printer rows for every POS Profile, production unit and room of `kot_docs`.

	Returns {"rows": {(parenttype, parent): [rows in idx order]}, "table_rooms":
	{table: room}}, built from one `URY Table` query and one `URY Printer
	Settings` query instead of the 2-4 queries `multi_print_kot` runs per KOT.
	Every parent of `kot_docs` has a key (empty list when it has no KOT printer).
	"""
	if not kot_docs:
		return None

	tables = sorted({d.restaurant_table for d in kot_docs if d.restaurant_table})
	table_rooms = (
		{
			row.name: row.restaurant_room
			for row in frappe.get_all(
				"URY Table", filters={"name": ["in", tables]}, fields=["name", "restaurant_room"]
			)
		}
		if tables
		else {}
	)

	keys = set()
	for d in kot_docs:
		if d.pos_profile:
			keys.add(("POS Profile", d.pos_profile))
		if d.production:
			keys.add(("URY Production Unit", d.production))
		room = table_rooms.get(d.restaurant_table)
		if room:
			keys.add(("URY Room", room))
	rows_by_key = {key: [] for key in keys}
	prefetched = {"rows": rows_by_key, "table_rooms": table_rooms}
	if not keys:
		return prefetched

	for row in frappe.get_all(
		"URY Printer Settings",
		fields=_PRINTER_FIELDS,
		filters={
			"parent": ["in", sorted({parent for _, parent in keys})],
			"parenttype": ["in", sorted({parenttype for parenttype, _ in keys})],
			"custom_kot_print": 1,
		},
		order_by="idx asc",
	):
		key = (row.parenttype, row.parent)
		if key in rows_by_key:
			rows_by_key[key].append(row)
	return prefetched
