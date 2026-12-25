import frappe
from frappe.utils import flt

PAYMENT_ENTRY_TYPES = ("Bank Entry", "Cash Entry", "Credit Card Entry")
MONEY_ACCOUNT_TYPES = ("Bank", "Cash")


def is_payment(doc):
	"""Return whether a Journal Entry pays money out.

	A plain Journal Entry counts when it pays a party from cash or bank,
	so the Entry Type cannot be used to skip payment approval.
	"""
	if doc.get("is_opening") == "Yes" or paid_amount(doc) <= 0:
		return False
	if doc.voucher_type in PAYMENT_ENTRY_TYPES:
		return True
	return any(row.get("party") and flt(row.debit) > flt(row.credit) for row in doc.accounts)


def paid_amount(doc):
	"""Return the money that leaves cash and bank, in company currency."""
	if doc.voucher_type == "Credit Card Entry":
		return flt(doc.total_debit)
	return flt(sum(_money_out(doc).values()), 2)


def payment_type(doc):
	if any(row.get("is_advance") == "Yes" and flt(row.debit) for row in doc.accounts):
		return "Supplier Advance"
	money_out = _money_out(doc)
	if not money_out:
		return "Bank"
	return "Cash" if max(money_out, key=money_out.get) == "Cash" else "Bank"


def _money_out(doc):
	totals = {}
	for row in doc.accounts:
		account_type = frappe.get_cached_value("Account", row.account, "account_type")
		if account_type in MONEY_ACCOUNT_TYPES:
			totals[account_type] = totals.get(account_type, 0) + flt(row.credit) - flt(row.debit)
	return totals


def paid_invoices(doc):
	"""Return the linked Purchase Invoices. Company currency amounts are not set yet before validation."""
	return sorted(
		{
			(row.reference_type, row.reference_name)
			for row in doc.accounts
			if row.get("reference_type") == "Purchase Invoice" and row.get("reference_name")
		}
	)


def invoice_payments(doc):
	"""Return the amount paid against each Purchase Invoice in this Journal Entry."""
	totals = {}
	for row in doc.accounts:
		if row.get("reference_type") == "Purchase Invoice" and row.get("reference_name") and flt(row.debit):
			key = (row.reference_type, row.reference_name)
			totals[key] = totals.get(key, 0) + flt(row.debit)
	return totals


def submitted_invoice_payments(read_db, invoices, exclude=None):
	"""Return earlier Journal Entry payments per Purchase Invoice.

	Raw SQL: the caller reads through a separate connection that has no ORM.
	"""
	if not invoices:
		return {}
	placeholders = ", ".join(["%s"] * len(invoices))
	rows = read_db.sql(
		f"""SELECT line.reference_name, SUM(line.debit) AS paid
		FROM `tabJournal Entry Account` line
		INNER JOIN `tabJournal Entry` entry ON entry.name = line.parent
		WHERE line.docstatus = 1 AND line.debit > 0
			AND line.reference_type = 'Purchase Invoice' AND line.reference_name IN ({placeholders})
			AND line.parent != %s
			AND (entry.voucher_type = 'Credit Card Entry' OR EXISTS (
				SELECT 1 FROM `tabJournal Entry Account` money
				INNER JOIN `tabAccount` account ON account.name = money.account
				WHERE money.parent = line.parent AND money.credit > 0
					AND account.account_type IN ('Bank', 'Cash')
			))
		GROUP BY line.reference_name""",
		[*invoices, exclude or ""],
		as_dict=True,
	)
	return {("Purchase Invoice", row.reference_name): flt(row.paid) for row in rows}
