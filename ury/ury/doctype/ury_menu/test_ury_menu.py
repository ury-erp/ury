# Copyright (c) 2023, Tridz Technologies  and Contributors
# See license.txt

from unittest import mock

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, nowdate

from ury.ury.tests.factories import make_branch, make_customer, make_item


class TestURYMenu(FrappeTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def _make_menu(self, name_suffix, items):
		branch = make_branch()
		doc = frappe.get_doc({
			"doctype": "URY Menu",
			"name": f"TEST-MENU-{name_suffix}",
			"branch": branch.name,
			"enabled": 1,
			"items": items,
		})
		doc.insert(ignore_permissions=True)
		return doc

	def test_validate_autofills_missing_rate_from_item_standard_rate(self):
		item = make_item(standard_rate=123)
		menu = self._make_menu(
			"RATE",
			[{"item": item.item_code, "item_name": item.item_name}],
		)
		self.assertEqual(menu.items[0].rate, 123)

	def test_validate_does_not_override_explicit_rate(self):
		item = make_item(standard_rate=123)
		menu = self._make_menu(
			"RATE2",
			[{"item": item.item_code, "item_name": item.item_name, "rate": 50}],
		)
		self.assertEqual(menu.items[0].rate, 50)

	def test_notify_newly_blocked_items_noop_when_no_alert_rule_configured(self):
		"""Alert Settings has no matching rule by default, so blocking an item
		must not raise or attempt to notify anyone -- get_alert_rule() returns
		None and notify_newly_blocked_items() should just return quietly."""
		item = make_item(standard_rate=10)
		menu = self._make_menu(
			"BLOCK",
			[{"item": item.item_code, "item_name": item.item_name, "disabled": 0}],
		)

		with mock.patch(
			"ury.ury.doctype.ury_menu.ury_menu.create_system_notification"
		) as mock_notify:
			menu.items[0].disabled = 1
			menu.save(ignore_permissions=True)
			mock_notify.assert_not_called()

	def test_notify_newly_blocked_items_skipped_on_new_document(self):
		"""is_new() guard: a freshly-inserted menu with an already-disabled
		item must not attempt notification (nothing "newly" changed)."""
		item = make_item(standard_rate=10)
		with mock.patch(
			"ury.ury.doctype.ury_menu.ury_menu.create_system_notification"
		) as mock_notify:
			self._make_menu(
				"BLOCKNEW",
				[{"item": item.item_code, "item_name": item.item_name, "disabled": 1}],
			)
			mock_notify.assert_not_called()

	def test_on_update_creates_price_list_and_item_price(self):
		item = make_item(standard_rate=10)
		menu = self._make_menu(
			"PRICELIST",
			[{"item": item.item_code, "item_name": item.item_name, "rate": 77}],
		)

		self.assertTrue(menu.price_list)
		self.assertTrue(frappe.db.exists("Price List", menu.price_list))
		item_price_rate = frappe.db.get_value(
			"Item Price",
			{"price_list": menu.price_list, "item_code": item.item_code},
			"price_list_rate",
		)
		self.assertEqual(item_price_rate, 77)

	def test_on_trash_clears_item_prices(self):
		item = make_item(standard_rate=10)
		menu = self._make_menu(
			"TRASH",
			[{"item": item.item_code, "item_name": item.item_name, "rate": 42}],
		)
		price_list_name = menu.price_list
		self.assertTrue(
			frappe.db.exists("Item Price", {"price_list": price_list_name, "item_code": item.item_code})
		)

		frappe.delete_doc("URY Menu", menu.name, force=1, ignore_permissions=True)

		self.assertFalse(
			frappe.db.exists("Item Price", {"price_list": price_list_name, "item_code": item.item_code})
		)

	def _saved_menu_messages(self, suffix, missing):
		item = make_item(standard_rate=10)
		frappe.clear_messages()
		with mock.patch(
			"ury.ury.doctype.ury_menu.ury_menu.items_missing_production_unit",
			side_effect=lambda items, branch: items if missing else [],
		):
			self._make_menu(suffix, [{"item": item.item_code, "item_name": item.item_name}])
		return item, " ".join(m.get("message", "") for m in frappe.get_message_log())

	def test_saving_lists_items_that_reach_no_kitchen(self):
		item, messages = self._saved_menu_messages("NOKITCHEN", missing=True)
		self.assertIn("not sent to any kitchen", messages)
		self.assertIn(item.item_name, messages)
		self.assertIn(item.item_group, messages)

	def test_saving_is_quiet_when_every_item_reaches_a_kitchen(self):
		_item, messages = self._saved_menu_messages("KITCHEN", missing=False)
		self.assertNotIn("not sent to any kitchen", messages)

	def _item_prices(self, menu, item_code):
		return frappe.get_all(
			"Item Price",
			filters={"price_list": menu.price_list, "item_code": item_code},
			fields=["name", "uom", "price_list_rate"],
			order_by="creation asc",
		)

	def _add_item_price(self, menu, item_code, **fields):
		return frappe.get_doc(
			{
				"doctype": "Item Price",
				"price_list": menu.price_list,
				"item_code": item_code,
				"price_list_rate": fields.pop("price_list_rate", 500),
				**fields,
			}
		).insert(ignore_permissions=True).name

	def _box_item(self, standard_rate=10):
		return make_item(standard_rate=standard_rate, uoms=[{"uom": "Box", "conversion_factor": 10}])

	def test_save_without_changes_keeps_item_price_names(self):
		first, second = make_item(standard_rate=10), make_item(standard_rate=20)
		menu = self._make_menu(
			"KEEP",
			[
				{"item": first.item_code, "item_name": first.item_name, "rate": 10},
				{"item": second.item_code, "item_name": second.item_name, "rate": 20},
			],
		)
		names = {code: self._item_prices(menu, code)[0].name for code in (first.item_code, second.item_code)}

		menu.save(ignore_permissions=True)

		for code, name in names.items():
			self.assertEqual([p.name for p in self._item_prices(menu, code)], [name])

	def test_changing_one_rate_updates_only_that_row(self):
		"""The changed rate passes ury_item_price.validate: the menu row is saved before on_update."""
		first, second = make_item(standard_rate=10), make_item(standard_rate=20)
		menu = self._make_menu(
			"RATECHANGE",
			[
				{"item": first.item_code, "item_name": first.item_name, "rate": 10},
				{"item": second.item_code, "item_name": second.item_name, "rate": 20},
			],
		)
		first_name = self._item_prices(menu, first.item_code)[0].name
		second_name = self._item_prices(menu, second.item_code)[0].name

		menu.items[0].rate = 99
		menu.save(ignore_permissions=True)

		first_price = self._item_prices(menu, first.item_code)
		self.assertEqual([(p.name, p.price_list_rate) for p in first_price], [(first_name, 99)])
		second_price = self._item_prices(menu, second.item_code)
		self.assertEqual([(p.name, p.price_list_rate) for p in second_price], [(second_name, 20)])

	def test_hand_added_prices_survive_save(self):
		item = self._box_item()
		other = make_item(standard_rate=10)
		customer = make_customer()
		menu = self._make_menu(
			"HANDADDED",
			[{"item": item.item_code, "item_name": item.item_name, "rate": 10}],
		)
		menu_name = self._item_prices(menu, item.item_code)[0].name
		box_name = self._add_item_price(menu, item.item_code, uom="Box", price_list_rate=90)
		customer_name = self._add_item_price(menu, item.item_code, customer=customer.name)
		dated_name = self._add_item_price(
			menu,
			item.item_code,
			valid_from=add_days(nowdate(), -10),
			valid_upto=add_days(nowdate(), 30),
		)
		off_menu_name = self._add_item_price(menu, other.item_code, price_list_rate=7)

		menu.items[0].rate = 11
		menu.save(ignore_permissions=True)

		self.assertTrue(frappe.db.exists("Item Price", box_name))
		self.assertTrue(frappe.db.exists("Item Price", customer_name))
		self.assertTrue(frappe.db.exists("Item Price", dated_name))
		self.assertTrue(frappe.db.exists("Item Price", off_menu_name))
		self.assertEqual(frappe.db.get_value("Item Price", menu_name, "price_list_rate"), 11)

	def test_removed_item_loses_own_price_but_keeps_hand_added_price(self):
		item = self._box_item()
		other = make_item(standard_rate=10)
		menu = self._make_menu(
			"REMOVE",
			[
				{"item": item.item_code, "item_name": item.item_name, "rate": 10},
				{"item": other.item_code, "item_name": other.item_name, "rate": 10},
			],
		)
		box_name = self._add_item_price(menu, item.item_code, uom="Box", price_list_rate=90)

		menu.items = [d for d in menu.items if d.item != item.item_code]
		menu.save(ignore_permissions=True)

		self.assertEqual([p.name for p in self._item_prices(menu, item.item_code)], [box_name])
		self.assertEqual(len(self._item_prices(menu, other.item_code)), 1)

	def test_new_item_gets_a_price(self):
		item = make_item(standard_rate=10)
		added = make_item(standard_rate=10)
		menu = self._make_menu(
			"NEWITEM",
			[{"item": item.item_code, "item_name": item.item_name, "rate": 10}],
		)

		menu.append("items", {"item": added.item_code, "item_name": added.item_name, "rate": 33})
		menu.save(ignore_permissions=True)

		prices = self._item_prices(menu, added.item_code)
		self.assertEqual([p.price_list_rate for p in prices], [33])

	def test_same_item_twice_is_refused_naming_the_item(self):
		item = make_item(standard_rate=10)
		with self.assertRaises(frappe.ValidationError) as ctx:
			self._make_menu(
				"DUPLICATE",
				[
					{"item": item.item_code, "item_name": item.item_name, "rate": 10},
					{"item": item.item_code, "item_name": item.item_name, "rate": 12},
				],
			)
		self.assertIn(item.item_code, str(ctx.exception))
		self.assertIn("only once", str(ctx.exception))
