"""Everything a site needs to show the URY Analytics section in the desk, run from install and migrate.

On a site with Insights (and a Frappe with desk islands, see analytics/DEPENDENCIES.md) this leaves the site with:

1. Insights' `insights_dashboard` field on the desk Dashboard doctype. Insights adds it in its own after_migrate,
   which may run after ours; desk_islands needs it, so it is added here first (Insights' function, idempotent).
2. Every URY dashboard in Insights. Only the missing ones are imported; existing dashboards, and changes made
   to them in Insights, are left alone.
3. The desk wiring: desk Dashboard docs, the "URY Analytics" sidebar and the "Analytics" dock item (desk_islands).
4. The role workspace shortcuts pointing at this site's dashboard names (migrate restores the shipped JSON,
   whose names come from another site), and the analytics access grants.

Each step is idempotent and logs its own failure, so a failure here cannot break `bench migrate` or an install.
Without Insights it does nothing.

    bench --site SITE execute ury.ury.analytics_setup.setup
"""

import frappe


def _step(name, fn, *args, **kwargs):
	try:
		return fn(*args, **kwargs)
	except Exception:
		frappe.log_error(title=f"URY analytics setup: {name} failed")
		return None


def setup():
	"""Set up the URY Analytics section on this site. Idempotent; never raises. Returns a summary."""
	if "insights" not in (frappe.get_installed_apps() or []):
		return {"skipped": "insights not installed"}

	from ury.ury import analytics_access, desk_islands
	from ury.ury.analytics.tools import import_dashboards

	def claim_field():
		from insights.desk import install_custom_fields

		install_custom_fields()
		frappe.clear_cache(doctype="Dashboard")
		return True

	summary = {"claim_field": _step("claim field", claim_field)}
	imported = _step("dashboard import", import_dashboards.import_missing)
	summary["dashboards_imported"] = imported
	summary["desk"] = _step("desk islands", desk_islands.setup)
	if not imported:
		# import_all already ran both when it imported something
		_step("workspace shortcuts", import_dashboards.sync_workspace_shortcuts)
		summary["access"] = _step("access grants", analytics_access.apply)
	frappe.db.commit()
	return summary


def after_install():
	setup()


def after_migrate():
	setup()


def after_app_install(app):
	"""Insights installed on a site that already has URY: set the section up now."""
	if app == "insights":
		setup()
