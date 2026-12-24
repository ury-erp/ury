from unittest.mock import call, patch

from frappe.tests import IntegrationTestCase

from ury.ury.api.table_occupancy import (
	TABLE_OCCUPANCY_EVENT,
	publish_table_occupancy_update,
	publish_table_occupancy_updates,
)
from ury.ury.api.test_realtime import direct_publish


@patch("ury.ury.api.table_occupancy.publish_to_branch", new=direct_publish)
class TestTableOccupancy(IntegrationTestCase):
	@patch("ury.ury.api.table_occupancy.frappe.publish_realtime")
	@patch("ury.ury.api.table_occupancy.frappe.db.get_value")
	def test_publishes_after_commit_with_frontend_payload(self, get_value, publish):
		get_value.return_value = {
			"name": "T1",
			"occupied": 1,
			"latest_invoice_time": "11:32:10.269023",
			"restaurant_room": "Ground Floor",
			"branch": "URY",
			"disabled": 0,
		}

		publish_table_occupancy_update("T1")

		publish.assert_called_once_with(
			TABLE_OCCUPANCY_EVENT,
			get_value.return_value,
			after_commit=True,
		)

	@patch("ury.ury.api.table_occupancy.frappe.publish_realtime")
	@patch("ury.ury.api.table_occupancy.frappe.db.get_value")
	def test_missing_or_empty_tables_do_not_publish(self, get_value, publish):
		publish_table_occupancy_update(None)
		get_value.return_value = None
		publish_table_occupancy_update("Missing")

		get_value.assert_called_once()
		publish.assert_not_called()

	@patch("ury.ury.api.table_occupancy.frappe.publish_realtime")
	@patch("ury.ury.api.table_occupancy.frappe.db.get_value")
	def test_bulk_publish_deduplicates_and_preserves_order(self, get_value, publish):
		get_value.side_effect = [{"name": "T2"}, {"name": "T1"}]

		publish_table_occupancy_updates(["T2", "T1", "T2", None])

		self.assertEqual(
			get_value.call_args_list,
			[
				call(
					"URY Table",
					"T2",
					[
						"name",
						"occupied",
						"latest_invoice_time",
						"restaurant_room",
						"branch",
						"disabled",
					],
					as_dict=True,
				),
				call(
					"URY Table",
					"T1",
					[
						"name",
						"occupied",
						"latest_invoice_time",
						"restaurant_room",
						"branch",
						"disabled",
					],
					as_dict=True,
				),
			],
		)
		self.assertEqual(publish.call_count, 2)
