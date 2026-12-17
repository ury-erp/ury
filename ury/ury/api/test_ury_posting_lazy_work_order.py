# Copyright (c) 2026, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""tracks/sa-defer-mto-work-orders: Work Orders are created by an after-commit
job, so a posting can look for its Work Order before the job has run. Both
lookups (`_resolve_work_order_for_item` for a single item and
`_work_order_for_child` for a bundle child) must then create the missing Work
Order themselves, idempotently, instead of posting the Manufacture Stock
Entry without its link -- but only when the item has an active BOM, so an
item without one does not log a new "No active BOM" error on every posting."""

from unittest.mock import patch

from frappe.tests.utils import FrappeTestCase

from ury.ury.api.ury_fulfilment_posting_service import (
	_ensure_work_order_created,
	_resolve_work_order_for_item,
	_work_order_for_child,
)

MODULE = "ury.ury.api.ury_fulfilment_posting_service"
WO_SERVICE = "ury.ury.api.ury_mto_work_order_service"
PAYLOAD = {"kot_item": "ROW-1", "fg_item_code": "ITEM-MTO", "branch": "Branch A"}


def _get_value(link, wo_row=None):
	"""frappe.db.get_value stand-in. `link` is the KOT item's Work Order link, `wo_row`
	the Work Order row found by (kot item, production item)."""

	def get_value(doctype, name, field=None, *args, **kwargs):
		if doctype == "URY KOT Items" and field == "custom_ury_work_order":
			return link()
		if doctype == "URY KOT Items" and field == "parent":
			return "KOT-1"
		if doctype == "URY KOT" and field == "branch":
			return "Branch A"
		if doctype == "URY Item Production Configuration":
			return "BOM-CFG"
		if doctype == "Work Order" and field == "bom_no":
			return "BOM-1"
		if doctype == "Work Order" and isinstance(field, list):
			return wo_row() if wo_row else None
		if doctype == "Work Order" and field == "production_item":
			return "ITEM-MTO"
		return None

	return get_value


class TestResolveWorkOrderForItem(FrappeTestCase):
	def _run(self, link, bom="BOM-1", create_side_effect=None):
		with patch(f"{MODULE}.frappe.get_meta") as meta, patch(
			f"{MODULE}.frappe.db.get_value", side_effect=_get_value(link)
		), patch(f"{WO_SERVICE}._resolve_bom", return_value=bom) as resolve_bom, patch(
			f"{WO_SERVICE}.create_work_orders_for_kot", side_effect=create_side_effect
		) as create_wo, patch(f"{MODULE}.frappe.log_error") as log_error:
			meta.return_value.has_field.return_value = True
			result = _resolve_work_order_for_item(dict(PAYLOAD))
		return result, create_wo, resolve_bom, log_error

	def test_missing_link_creates_work_order_for_kot_then_returns_it(self):
		state = {"created": False}
		result, create_wo, resolve_bom, _ = self._run(
			lambda: "WO-1" if state["created"] else None,
			create_side_effect=lambda kot: state.update(created=True),
		)

		resolve_bom.assert_called_once_with("ITEM-MTO", "BOM-CFG")
		create_wo.assert_called_once_with("KOT-1")
		self.assertEqual(result, ("WO-1", "BOM-1"))

	def test_existing_link_does_not_call_creation(self):
		result, create_wo, resolve_bom, _ = self._run(lambda: "WO-1")

		resolve_bom.assert_not_called()
		create_wo.assert_not_called()
		self.assertEqual(result, ("WO-1", "BOM-1"))

	def test_item_without_active_bom_skips_creation_and_logs_nothing(self):
		result, create_wo, _, log_error = self._run(lambda: None, bom=None)

		create_wo.assert_not_called()
		log_error.assert_not_called()
		self.assertEqual(result, (None, None))

	def test_still_missing_after_creation_returns_none(self):
		result, create_wo, _, _ = self._run(lambda: None)

		create_wo.assert_called_once_with("KOT-1")
		self.assertEqual(result, (None, None))


class TestWorkOrderForChild(FrappeTestCase):
	def _run(self, wo_row, bom="BOM-1", create_side_effect=None):
		with patch(f"{MODULE}.frappe.get_meta") as meta, patch(
			f"{MODULE}.frappe.db.get_value", side_effect=_get_value(lambda: None, wo_row)
		), patch(f"{WO_SERVICE}._resolve_bom", return_value=bom), patch(
			f"{WO_SERVICE}.create_work_orders_for_kot", side_effect=create_side_effect
		) as create_wo:
			meta.return_value.has_field.return_value = True
			result = _work_order_for_child("ROW-1", "CHILD-MTO")
		return result, create_wo

	def test_existing_child_work_order_is_returned_without_creating(self):
		from frappe import _dict

		result, create_wo = self._run(lambda: _dict(name="WO-C", bom_no="BOM-C"))

		create_wo.assert_not_called()
		self.assertEqual(result, ("WO-C", "BOM-C"))

	def test_missing_child_work_order_is_created_then_returned(self):
		from frappe import _dict

		state = {"created": False}
		result, create_wo = self._run(
			lambda: _dict(name="WO-C", bom_no="BOM-C") if state["created"] else None,
			create_side_effect=lambda kot: state.update(created=True),
		)

		create_wo.assert_called_once_with("KOT-1")
		self.assertEqual(result, ("WO-C", "BOM-C"))

	def test_child_without_active_bom_is_not_created(self):
		result, create_wo = self._run(lambda: None, bom=None)

		create_wo.assert_not_called()
		self.assertEqual(result, (None, None))


class TestEnsureWorkOrderCreated(FrappeTestCase):
	def test_no_fg_item_or_kot_item_does_nothing(self):
		with patch(f"{WO_SERVICE}.create_work_orders_for_kot") as create_wo:
			_ensure_work_order_created(None, "ITEM")
			_ensure_work_order_created("ROW-1", None)
		create_wo.assert_not_called()

	def test_creation_error_is_logged_not_raised(self):
		with patch(f"{MODULE}.frappe.db.get_value", side_effect=_get_value(lambda: None)), patch(
			f"{WO_SERVICE}._resolve_bom", return_value="BOM-1"
		), patch(f"{WO_SERVICE}.create_work_orders_for_kot", side_effect=Exception("db gone")), patch(
			f"{MODULE}.frappe.log_error"
		) as log_error:
			_ensure_work_order_created("ROW-1", "ITEM-MTO")

		log_error.assert_called_once()
