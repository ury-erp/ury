import sys
import types
import unittest
from unittest import mock

stubs = {}
try:
	import frappe.installer
except ImportError:  # run outside a bench: stub only for the import below
	stubs = {name: types.ModuleType(name) for name in ("frappe", "frappe.installer")}
	stubs["frappe"].installer = stubs["frappe.installer"]
	stubs["frappe.installer"].update_site_config = None

with mock.patch.dict(sys.modules, stubs):
	from ury.ury import brief_admin


class TestEnsureDefault(unittest.TestCase):
	def _run(self, apps):
		fr = mock.MagicMock()
		fr.get_installed_apps.return_value = apps
		fr.db.get_single_value.return_value = None
		with mock.patch.object(brief_admin, "frappe", fr):
			brief_admin.ensure_default()
		return fr

	def test_without_huf_does_not_query_agent(self):
		fr = self._run(["frappe", "erpnext", "ury"])

		fr.db.exists.assert_not_called()
		fr.db.set_single_value.assert_any_call("URY Chairman Settings", "call_voice", "Puck")

	def test_with_huf_sets_chat_agent(self):
		fr = self._run(["frappe", "erpnext", "ury", "huf"])

		fr.db.exists.assert_called_once_with("Agent", brief_admin.AGENT)
		fr.db.set_single_value.assert_any_call("URY Chairman Settings", "chat_agent", brief_admin.AGENT)


if __name__ == "__main__":
	unittest.main()
