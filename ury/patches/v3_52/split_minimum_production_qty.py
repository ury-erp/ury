"""Move the release 1 batch multiple from minimum_production_qty to batch_size.

Release 1 used minimum_production_qty as a batch multiple. It is now a floor, and
the multiple lives in batch_size. Rows that already set batch_size keep their value.

Idempotent: once a row's minimum is 0, a re-run no longer matches it.
"""

import frappe


def execute():
	IPC = frappe.qb.DocType("URY Item Production Configuration")
	rows = (
		frappe.qb.from_(IPC)
		.select(IPC.name)
		.where(IPC.minimum_production_qty > 0)
		.where(IPC.batch_size.isnull() | (IPC.batch_size == 0))
	).run(pluck=True)
	if not rows:
		return
	# Two statements on purpose: copy first, then clear, without relying on
	# the order the database evaluates SET assignments in.
	frappe.qb.update(IPC).set(IPC.batch_size, IPC.minimum_production_qty).where(IPC.name.isin(rows)).run()
	frappe.qb.update(IPC).set(IPC.minimum_production_qty, 0).where(IPC.name.isin(rows)).run()
