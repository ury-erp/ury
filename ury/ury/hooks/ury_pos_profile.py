import frappe
from frappe import _, msgprint

from ury.ury.class_overrides.sales_invoice import is_valid_pos_discount_account
from ury.ury_pos.default_customer import validate_order_type_customers


def validate(doc, method):
    validate_bill_check(doc, method)
    validate_cost_center(doc, method)
    validate_order_type_customers(doc, method)
    validate_exclude_production_units_from_kot_print(doc, method)
    validate_cash_discount_account(doc, method)
    validate_discount_limits(doc, method)


def validate_discount_limits(doc, method=None):
    """Max Discount % and Max Discount Amount: 0 means no limit."""
    max_pct = frappe.utils.flt(doc.get("custom_max_discount_percentage"))
    max_amount = frappe.utils.flt(doc.get("custom_max_discount_amount"))
    if max_pct < 0 or max_pct > 100:
        frappe.throw(_("Max Discount % must be between 0 and 100."))
    if max_amount < 0:
        frappe.throw(_("Max Discount Amount cannot be negative."))


def validate_cash_discount_account(doc, method=None):
    """Cash Discount Account must be a usable postable account of the POS Profile's company."""
    account = doc.get("cash_discount_account")
    if not account:
        return

    valid, reason = is_valid_pos_discount_account(account, doc.get("company"))
    if not valid:
        frappe.throw(_("Cash Discount Account {0}: {1}").format(account, reason))


def validate_exclude_production_units_from_kot_print(doc, method=None):
    """Excluded units must be production units of this POS Profile."""
    units = {row.production_unit for row in doc.get("custom_exclude_production_units_from_kot_print") or [] if row.production_unit}
    if not units:
        return

    own_units = set(
        frappe.get_all(
            "URY Production Unit",
            filters={"name": ["in", list(units)], "pos_profile": doc.name},
            pluck="name",
        )
    )
    other_units = sorted(units - own_units)
    if other_units:
        frappe.throw(
            _("Exclude Production Units from KOT Print: {0} not linked to POS Profile {1}.").format(
                ", ".join(other_units), doc.name
            )
        )


def validate_bill_check(doc, method):
    if getattr(doc, "printer_settings", None) and isinstance(doc.printer_settings, (list, tuple)):
        for row in doc.printer_settings:
            if hasattr(row, "bill") and hasattr(row, "printer"):
                if not getattr(row, "bill", None) or not getattr(row, "printer", None):
                    msgprint(
                        _(
                            "Either Bill is not enabled / Printer is not selected in Printer Settings."
                        )
                    )
            
def validate_cost_center(doc, method):
    pass
