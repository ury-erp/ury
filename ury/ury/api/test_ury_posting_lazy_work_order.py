import unittest
from unittest.mock import patch

from ury.ury.api.ury_fulfilment_posting_service import _resolve_work_order_for_item


MODULE = "ury.ury.api.ury_fulfilment_posting_service"
MTO_MODULE = "ury.ury.api.ury_mto_work_order_service"


class TestPostingLazyWorkOrder(unittest.TestCase):
	def _payload(self):
		return {
			"kot": "KOT-1",
			"kot_item": "KOT-ITEM-1",
			"fg_item_code": "ITEM-MTO",
			"branch": "Branch A",
		}

	def test_missing_work_order_is_created_before_posting(self):
		def get_value(doctype, filters, fieldname=None, **kwargs):
			if doctype == "URY KOT Items":
				return "WO-NEW" if get_value.created else None
			if doctype == "URY Item Production Configuration":
				return "BOM-CONFIGURED"
			if doctype == "Work Order":
				return "BOM-NEW"
			return None

		get_value.created = False

		def create_work_orders(kot_name):
			get_value.created = True

		with patch(f"{MODULE}.frappe.get_meta") as mock_meta, patch(
			f"{MODULE}.frappe.db.get_value", side_effect=get_value
		), patch(f"{MTO_MODULE}._resolve_bom", return_value="BOM-NEW") as mock_resolve_bom, patch(
			f"{MTO_MODULE}.create_work_orders_for_kot", side_effect=create_work_orders
		) as mock_create:
			mock_meta.return_value.has_field.return_value = True
			result = _resolve_work_order_for_item(self._payload())

		self.assertEqual(result, ("WO-NEW", "BOM-NEW"))
		mock_resolve_bom.assert_called_once_with("ITEM-MTO", "BOM-CONFIGURED")
		mock_create.assert_called_once_with("KOT-1")

	def test_item_without_active_bom_skips_creation(self):
		with patch(f"{MODULE}.frappe.get_meta") as mock_meta, patch(
			f"{MODULE}.frappe.db.get_value", return_value=None
		), patch(f"{MTO_MODULE}._resolve_bom", return_value=None), patch(
			f"{MTO_MODULE}.create_work_orders_for_kot"
		) as mock_create, patch(f"{MODULE}.frappe.log_error") as mock_log_error:
			mock_meta.return_value.has_field.return_value = True
			result = _resolve_work_order_for_item(self._payload())

		self.assertEqual(result, (None, None))
		mock_create.assert_not_called()
		mock_log_error.assert_not_called()
