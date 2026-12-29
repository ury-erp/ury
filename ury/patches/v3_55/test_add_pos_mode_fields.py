import unittest
from unittest.mock import patch

from ury.patches.v3_55 import add_pos_mode_fields as patch_module

MODULE = "ury.patches.v3_55.add_pos_mode_fields"


def _mode_field(call):
	return next(df for df in call.args[0]["POS Profile"] if df["fieldname"] == "custom_pos_mode")


class TestAddPosModeFields(unittest.TestCase):
	@patch(f"{MODULE}.create_custom_fields")
	@patch(f"{MODULE}.frappe")
	def test_first_run_marks_existing_profiles_standard_before_adding_the_default(self, frappe, create):
		frappe.db.exists.return_value = False
		steps = []
		create.side_effect = lambda *args, **kwargs: steps.append("create")
		frappe.db.sql.side_effect = lambda *args, **kwargs: steps.append("update")

		patch_module.execute()

		self.assertEqual(steps, ["create", "update", "create"])
		first, second = create.call_args_list
		self.assertNotIn("default", _mode_field(first))
		self.assertEqual(_mode_field(second)["default"], "Tiles")
		self.assertEqual(second.args[0]["POS Invoice"][0]["fieldname"], "custom_delivery_rider")

	@patch(f"{MODULE}.create_custom_fields")
	@patch(f"{MODULE}.frappe")
	def test_rerun_only_touches_blank_modes(self, frappe, create):
		frappe.db.exists.return_value = True

		patch_module.execute()

		create.assert_called_once()
		query = " ".join(frappe.db.sql.call_args.args[0].split())
		self.assertIn("WHERE COALESCE(custom_pos_mode, '') = ''", query)
