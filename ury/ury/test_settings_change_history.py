import frappe
from frappe.tests.utils import FrappeTestCase

# Settings that control what staff may do: every change must be traceable.
CONTROL_SETTINGS = (
	"Alert Settings",
	"Staff Discount Policy",
	"URY AI Settings",
	"URY Chairman Settings",
	"URY Commission Settings",
	"URY Production Settings",
	"URY Report Settings",
)


class TestSettingsChangeHistory(FrappeTestCase):
	def test_control_settings_keep_change_history(self):
		untracked = [name for name in CONTROL_SETTINGS if not frappe.get_meta(name).track_changes]
		self.assertEqual(untracked, [])
