# Copyright (c) 2023, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

from collections import Counter

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from ury.ury.api.ury_kot_notification import create_system_notification, get_users_with_role
from ury.ury.api.ury_kot_routing import items_missing_production_unit
from ury.ury.doctype.alert_settings.alert_settings import get_alert_rule
from ury.ury.utils.menu_price import GENERAL_PRICE_FIELDS, get_stock_uoms, is_general_price


class URYMenu(Document):
    def validate(self):
        self.validate_unique_items()

        for d in self.items:
            if not d.rate:
                d.rate = frappe.db.get_value("Item", d.item, "standard_rate")

        self.notify_newly_blocked_items()

    def validate_unique_items(self):
        """An item may appear once per menu: its menu price is one Item Price."""
        counts = Counter(d.item for d in self.items if d.item)
        duplicates = sorted(item for item, count in counts.items() if count > 1)
        if not duplicates:
            return

        frappe.throw(
            _("Each item can be on a menu only once. Remove the extra rows for: {0}").format(
                ", ".join(frappe.bold(item) for item in duplicates)
            ),
            title=_("Duplicate Items"),
        )

    def notify_newly_blocked_items(self):
        """Ported from grillax's `product_block_notification.js`.

        Detects URY Menu Item rows whose `disabled` flag transitioned to
        checked on this save (not rows that were already disabled) and, if
        the 'Product Block' Alert Rule is enabled for this menu's branch,
        notifies the configured roles that the item(s) were blocked.
        """
        if self.is_new():
            return

        before_save = self.get_doc_before_save()
        if not before_save:
            return

        previously_disabled = {d.name: d.disabled for d in before_save.items}

        newly_blocked = [
            d.item_name or d.item
            for d in self.items
            if d.disabled and not previously_disabled.get(d.name)
        ]

        if not newly_blocked:
            return

        try:
            self._send_product_block_notification(newly_blocked)
        except Exception:
            frappe.log_error(
                title="Product Block Notification Failed",
                message=frappe.get_traceback(),
            )

    def _send_product_block_notification(self, blocked_item_names):
        alert_rule = get_alert_rule("Product Block", branch=self.branch)
        if not alert_rule:
            return

        notify_roles = alert_rule.get("notify_roles")
        if not notify_roles:
            return

        subject = f"Item(s) Blocked - {self.name}"
        message = (
            f"The following item(s) on menu {self.name} have been marked "
            f"unavailable: {', '.join(blocked_item_names)}"
        )

        for role in notify_roles:
            role_name = role.get("role") if isinstance(role, dict) else getattr(role, "role", role)
            if not role_name:
                continue
            users = get_users_with_role(role_name, branch=self.branch)
            for user in users:
                create_system_notification(message, user.name, subject)

    def on_update(self):
        """Sync Price List"""
        self.make_price_list()
        self.warn_items_missing_production_unit()

    def warn_items_missing_production_unit(self):
        """Tell the user which active dishes would be billed but never reach a kitchen."""
        active_items = [d.item for d in self.items if not d.disabled]
        missing = items_missing_production_unit(active_items, self.branch)
        if not missing:
            return

        items_by_group = {}
        for item in frappe.get_all(
            "Item",
            filters={"name": ["in", missing]},
            fields=["item_name", "item_group"],
            order_by="item_group, item_name",
        ):
            items_by_group.setdefault(item.item_group, []).append(item.item_name)

        intro = _(
            "These items will be billed but not sent to any kitchen in branch {0}. "
            "Add their Item Group to a URY Production Unit."
        ).format(frappe.bold(frappe.utils.escape_html(self.branch)))
        rows = [
            f"{frappe.bold(frappe.utils.escape_html(group))}: "
            f"{frappe.utils.escape_html(', '.join(names))}"
            for group, names in items_by_group.items()
        ]
        frappe.msgprint(
            f"{intro}<br><br>{'<br>'.join(rows)}",
            title=_("Items Without a Kitchen"),
            indicator="orange",
        )

    def on_trash(self):
        """clear prices"""
        self.clear_item_price()

    def clear_item_price(self, price_list=None):
        """clear all item prices for this menu"""
        if not price_list:
            price_list = self.get_price_list().name
        frappe.db.sql("delete from `tabItem Price` where price_list = %s", price_list)

    def make_price_list(self):
        """Sync the menu's Item Prices with the menu rows instead of rebuilding them."""
        price_list = self.get_price_list()
        self.db_set("price_list", price_list.name)

        removed_items = self.get_removed_items()
        own_prices = self.get_own_item_prices(
            price_list.name, {d.item for d in self.items} | removed_items
        )
        for d in self.items:
            own_price = own_prices.get(d.item)
            if not own_price:
                frappe.get_doc(
                    dict(
                        doctype="Item Price",
                        price_list=price_list.name,
                        item_code=d.item,
                        price_list_rate=d.rate,
                    )
                ).insert()
            elif flt(own_price.price_list_rate) != flt(d.rate):
                item_price = frappe.get_doc("Item Price", own_price.name)
                item_price.price_list_rate = d.rate
                item_price.save()

        for item in removed_items:
            own_price = own_prices.get(item)
            if own_price:
                frappe.delete_doc("Item Price", own_price.name, ignore_permissions=True)

    def get_removed_items(self):
        """Items on the menu before this save that are not on it any more."""
        before_save = self.get_doc_before_save()
        if not before_save:
            return set()

        before_items = {d.item for d in before_save.items}
        return before_items - {d.item for d in self.items}

    def get_own_item_prices(self, price_list, items):
        """Return ``{item_code: Item Price row}`` for the menu's own price of each item.

        Own means a general price (`is_general_price`) without an end date. The
        latest valid_from wins, rows without one last.
        """
        if not items:
            return {}

        rows = frappe.get_all(
            "Item Price",
            filters={"price_list": price_list},
            fields=["name", "item_code", "price_list_rate", *GENERAL_PRICE_FIELDS],
        )
        stock_uoms = get_stock_uoms(items)

        own_prices = {}
        for row in sorted(rows, key=_valid_from_rank, reverse=True):
            if row.item_code not in items or row.valid_upto:
                continue
            if is_general_price(row, stock_uoms.get(row.item_code)):
                own_prices.setdefault(row.item_code, row)
        return own_prices

    def get_price_list(self):
        """Create price list for menu if missing"""
        price_list_name = frappe.db.get_value(
            "Price List", dict(restaurant_menu=self.name)
        )
        if price_list_name:
            price_list = frappe.get_doc("Price List", price_list_name)
        else:
            price_list = frappe.new_doc("Price List")
            price_list.restaurant_menu = self.name
            price_list.price_list_name = self.name

        price_list.enabled = 1
        price_list.selling = 1
        price_list.save()

        return price_list


def _valid_from_rank(row):
    """Sort key: rows with a valid_from first, later dates before earlier ones."""
    return (row.valid_from is not None, str(row.valid_from or ""))
