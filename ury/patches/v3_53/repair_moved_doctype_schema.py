"""Re-sync the doctypes that moved from the ury_mosaic app into the ury app.

Sites that were moved with a partial restore carry the v15 DocType rows and tables
owned by ury_mosaic. `bench migrate` did not add the columns for fields introduced
in ury (for example URY KOT.validation_dedup_key), so inserts failed with
"Unknown column". A forced reload re-reads the JSON, and `updatedb` aligns the
table with it.

Idempotent: both calls are no-ops on a table that already matches the doctype.
"""

import frappe

MOVED_DOCTYPES = (
	"URY Production Unit",
	"URY Report Settings",
	"URY KOT",
	"URY Daily P and L",
)


def execute():
	for doctype in MOVED_DOCTYPES:
		if not frappe.db.exists("DocType", doctype):
			continue
		frappe.reload_doc("URY", "doctype", frappe.scrub(doctype), force=True)
		frappe.db.updatedb(doctype)
