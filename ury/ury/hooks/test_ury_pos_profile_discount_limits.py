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
	"validate_cash_discount_account",
)


class TestPosProfileDiscountLimits(FrappeTestCase):
	def run_validate(self, **limits):
		doc = frappe._dict(name="POS-P", company="Ury Co", **limits)
		with ExitStack() as stack:
			for name in OTHER_VALIDATORS:
				stack.enter_context(patch(f"{MODULE}.{name}"))
			validate(doc, None)

	def test_no_limits_pass(self):
		self.run_validate()

	def test_valid_limits_pass(self):
		self.run_validate(custom_max_discount_percentage=10, custom_max_discount_amount=100)

	def test_percentage_above_100_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.run_validate(custom_max_discount_percentage=101)

	def test_negative_limits_are_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self.run_validate(custom_max_discount_percentage=-1)
		with self.assertRaises(frappe.ValidationError):
			self.run_validate(custom_max_discount_amount=-5)
