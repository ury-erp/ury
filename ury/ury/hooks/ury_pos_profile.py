import frappe
from frappe import _, msgprint

from ury.ury_pos.default_customer import validate_order_type_customers


def validate(doc, method):
    validate_bill_check(doc, method)
    validate_cost_center(doc, method)
    validate_order_type_customers(doc, method)
    validate_exclude_production_units_from_kot_print(doc, method)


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
