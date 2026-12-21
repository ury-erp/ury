import frappe
from frappe.query_builder.functions import Count


def execute():
	"""Report (branch, exception_date) pairs that have more than one URY Branch Operating Exception.

	Read-only: records are never deleted or modified. Duplicates are written to the
	Error Log so an administrator can resolve them before the uniqueness rule is relied on.
	"""
	duplicates = _duplicate_pairs()
	if not duplicates:
		return

	lines = []
	for row in duplicates:
		line = f"Branch {row['branch']} on {row['exception_date']}: {row['count']} records"
		print(line)
		lines.append(line)

	frappe.log_error(
		title="Duplicate URY Branch Operating Exception",
		message="\n".join(lines),
	)


def _duplicate_pairs():
	Exc = frappe.qb.DocType("URY Branch Operating Exception")
	return (
		frappe.qb.from_(Exc)
		.select(
			Exc.branch,
			Exc.exception_date,
			Count(Exc.name).as_("count"),
		)
		.groupby(Exc.branch, Exc.exception_date)
		.having(Count(Exc.name) > 1)
	).run(as_dict=True)
