# Copyright (c) 2023, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
import requests
import json
from frappe.model.document import Document


def print_kot_job(kot_name):
    frappe.get_doc("URY KOT", kot_name).multi_print_kot()


class URYKOT(Document):
    def on_submit(self):
        frappe.enqueue(
            "ury.ury.doctype.ury_kot.ury_kot.print_kot_job",
            queue="short",
            kot_name=self.name,
            enqueue_after_commit=True,
        )
        self.kotDisplayRealtime()

    def before_submit(self):
        self.userSetting()

    # Function for printing multiple KOTs.
    def multi_print_kot(self):
        # Function for printing a KOT on a specified printer using the unified print dispatcher.
        def print_kot(printer, kot_print_format):
            try:
                printer_doc = frappe.get_doc("Network Printer Settings", printer)
                printer_doc.print_doc(
                    doctype="URY KOT",
                    name=self.name,
                    print_format=kot_print_format,
                    job_type="KOT",
                    extra_metadata={
                        "invoice": self.invoice,
                        "restaurant_table": self.restaurant_table,
                        "production": self.production,
                        "job_owner": self.owner or getattr(frappe.session, "user", "Administrator"),
                    },
                )
            except Exception:
                frappe.logger("printing").warning(
                    {"event": "kot_print_submission_failed", "kot": self.name, "printer": printer},
                    exc_info=True,
                )

        
        pos_kot_printers = frappe.db.get_all(
            "URY Printer Settings",
            fields=["printer", "custom_kot_print_format","custom_kot_print"], 
            filters={"parent": self.pos_profile, "custom_kot_print": 1,"parenttype":"POS Profile"},
            order_by="idx"
        )
    
        pos_print_flag = True
        if self.production:
            production_unit_printers = frappe.get_all(
                "URY Printer Settings",
                fields=["printer", "custom_kot_print_format","custom_kot_print","custom_block_takeaway_kot"], 
                filters={"parent": self.production, "custom_kot_print": 1,"parenttype":"URY Production Unit"},
                order_by="idx"
            )

            # If production unit printer is specified, print KOT in production printer
            if production_unit_printers:
                for printer in production_unit_printers:
                    pos_print_flag = False
                    if printer.custom_block_takeaway_kot == 1 :
                        if self.restaurant_table and self.table_takeaway == 0:
                            print_kot(printer.printer, printer.custom_kot_print_format)
                    else:
                        print_kot(printer.printer, printer.custom_kot_print_format)

                # Check if restaurant table is specified and it's not a takeaway order
                if self.restaurant_table and self.table_takeaway == 0:
                    room = frappe.db.get_value(
                        "URY Table", self.restaurant_table, "restaurant_room"
                    )

                    room_kot_printers = frappe.get_all(
                        "URY Printer Settings",
                        fields=["printer", "custom_kot_print_format","custom_kot_print"],
                        filters={"parent": room, "custom_kot_print": 1,"parenttype":"URY Room"},
                        order_by="idx"
                    )
                    
                    # If room printer is specified, print KOT in room
                    if room_kot_printers:
                        for printer in room_kot_printers:
                            pos_print_flag = False
                            print_kot(printer.printer, printer.custom_kot_print_format)

                    if pos_print_flag == True:
                        if pos_kot_printers:
                            for printer in pos_kot_printers:
                                print_kot(printer.printer, printer.custom_kot_print_format)

                else:
                    # Takeaway KOT: skip POS Profile printers for excluded production units
                    if pos_kot_printers and not self._is_production_unit_excluded_from_pos_kot_print():
                        for printer in pos_kot_printers:
                            print_kot(printer.printer, printer.custom_kot_print_format)

    def _is_production_unit_excluded_from_pos_kot_print(self):
        """True when this KOT's production unit is listed in the POS Profile's
        `custom_exclude_production_units_from_kot_print`."""
        if not self.production or not self.pos_profile:
            return False
        return bool(
            frappe.db.exists(
                "URY Production Unit Multiselect",
                {
                    "parent": self.pos_profile,
                    "parenttype": "POS Profile",
                    "parentfield": "custom_exclude_production_units_from_kot_print",
                    "production_unit": self.production,
                },
            )
        )


    # Function for displaying KOT-related information in real-time On KDS(Kitchen Display System)
    def kotDisplayRealtime(self):
        currentBranch = self.branch
        production = self.production

        if production:
            production_doc = frappe.get_doc("URY Production Unit", production)
            if production_doc.enable_order_type_wise_display_on_mosaic:
                invoice_order_type = frappe.db.get_value("POS Invoice", self.invoice, "order_type")
                allowed_order_types = [row.order_type for row in production_doc.get("order_type", [])]
                if invoice_order_type not in allowed_order_types:
                    return

        kotjson = json.loads(frappe.as_json(self))
        audio_file = frappe.db.get_value(
            "POS Profile", self.pos_profile, "custom_kot_alert_sound"
        )
        cache_key = "{}_{}_last_kot_time".format(currentBranch, production)
        time = frappe.cache().get_value(cache_key)
        kot_channel = "{}_{}_{}".format("kot_update", currentBranch, production)
        frappe.publish_realtime(
            kot_channel,
            {"kot": kotjson, "audio_file": audio_file, "last_kot_time": time},
        )
        frappe.cache().set_value(cache_key, self.time)

    def userSetting(self):
        userDoc = frappe.get_doc("User", self.owner)
        self.user = userDoc.full_name
