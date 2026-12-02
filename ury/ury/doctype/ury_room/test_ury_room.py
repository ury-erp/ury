# Copyright (c) 2023, Tridz Technologies Pvt. Ltd. and contributors
# See license.txt

import json
import os

from frappe.tests.utils import FrappeTestCase
from frappe.utils import cint


class TestURYRoom(FrappeTestCase):
	def test_disabled_field_schema_default(self):
		json_path = os.path.join(os.path.dirname(__file__), "ury_room.json")
		with open(json_path) as f:
			meta = json.load(f)

		field = next((f for f in meta["fields"] if f.get("fieldname") == "disabled"), None)
		self.assertIsNotNone(field, "URY Room must define a `disabled` field")
		self.assertEqual(field["fieldtype"], "Check")
		self.assertEqual(field["default"], "0")
		self.assertEqual(cint(field["in_list_view"]), 1)
		self.assertIn("disabled", meta["field_order"])
