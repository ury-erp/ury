import json
import unittest
from unittest.mock import MagicMock, patch

import frappe

from ury.ury.api import pos_register

MODULE = "ury.ury.api.pos_register"


def _tile(**changes):
	return {"type": "item", "id": "Soup", "size": "1x1", "color": "teal", **changes}


def _layout(tiles=None, **changes):
	return {
		"version": 1,
		"tiles": [_tile()] if tiles is None else tiles,
		"courseOrder": ["Starters"],
		**changes,
	}


class _PosRegisterTest(unittest.TestCase):
	def start_patch(self, name, **kwargs):
		patcher = patch(f"{MODULE}.{name}", **kwargs)
		self.addCleanup(patcher.stop)
		return patcher.start()

	def setUp(self):
		self.frappe = self.start_patch("frappe")
		self.frappe.PermissionError = frappe.PermissionError
		self.frappe.ValidationError = frappe.ValidationError

		def throw(message, exc=frappe.ValidationError):
			raise exc(message)

		self.frappe.throw.side_effect = throw
		self.start_patch("_", new=lambda text: text)
		self.profile = MagicMock(branch="Branch A", company="Company A", currency="INR")
		self.frappe.get_doc.return_value = self.profile
		self.start_patch("getBranch", return_value="Branch A")


class TestSaveTileLayout(_PosRegisterTest):
	def setUp(self):
		super().setUp()
		self.frappe.get_roles.return_value = ["URY Manager"]

	def save(self, layout):
		return pos_register.save_pos_tile_layout("POS-A", layout)

	def test_stores_and_returns_the_layout(self):
		layout = _layout()
		self.assertEqual(self.save(json.dumps(layout)), layout)
		doctype, name, field, text = self.frappe.db.set_value.call_args.args
		self.assertEqual((doctype, name, field), ("POS Profile", "POS-A", "custom_pos_tile_layout"))
		self.assertEqual(json.loads(text), layout)

	def test_tile_without_colour_is_accepted(self):
		tile = {"type": "course", "id": "Starters", "size": "2x2"}
		self.assertEqual(self.save(_layout([tile]))["tiles"], [tile])

	def test_cashier_cannot_save(self):
		self.frappe.get_roles.return_value = ["URY Cashier"]
		with self.assertRaises(frappe.PermissionError):
			self.save(_layout())
		self.frappe.db.set_value.assert_not_called()

	def test_other_branch_is_refused(self):
		self.profile.branch = "Branch B"
		with self.assertRaises(frappe.PermissionError):
			self.save(_layout())
		self.frappe.db.set_value.assert_not_called()

	def test_bad_layouts_are_refused(self):
		bad = [
			"not json",
			[],
			_layout(version=2),
			_layout(extra=1),
			_layout(tiles="x"),
			_layout([_tile()] * 201),
			_layout([_tile(type="link")]),
			_layout([_tile(id="")]),
			_layout([_tile(size="3x3")]),
			_layout([_tile(color="#ff0000")]),
			_layout([_tile(label="x")]),
			_layout(courseOrder=[1]),
			json.dumps(_layout()) + " " * (64 * 1024),
			_layout([_tile(id="x" * 140)] * 200, courseOrder=["y" * 140] * 300),
		]
		for layout in bad:
			with self.subTest(layout=str(layout)[:80]):
				with self.assertRaises(frappe.ValidationError):
					self.save(layout)
		self.frappe.db.set_value.assert_not_called()


class TestPreviewOrderTotals(_PosRegisterTest):
	def setUp(self):
		super().setUp()
		self.values = {
			"Price List": "PL-Menu",
			"URY Menu": "Menu A",
			"URY Table": "Branch A",
			"Aggregator Settings": "PL-Aggregator",
			"Branch": 1,
		}
		self.frappe.db.get_value.side_effect = lambda doctype, *args, **kwargs: self.values[doctype]
		self.settings = self.start_patch(
			"get_branch_settings", return_value={"custom_default_tax_template": "GST"}
		)
		self.start_patch("get_branch_menu", return_value="Menu A")
		self.start_patch("_resolve_menu_for_sync", return_value="Menu A")
		self.default_customer = self.start_patch("resolve_default_customer", return_value="Walk-in")
		self.price = self.start_patch(
			"price_items_for_invoice", return_value=[{"item_code": "Soup", "qty": 2, "rate": 100}]
		)
		self.invoice = MagicMock(
			net_total=200,
			total_taxes_and_charges=10,
			grand_total=210,
			rounded_total=210,
			taxes=[MagicMock(description="GST 5%", tax_amount=10)],
		)
		self.frappe.new_doc.return_value = self.invoice

	def preview(self, **kwargs):
		args = {"pos_profile": "POS-A", "items": [{"item": "Soup", "qty": 2}], "order_type": "Take Away"}
		return pos_register.preview_order_totals(**{**args, **kwargs})

	def assert_nothing_written(self):
		for method in ("insert", "save", "submit", "db_insert"):
			getattr(self.invoice, method).assert_not_called()
		self.frappe.db.set_value.assert_not_called()
		self.frappe.db.commit.assert_not_called()

	def test_returns_server_totals_and_rolls_back(self):
		result = self.preview(items=json.dumps([{"item": "Soup", "qty": 2}]))
		self.assertEqual(
			result,
			{
				"net_total": 200,
				"taxes": [{"description": "GST 5%", "amount": 10}],
				"total_taxes": 10,
				"grand_total": 210,
				"rounded_total": 210,
			},
		)
		self.price.assert_called_once_with(
			[{"item": "Soup", "qty": 2}], "PL-Menu", "POS-A", "Branch A", "Menu A"
		)
		self.invoice.set_missing_values.assert_called_once_with(for_validate=True)
		self.invoice.calculate_taxes_and_totals.assert_called_once_with()
		self.assertEqual(self.invoice.customer, "Walk-in")
		self.assertEqual(self.invoice.taxes_and_charges, "GST")
		self.frappe.db.rollback.assert_called_once_with(save_point="ury_preview_totals")
		self.assert_nothing_written()

	def test_rolls_back_when_pricing_fails(self):
		self.price.side_effect = frappe.ValidationError("no price")
		with self.assertRaises(frappe.ValidationError):
			self.preview()
		self.frappe.db.rollback.assert_called_once_with(save_point="ury_preview_totals")

	def test_untaxed_aggregator_uses_its_price_list(self):
		self.values["Branch"] = 1  # custom_no_taxes
		self.preview(order_type="Aggregators", customer="Agg", aggregator_id="42")
		self.assertEqual(self.price.call_args.args[1], "PL-Aggregator")
		self.assertIsNone(self.invoice.taxes_and_charges)
		self.assertEqual(self.invoice.custom_aggregator_id, "42")
		self.default_customer.assert_not_called()

	def test_empty_cart_is_zero(self):
		self.assertEqual(self.preview(items=[])["grand_total"], 0)
		self.frappe.new_doc.assert_not_called()

	def test_other_branch_profile_or_table_is_refused(self):
		self.values["URY Table"] = "Branch B"
		with self.assertRaises(frappe.PermissionError):
			self.preview(table="T1", order_type="Dine In")
		self.profile.branch = "Branch B"
		with self.assertRaises(frappe.PermissionError):
			self.preview()
		self.frappe.new_doc.assert_not_called()


class TestDeliveryRider(_PosRegisterTest):
	def setUp(self):
		super().setUp()
		self.doc = MagicMock(branch="Branch A", docstatus=0, order_type="Delivery")
		self.doc.name = "INV-1"
		self.frappe.get_doc.return_value = self.doc
		self.frappe.has_permission.return_value = True
		self.frappe.db.sql.return_value = [{"name": "rider@example.com", "full_name": "Rider"}]
		self.access = self.start_patch("_enforce_order_access")

	def test_riders_are_the_enabled_users_of_the_branch(self):
		self.assertEqual(pos_register.get_delivery_riders(), self.frappe.db.sql.return_value)
		query, values = self.frappe.db.sql.call_args.args
		self.assertIn("u.enabled = 1", query)
		self.assertEqual(values, ("Branch A",))

	def test_assigns_and_clears_without_touching_modified(self):
		pos_register.set_delivery_rider("INV-1", "rider@example.com")
		self.doc.db_set.assert_called_with(
			"custom_delivery_rider", "rider@example.com", update_modified=False
		)
		pos_register.set_delivery_rider("INV-1", "")
		self.doc.db_set.assert_called_with("custom_delivery_rider", None, update_modified=False)

	def assert_refused(self, exception, rider="rider@example.com"):
		with self.assertRaises(exception):
			pos_register.set_delivery_rider("INV-1", rider)
		self.doc.db_set.assert_not_called()

	def test_other_branch_is_refused(self):
		self.doc.branch = "Branch B"
		self.assert_refused(frappe.PermissionError)

	def test_no_write_permission_is_refused(self):
		self.frappe.has_permission.return_value = False
		self.assert_refused(frappe.PermissionError)

	def test_settled_or_non_delivery_bills_are_refused(self):
		self.doc.docstatus = 1
		self.assert_refused(frappe.ValidationError)
		self.doc.docstatus, self.doc.order_type = 0, "Take Away"
		self.assert_refused(frappe.ValidationError)

	def test_order_access_is_required(self):
		self.access.side_effect = frappe.PermissionError
		self.assert_refused(frappe.PermissionError)
		self.access.assert_called_once_with(self.doc, require_modify=True)

	def test_user_outside_the_branch_is_refused(self):
		self.assert_refused(frappe.ValidationError, rider="other@example.com")


class TestLoyaltyInfo(_PosRegisterTest):
	def setUp(self):
		super().setUp()
		self.frappe.db.get_value.return_value = "Points"
		self.details = self.start_patch(
			"get_loyalty_program_details_with_points",
			return_value=frappe._dict(
				company="Company A", loyalty_points=100, conversion_factor=0.5, expense_account="Loyalty"
			),
		)

		self.redeemable = self.start_patch("get_redeemable_loyalty_points", return_value=100)

	def info(self, total=None):
		return pos_register.get_loyalty_info("Cust", "Company A", total)

	def test_balance_and_maximum(self):
		self.assertEqual(self.info()["max_redeemable_points"], 100)
		capped = self.info("20.25")
		self.assertEqual(capped["max_redeemable_points"], 40)
		self.assertEqual(capped["max_redeemable_amount"], 20)
		self.assertEqual(capped["points"], 100)

	def test_points_the_till_cannot_deduct_are_not_offered(self):
		self.redeemable.return_value = 0
		answer = self.info()
		self.assertEqual((answer["points"], answer["max_redeemable_points"]), (100, 0))

	def test_customer_without_a_programme(self):
		self.frappe.db.get_value.return_value = None
		self.assertIsNone(self.info()["loyalty_program"])
		self.details.assert_not_called()

	def test_programme_of_another_company(self):
		self.details.return_value.company = "Company B"
		self.assertEqual(self.info()["points"], 0)


class TestPreviewBillDiscount(_PosRegisterTest):
	def setUp(self):
		super().setUp()
		self.doc = MagicMock(
			branch="Branch A",
			docstatus=0,
			pos_profile="Profile A",
			discount_amount=10,
			net_total=90,
			total_taxes_and_charges=4.5,
			grand_total=94.5,
			rounded_total=95,
		)
		self.frappe.get_doc.return_value = self.doc
		self.frappe.has_permission.return_value = True
		self.access = self.start_patch("_enforce_order_access")
		self.merged = self.start_patch("_is_merged_bill", return_value=False)
		self.validate = self.start_patch("_validate_additional_discount", return_value=10)
		self.apply = self.start_patch("_apply_invoice_discount")
		self.start_patch("apply_staff_discount_policy")

	def preview(self):
		return pos_register.preview_bill_discount("INV-1", "amount", "10")

	def assert_refused(self, exception):
		with self.assertRaises(exception):
			self.preview()
		self.apply.assert_not_called()

	def test_returns_totals_without_saving(self):
		self.assertEqual(
			self.preview(),
			{
				"discount_amount": 10,
				"net_total": 90,
				"total_taxes": 4.5,
				"grand_total": 94.5,
				"rounded_total": 95,
			},
		)
		self.validate.assert_called_once_with("10", "Profile A", "amount")
		self.apply.assert_called_once_with(
			self.doc, 10, "amount", self.frappe.get_cached_doc.return_value, True
		)
		self.doc.save.assert_not_called()
		self.doc.db_set.assert_not_called()

	def test_other_branch_is_refused(self):
		self.doc.branch = "Branch B"
		self.assert_refused(frappe.PermissionError)

	def test_order_access_is_required(self):
		self.access.side_effect = frappe.PermissionError
		self.assert_refused(frappe.PermissionError)

	def test_merged_bill_is_refused(self):
		self.merged.return_value = True
		self.assert_refused(frappe.ValidationError)

	def test_settled_bill_is_refused(self):
		self.doc.docstatus = 1
		self.assert_refused(frappe.ValidationError)

	def test_discount_permission_is_enforced(self):
		self.validate.side_effect = frappe.PermissionError
		self.assert_refused(frappe.PermissionError)
