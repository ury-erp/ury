import frappe


def _set_invoice_order_number(doc, order_number):
    """Write the order number to the database and to `doc` in memory.

    Callers in the same request reuse this in-memory document: `sync_order`
    hands the just-saved invoice to `kot_execute` through `remember_doc`, and
    `create_kot_doc` copies `custom_ury_order_number` into URY KOT `order_no`.
    A database-only write left the first KOT of every new order without an
    order number. Plain `frappe.db.set_value` (not `doc.db_set`) so the
    invoice's `before_change`/`on_change` hooks do not run a second time.
    """
    frappe.db.set_value(
        "POS Invoice",
        doc.name,
        "custom_ury_order_number",
        order_number,
        update_modified=False,
    )
    doc.custom_ury_order_number = order_number


def set_order_number(doc, event):
    pos_profile = doc.pos_profile
    if doc.order_type == "Aggregators":
        last_invoice = frappe.get_value(
            "POS Opening Entry",
            {"pos_profile": pos_profile, "status": "Open"},
            "custom_ury_last_aggregator_invoice",
        )
    else:
        last_invoice = frappe.get_value(
            "POS Opening Entry",
            {"pos_profile": pos_profile, "status": "Open"},
            "custom_ury_last_invoice",
        )
    if last_invoice:
        last_invoice_number = int(last_invoice[-5:])

        current_invoice = doc.name

        current_invoice_number = int(current_invoice[-5:])

        order_number = current_invoice_number - last_invoice_number
        if order_number > 0:
            if doc.order_type == "Aggregators":
                order_number = "AGR - " + str(order_number)
            _set_invoice_order_number(doc, order_number)
        else:
            _set_invoice_order_number(doc, current_invoice_number)
    else:
        pos_open_name = frappe.get_value(
            "POS Opening Entry",
            {"pos_profile": pos_profile, "status": "Open"},
            "name",
        )

        # invoice = frappe.get_last_doc(
        #     "POS Invoice", filters={"pos_profile": doc.pos_profile}
        # )

        if doc.order_type == "Aggregators":
            aggregator_invoice =frappe.get_last_doc(
                "POS Invoice", filters={"pos_profile": doc.pos_profile,"order_type": "Aggregators"}
            )
            aggregator_invoice_number = int(aggregator_invoice.name[-5:])
            aggregator_last_order_number = aggregator_invoice_number - 1
            frappe.db.set_value(
                "POS Opening Entry", pos_open_name, "custom_ury_last_aggregator_invoice", aggregator_last_order_number
            )
        else:
            invoice = frappe.get_last_doc(
                "POS Invoice", filters={"pos_profile": doc.pos_profile,"order_type": ["!=", "Aggregators"]}
            )

            invoice_number = int(invoice.name[-5:])
            last_order_number = invoice_number - 1

            frappe.db.set_value(
                "POS Opening Entry", pos_open_name, "custom_ury_last_invoice", last_order_number
            )
        
        default_value = "AGR - 1" if doc.order_type == "Aggregators" else "1"
        _set_invoice_order_number(doc, default_value)


def set_last_invoice_in_pos_open(doc, event):
    try:
        invoice = frappe.get_last_doc(
            "POS Invoice", filters={"pos_profile": doc.pos_profile,"order_type": ["!=", "Aggregators"]}
        )
        doc.custom_ury_last_invoice = invoice.name
    except:
        pass 
    try:
        aggregator_invoice =frappe.get_last_doc(
            "POS Invoice", filters={"pos_profile": doc.pos_profile,"order_type": "Aggregators"}
        )
        doc.custom_ury_last_aggregator_invoice = aggregator_invoice.name
    except:
        pass