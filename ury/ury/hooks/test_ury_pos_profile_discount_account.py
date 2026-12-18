from contextlib import ExitStack
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.hooks.ury_pos_profile import validate

MODULE = "ury.ury.hooks.ury_pos_profile"
OTHER_VALIDATORS = (
	"validate_bill_check",
	"validate_cost_center",
	"validate_order_type_customers",
	"validate_exclude_production_units_from_kot_print",
)


class TestPosProfileCashDiscountAccountValidation(FrappeTestCase):
	def run_validate(self, doc, valid=(True, "")):
		with ExitStack() as stack:
			for name in OTHER_VALIDATORS:
				stack.enter_context(patch(f"{MODULE}.{name}"))
			is_valid = stack.enter_context(
				patch(f"{MODULE}.is_valid_pos_discount_account", return_value=valid)
			)
			validate(doc, None)
		return is_valid

	def test_throws_for_invalid_account(self):
		doc = frappe._dict(name="POS-P", company="Ury Co", cash_discount_account="Disc - X")

		with self.assertRaises(frappe.ValidationError) as ctx:
			self.run_validate(doc, valid=(False, "is a group account"))

		self.assertIn("Disc - X", str(ctx.exception))
		self.assertIn("is a group account", str(ctx.exception))

	def test_passes_for_valid_account(self):
		doc = frappe._dict(name="POS-P", company="Ury Co", cash_discount_account="Disc - X")

		is_valid = self.run_validate(doc, valid=(True, ""))

		is_valid.assert_called_once_with("Disc - X", "Ury Co")

	def test_passes_without_account_and_skips_lookup(self):
		doc = frappe._dict(name="POS-P", company="Ury Co", cash_discount_account=None)

		is_valid = self.run_validate(doc)

		is_valid.assert_not_called()
