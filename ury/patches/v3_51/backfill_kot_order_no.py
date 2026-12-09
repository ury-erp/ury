"""Copy the invoice order number onto URY KOTs saved without one.

From 2026-12-03 the first KOT of a new order was saved with an empty
``order_no``: ``sync_order`` passed the just-inserted POS Invoice to
``kot_execute`` in memory, and ``set_order_number`` had written
``custom_ury_order_number`` to the database only. The hook now sets the
in-memory value as well; this patch repairs the KOTs already saved.

Idempotent. Only KOTs with an empty ``order_no`` whose invoice has an order
number are updated.
"""

from collections import defaultdict

import frappe


def execute():
	KOT = frappe.qb.DocType("URY KOT")
	Invoice = frappe.qb.DocType("POS Invoice")

	rows = (
		frappe.qb.from_(KOT)
		.inner_join(Invoice)
		.on(Invoice.name == KOT.invoice)
		.select(KOT.name, Invoice.custom_ury_order_number.as_("order_no"))
		.where(KOT.order_no.isnull() | (KOT.order_no == ""))
		.where(Invoice.custom_ury_order_number.isnotnull())
		.where(Invoice.custom_ury_order_number != "")
	).run(as_dict=True)

	kots_by_order_no = defaultdict(list)
	for row in rows:
		kots_by_order_no[row.order_no].append(row.name)

	for order_no, kot_names in kots_by_order_no.items():
		frappe.qb.update(KOT).set(KOT.order_no, order_no).where(KOT.name.isin(kot_names)).run()
