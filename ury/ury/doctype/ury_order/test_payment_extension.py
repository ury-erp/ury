"""Payment dialog extension points: `ury_payment_panels` (boot) and `ury_make_invoice_extension` (make_invoice).

With nothing registered both are inert: the boot list is empty and make_invoice behaves exactly as before.
"""

from contextlib import ExitStack
from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.doctype.ury_order import test_ury_order_billing as billing
from ury.ury.doctype.ury_order.ury_order import make_invoice
from ury.www.pos import get_payment_panels

MODULE = "ury.ury.doctype.ury_order.ury_order"
PANELS = "ury.www.pos"


def _hooks(**registered):
	return lambda key, *a, **kw: registered.get(key, [])


class TestPaymentPanels(FrappeTestCase):
	def _panels(self, entries, fns):
		with patch(f"{PANELS}.frappe.get_hooks", side_effect=_hooks(ury_payment_panels=entries)), patch(
			f"{PANELS}.frappe.get_attr", side_effect=lambda path: fns[path]
		):
			return get_payment_panels()

	def test_nothing_registered_gives_an_empty_list(self):
		self.assertEqual(self._panels([], {}), [])

	def test_a_registered_panel_is_listed(self):
		fn = lambda: {"name": "demo", "script": "/assets/demo/panel.js"}  # noqa: E731
		self.assertEqual(self._panels(["demo.panel"], {"demo.panel": fn}), [{"name": "demo", "script": "/assets/demo/panel.js"}])

	def test_opt_out_bad_script_and_broken_entries_are_skipped(self):
		def broken():
			raise RuntimeError("boom")

		fns = {
			"a": lambda: None,
			"b": lambda: {"name": "x", "script": "https://elsewhere.example/x.js"},
			"c": lambda: {"name": "y", "script": "/assets/../etc/y.js"},
			"d": broken,
		}
		with patch(f"{PANELS}.frappe.log_error") as log:
			self.assertEqual(self._panels(list(fns), fns), [])
		log.assert_called_once()


class TestMakeInvoiceExtension(FrappeTestCase):
	_invoice = billing.TestMakeInvoice._invoice

	def _run(self, invoice, hooks, attrs=None, get_attr=None, **kwargs):
		with ExitStack() as stack:
			stack.enter_context(patch(f"{MODULE}.get_order_invoice", return_value=invoice))
			stack.enter_context(patch(f"{MODULE}._get_closing_user", return_value="cashier@example.com"))
			stack.enter_context(patch(f"{MODULE}.frappe.get_value", return_value="Dine In"))
			stack.enter_context(patch(f"{MODULE}.frappe.get_hooks", side_effect=_hooks(**hooks)))
			stack.enter_context(patch(f"{MODULE}.frappe.get_attr", get_attr or MagicMock(side_effect=lambda p: (attrs or {})[p])))
			stack.enter_context(
				patch(
					f"{MODULE}.frappe.get_cached_doc",
					return_value=frappe._dict(company="Test Company", currency="USD", apply_discount_on="Grand Total"),
				)
			)
			return make_invoice(
				customer="Walk In",
				payments=[{"mode_of_payment": "Cash", "amount": 250}],
				cashier="cashier@example.com",
				pos_profile="Test Profile",
				owner="cashier@example.com",
				table="T1",
				submit_invoice=0,
				**kwargs,
			)

	def test_nothing_registered_changes_nothing(self):
		plain = self._invoice()
		with_payload = self._invoice()
		get_attr = MagicMock()
		res_plain = self._run(plain, {}, {})
		res_payload = self._run(with_payload, {}, get_attr=get_attr, extension_payload={"anything": 1})
		self.assertEqual(res_plain, res_payload)
		self.assertEqual(res_plain, {"name": plain.name, "status": "Draft"})
		self.assertEqual([(p.mode_of_payment, p.amount) for p in plain.payments], [("Cash", 250)])
		self.assertEqual([(p.mode_of_payment, p.amount) for p in with_payload.payments], [("Cash", 250)])
		plain.save.assert_called_once()
		with_payload.save.assert_called_once()
		get_attr.assert_not_called()

	def test_a_registered_hook_gets_the_invoice_and_the_payload_before_save(self):
		invoice = self._invoice()
		seen = []
		invoice.save.side_effect = lambda: seen.append("saved")
		hook = lambda inv, payload: seen.append((inv, payload))  # noqa: E731
		self._run(
			invoice,
			{"ury_make_invoice_extension": ["demo.hook"]},
			{"demo.hook": hook},
			extension_payload='{"demo": {"ok": true}}',
		)
		self.assertEqual(seen, [(invoice, {"demo": {"ok": True}}), "saved"])

	def test_a_hook_can_refuse_the_payment(self):
		invoice = self._invoice()

		def refuse(inv, payload):
			frappe.throw("not allowed")

		with self.assertRaises(frappe.ValidationError):
			self._run(invoice, {"ury_make_invoice_extension": ["demo.hook"]}, {"demo.hook": refuse})
		invoice.save.assert_not_called()
