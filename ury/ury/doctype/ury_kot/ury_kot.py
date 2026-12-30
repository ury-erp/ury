# Copyright (c) 2023, Tridz Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

import frappe
import requests
import json
from frappe.model.document import Document
from rq.timeouts import BaseTimeoutException
from ury.ury.api.realtime import publish_to_branch
from ury.ury.printing.finalizer import publish_kot_print_failed


class URYKOT(Document):
    def on_submit(self):
        # Printing (PDF render + CUPS per printer) runs after commit in one
        # priority background job per transaction, not inside the order
        # request; a rolled-back order never prints. See
        # ury.ury.printing.kot_print_jobs and tracks/sa-sync-order-performance.
        from ury.ury.printing.kot_print_jobs import queue_kot_print

        queue_kot_print(self.name)
        self.kotDisplayRealtime()

    def before_submit(self):
        self.userSetting()

    def _kot_printer_rows(self, printer_rows, parenttype, parent, fields):
        """KOT printer rows of one parent, from the job's prefetch when given."""
        if printer_rows is not None:
            return printer_rows["rows"].get((parenttype, parent), [])
        return frappe.get_all(
            "URY Printer Settings",
            fields=fields,
            filters={"parent": parent, "custom_kot_print": 1, "parenttype": parenttype},
            order_by="idx",
        )

    # Function for printing multiple KOTs.
    # `printer_rows`: optional prefetch from kot_print_jobs._prefetch_kot_printer_rows.
    def multi_print_kot(self, printer_rows=None):
        for printer, kot_print_format in self.get_kot_print_targets(printer_rows):
            self.print_kot_on_printer(printer, kot_print_format)

    # Print this KOT on one printer using the unified print dispatcher.
    # Failures are logged and never raised, as before.
    def print_kot_on_printer(self, printer, kot_print_format):
        try:
            printer_doc = frappe.get_doc("Network Printer Settings", printer)
            result = printer_doc.print_doc(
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
        except BaseTimeoutException:
            # The job timeout must end the job, not be logged as a failed print.
            raise
        except Exception as e:
            result = {"status": "Failure", "message": str(e)}
            frappe.logger("printing").warning(
                {"event": "kot_print_submission_failed", "kot": self.name, "printer": printer},
                exc_info=True,
            )
        # A failure with a "failure_stage" has a print job, so the finalizer reports it.
        if result and result.get("status") == "Failure" and not result.get("failure_stage"):
            publish_kot_print_failed(
                self.owner, self.name, self.production, self.invoice, self.restaurant_table, result.get("message")
            )

    # Ordered (printer, print_format) pairs this KOT prints on. Routing only,
    # no printing, so the print jobs can be split per printer
    # (ury.ury.printing.kot_print_jobs).
    def get_kot_print_targets(self, printer_rows=None):
        targets = []

        def print_kot(printer, kot_print_format):
            targets.append((printer, kot_print_format))

        pos_kot_printers = self._kot_printer_rows(
            printer_rows,
            "POS Profile",
            self.pos_profile,
            ["printer", "custom_kot_print_format", "custom_kot_print"],
        )
    
        pos_print_flag = True
        if self.production:
            production_unit_printers = self._kot_printer_rows(
                printer_rows,
                "URY Production Unit",
                self.production,
                ["printer", "custom_kot_print_format", "custom_kot_print", "custom_block_takeaway_kot"],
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
                    if printer_rows is not None:
                        room = printer_rows["table_rooms"].get(self.restaurant_table)
                    else:
                        room = frappe.db.get_value(
                            "URY Table", self.restaurant_table, "restaurant_room"
                        )

                    room_kot_printers = self._kot_printer_rows(
                        printer_rows,
                        "URY Room",
                        room,
                        ["printer", "custom_kot_print_format", "custom_kot_print"],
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

        return targets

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
            production_doc = frappe.get_cached_doc("URY Production Unit", production)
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
        publish_to_branch(
            currentBranch,
            kot_channel,
            {"kot": kotjson, "audio_file": audio_file, "last_kot_time": time},
            after_commit=True,
        )
        frappe.cache().set_value(cache_key, self.time)

    def userSetting(self):
        self.user = frappe.get_cached_value("User", self.owner, "full_name")
