# Copyright (c) 2026, Tridz Technologies Pvt. Ltd and Contributors
# See license.txt

import unittest

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import now_datetime, add_to_date, get_datetime
from datetime import timedelta
from ury.ury.api.table_reservation import (
    create_table_reservation,
    update_table_reservation,
    update_reservation_status,
    check_table_reservation,
    get_branch_reservation_settings,
    get_available_tables_for_reservation,
)
from ury.ury.api.reservation_scheduler import process_reservation_no_shows
from ury.ury.report.average_table_time.average_table_time import (
    get_branch_reservation_duration,
)


class TestURYTableReservation(FrappeTestCase):
    def setUp(self):
        cust_group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name") or "Individual"
        territory = frappe.db.get_value("Territory", {"is_group": 0}, "name") or "All Territories"
        restaurant = "KFC"
        self.branch = "KFC"

        # Create test customer if not exists
        if not frappe.db.exists("Customer", "_Test Reservation Customer"):
            cust = frappe.get_doc({
                "doctype": "Customer",
                "customer_name": "_Test Reservation Customer",
                "customer_group": cust_group,
                "territory": territory,
                "mobile_number": "9876543210",
            })
            cust.insert(ignore_permissions=True)

        if not frappe.db.exists("Customer", "_Test Customer B"):
            cust_b = frappe.get_doc({
                "doctype": "Customer",
                "customer_name": "_Test Customer B",
                "customer_group": cust_group,
                "territory": territory,
                "mobile_number": "9876543211",
            })
            cust_b.insert(ignore_permissions=True)

        # Ensure branch exists and has reservation settings
        if not frappe.db.exists("Branch", self.branch):
            br = frappe.get_doc({
                "doctype": "Branch",
                "branch": self.branch,
                "user": [{"doctype": "URY User", "user": "Administrator"}],
                "custom_enable_reservation": 1,
                "custom_buffer_time": 30,
                "custom_grace_period": 15,
            })
            br.insert(ignore_permissions=True)
        else:
            frappe.db.set_value("Branch", self.branch, {
                "custom_enable_reservation": 1,
                "custom_buffer_time": 30,
                "custom_grace_period": 15,
            })

        # Create test room if not exists
        if not frappe.db.exists("URY Room", "_Test Reservation Room"):
            room = frappe.get_doc({
                "doctype": "URY Room",
                "name": "_Test Reservation Room",
                "room_name": "_Test Reservation Room",
                "branch": self.branch,
            })
            room.insert(ignore_permissions=True)

        # Create test restaurant if not exists (URY Table links to it, and it
        # requires a company and a default room on version-16)
        if not frappe.db.exists("URY Restaurant", restaurant):
            restaurant_doc = frappe.get_doc({
                "doctype": "URY Restaurant",
                "name": restaurant,
                "restaurant_name": restaurant,
                "company": frappe.db.get_value("Company", {}, "name"),
                "invoice_series_prefix": "KFC-",
                "branch": self.branch,
                "default_room": "_Test Reservation Room",
            })
            restaurant_doc.insert(ignore_permissions=True)

        # Create test table if not exists
        if not frappe.db.exists("URY Table", "_Test Reservation Table 1"):
            table = frappe.get_doc({
                "doctype": "URY Table",
                "name": "_Test Reservation Table 1",
                "table_name": "_Test Reservation Table 1",
                "restaurant": restaurant,
                "restaurant_room": "_Test Reservation Room",
                "branch": self.branch,
                "no_of_seats": 4,
                "occupied": 0,
            })
            table.insert(ignore_permissions=True)

        # Clean up existing test reservations
        frappe.db.sql(
            "DELETE FROM `tabURY Table Reservation` WHERE reserved_table = '_Test Reservation Table 1'"
        )
        frappe.db.commit()

    def tearDown(self):
        frappe.db.sql(
            "DELETE FROM `tabURY Table Reservation` WHERE reserved_table = '_Test Reservation Table 1'"
        )
        frappe.db.commit()

    def test_create_reservation_with_mandatory_fields(self):
        res_time = (now_datetime() + timedelta(days=1)).strftime("%Y-%m-%d 19:00:00")
        res_id = create_table_reservation(
            table="_Test Reservation Table 1",
            customer="_Test Reservation Customer",
            customer_name="Test Res Customer",
            customer_phone="9876543210",
            no_of_pax=4,
            reserved_at=res_time,
            notes="Birthday dinner",
            branch=self.branch,
        )
        self.assertTrue(res_id)
        doc = frappe.get_doc("URY Table Reservation", res_id)
        self.assertEqual(doc.status, "Confirmed")
        self.assertEqual(doc.customer_phone, "9876543210")
        self.assertEqual(doc.no_of_pax, 4)

    def test_same_table_same_time_conflict(self):
        res_time = (now_datetime() + timedelta(days=2)).strftime("%Y-%m-%d 20:00:00")
        create_table_reservation(
            table="_Test Reservation Table 1",
            customer="_Test Reservation Customer",
            customer_name="Customer A",
            customer_phone="9876543210",
            no_of_pax=2,
            reserved_at=res_time,
            branch=self.branch,
        )

        # Attempting to book exact same time should throw exception
        with self.assertRaises(frappe.ValidationError):
            create_table_reservation(
                table="_Test Reservation Table 1",
                customer="_Test Customer B",
                customer_name="Customer B",
                customer_phone="9876543211",
                no_of_pax=2,
                reserved_at=res_time,
                branch=self.branch,
            )

    def test_overlapping_time_window_conflict_with_buffer(self):
        # Reservation 1: 10:00 PM (22:00). With 90 min duration -> ends at 23:30.
        # Customer B attempts 11:00 PM (23:00) -> overlaps dining window!
        base_date = (now_datetime() + timedelta(days=3)).strftime("%Y-%m-%d")
        res1_time = f"{base_date} 22:00:00"
        res2_time = f"{base_date} 23:00:00"

        create_table_reservation(
            table="_Test Reservation Table 1",
            customer="_Test Reservation Customer",
            customer_name="Customer A",
            customer_phone="9876543210",
            no_of_pax=2,
            reserved_at=res1_time,
            branch=self.branch,
        )

        with self.assertRaises(frappe.ValidationError):
            create_table_reservation(
                table="_Test Reservation Table 1",
                customer="_Test Customer B",
                customer_name="Customer B",
                customer_phone="9876543211",
                no_of_pax=2,
                reserved_at=res2_time,
                branch=self.branch,
            )

    def test_non_conflicting_reservations_with_buffer_spacing(self):
        # Reservation 1: 18:00 (6:00 PM). Duration 90 mins -> ends at 19:30. Buffer is 30 mins.
        # Reservation 2: 20:00 (8:00 PM). Buffer starts at 19:30 -> Exact fit without conflict!
        base_date = (now_datetime() + timedelta(days=4)).strftime("%Y-%m-%d")
        res1_time = f"{base_date} 18:00:00"
        res2_time = f"{base_date} 20:00:00"

        res1_id = create_table_reservation(
            table="_Test Reservation Table 1",
            customer="_Test Reservation Customer",
            customer_name="Customer A",
            customer_phone="9876543210",
            no_of_pax=2,
            reserved_at=res1_time,
            branch=self.branch,
        )
        res2_id = create_table_reservation(
            table="_Test Reservation Table 1",
            customer="_Test Customer B",
            customer_name="Customer B",
            customer_phone="9876543211",
            no_of_pax=2,
            reserved_at=res2_time,
            branch=self.branch,
        )
        self.assertTrue(res1_id)
        self.assertTrue(res2_id)

    def test_edit_reservation_and_cancel_flow(self):
        base_date = (now_datetime() + timedelta(days=5)).strftime("%Y-%m-%d")
        res_time = f"{base_date} 19:00:00"

        res_id = create_table_reservation(
            table="_Test Reservation Table 1",
            customer="_Test Reservation Customer",
            customer_name="Customer A",
            customer_phone="9876543210",
            no_of_pax=2,
            reserved_at=res_time,
            branch=self.branch,
        )

        # Update notes and pax (pax 4 <= seats 4)
        update_table_reservation(
            reservation_name=res_id,
            no_of_pax=4,
            notes="Changed to 4 persons",
        )

        doc = frappe.get_doc("URY Table Reservation", res_id)
        self.assertEqual(doc.no_of_pax, 4)
        self.assertEqual(doc.comments, "Changed to 4 persons")

    def test_capacity_validation(self):
        # Table capacity is 4. Booking 5 persons should fail.
        res_time = (now_datetime() + timedelta(days=6)).strftime("%Y-%m-%d 19:00:00")
        with self.assertRaises(frappe.ValidationError):
            create_table_reservation(
                table="_Test Reservation Table 1",
                customer="_Test Reservation Customer",
                customer_name="Customer Capacity Fail",
                customer_phone="9876543210",
                no_of_pax=5,
                reserved_at=res_time,
                branch=self.branch,
            )

    def test_past_datetime_validation(self):
        # Booking in the past should fail.
        past_time = (now_datetime() - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
        with self.assertRaises(frappe.ValidationError):
            create_table_reservation(
                table="_Test Reservation Table 1",
                customer="_Test Reservation Customer",
                customer_name="Customer Past Fail",
                customer_phone="9876543210",
                no_of_pax=2,
                reserved_at=past_time,
                branch=self.branch,
            )

    def test_buffer_time_free_table(self):
        # Booking 15 mins in future (inside 30 min buffer) when table is free -> should succeed.
        frappe.db.set_value("URY Table", "_Test Reservation Table 1", "occupied", 0)
        future_time = (now_datetime() + timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M:%S")
        res_id = create_table_reservation(
            table="_Test Reservation Table 1",
            customer="_Test Reservation Customer",
            customer_name="Customer Free Buffer",
            customer_phone="9876543210",
            no_of_pax=2,
            reserved_at=future_time,
            branch=self.branch,
        )
        self.assertTrue(res_id)

    def test_buffer_time_occupied_table_conflict(self):
        # Table is occupied starting now. Booking in 15 mins (within 90 min duration) -> should fail.
        frappe.db.set_value("URY Table", "_Test Reservation Table 1", {
            "occupied": 1,
            "latest_invoice_time": now_datetime(),
        })
        future_time = (now_datetime() + timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M:%S")
        with self.assertRaises(frappe.ValidationError):
            create_table_reservation(
                table="_Test Reservation Table 1",
                customer="_Test Reservation Customer",
                customer_name="Customer Occupied Fail",
                customer_phone="9876543210",
                no_of_pax=2,
                reserved_at=future_time,
                branch=self.branch,
            )
        # Reset table state
        frappe.db.set_value("URY Table", "_Test Reservation Table 1", {"occupied": 0, "latest_invoice_time": None})

    def test_automatic_no_show_handling(self):
        # Create a past reservation whose grace period has expired (e.g. 2 hours ago)
        past_time = (now_datetime() - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")

        doc = frappe.get_doc({
            "doctype": "URY Table Reservation",
            "branch": self.branch,
            "reserved_table": "_Test Reservation Table 1",
            "customer": "_Test Reservation Customer",
            "customer_name": "Late Customer",
            "customer_phone": "9876543210",
            "no_of_pax": 2,
            "reserved_at": past_time,
            "status": "Confirmed",
        })
        doc.flags.ignore_validate = True
        doc.insert(ignore_permissions=True, ignore_links=True)
        frappe.db.commit()

        # Run the background no-show task
        process_reservation_no_shows()

        doc.reload()
        self.assertEqual(doc.status, "No Show")

    def test_completed_status_transition(self):
        res_time = (now_datetime() + timedelta(days=1)).strftime("%Y-%m-%d 18:00:00")
        res_id = create_table_reservation(
            table="_Test Reservation Table 1",
            customer="_Test Reservation Customer",
            customer_name="Customer Complete",
            customer_phone="9876543210",
            no_of_pax=2,
            reserved_at=res_time,
            branch=self.branch,
        )
        update_reservation_status(res_id, "Completed")
        doc = frappe.get_doc("URY Table Reservation", res_id)
        self.assertEqual(doc.status, "Completed")

    def test_cancelled_status_persistence_and_table_release(self):
        res_time = (now_datetime() + timedelta(days=2)).strftime("%Y-%m-%d 18:00:00")
        res1_id = create_table_reservation(
            table="_Test Reservation Table 1",
            customer="_Test Reservation Customer",
            customer_name="Customer Cancel",
            customer_phone="9876543210",
            no_of_pax=2,
            reserved_at=res_time,
            branch=self.branch,
        )
        # Cancel reservation
        update_reservation_status(res1_id, "Cancelled")
        doc1 = frappe.get_doc("URY Table Reservation", res1_id)
        self.assertEqual(doc1.status, "Cancelled")

        # Booking same table & time after cancellation should succeed because table is released
        res2_id = create_table_reservation(
            table="_Test Reservation Table 1",
            customer="_Test Customer B",
            customer_name="Customer New Booking",
            customer_phone="9876543211",
            no_of_pax=2,
            reserved_at=res_time,
            branch=self.branch,
        )
        self.assertTrue(res2_id)

    def test_invalid_status_transition(self):
        res_time = (now_datetime() + timedelta(days=3)).strftime("%Y-%m-%d 18:00:00")
        res_id = create_table_reservation(
            table="_Test Reservation Table 1",
            customer="_Test Reservation Customer",
            customer_name="Customer Invalid Transition",
            customer_phone="9876543210",
            no_of_pax=2,
            reserved_at=res_time,
            branch=self.branch,
        )
        update_reservation_status(res_id, "Cancelled")
        with self.assertRaises(frappe.ValidationError):
            update_reservation_status(res_id, "Completed")

    @unittest.skipUnless(
        frappe.db.has_column("URY Table", "disabled")
        and frappe.db.has_column("URY Room", "disabled"),
        "requires bench migrate to add `disabled` to URY Table and URY Room",
    )
    def test_disabled_table_excluded_from_availability(self):
        # disabled=1 must prevent NEW reservation selection: the disabled
        # table disappears from availability while a regular table stays.
        if not frappe.db.exists("URY Table", "_Test Reservation Table 2"):
            disabled_table = frappe.get_doc({
                "doctype": "URY Table",
                "name": "_Test Reservation Table 2",
                "table_name": "_Test Reservation Table 2",
                "restaurant": "KFC",
                "restaurant_room": "_Test Reservation Room",
                "branch": self.branch,
                "no_of_seats": 4,
                "occupied": 0,
                "disabled": 1,
            })
            disabled_table.insert(ignore_permissions=True)

        res_time = (now_datetime() + timedelta(days=1)).strftime("%Y-%m-%d 19:00:00")
        available = get_available_tables_for_reservation(
            branch=self.branch,
            reserved_at=res_time,
        )
        available_names = [t.name for t in available]

        self.assertIn("_Test Reservation Table 1", available_names)
        self.assertNotIn("_Test Reservation Table 2", available_names)

        frappe.db.set_value("URY Room", "_Test Reservation Room", "disabled", 1)
        room_disabled = get_available_tables_for_reservation(
            branch=self.branch,
            reserved_at=res_time,
        )
        self.assertNotIn(
            "_Test Reservation Table 1",
            [table.name for table in room_disabled],
        )


    # check_table_reservation: read-only, branch-gated, memoized
    # (tracks/sa-sync-order-performance) -----------------------------------

    def _insert_confirmed(self, reserved_at):
        doc = frappe.get_doc({
            "doctype": "URY Table Reservation",
            "branch": self.branch,
            "reserved_table": "_Test Reservation Table 1",
            "customer": "_Test Reservation Customer",
            "customer_name": "Check Customer",
            "customer_phone": "9876543210",
            "no_of_pax": 2,
            "reserved_at": reserved_at.strftime("%Y-%m-%d %H:%M:%S"),
            "status": "Confirmed",
        })
        doc.flags.ignore_validate = True
        doc.insert(ignore_permissions=True, ignore_links=True)
        return doc

    def test_check_locks_table_inside_buffer(self):
        # Buffer is 30 minutes: a reservation 10 minutes away locks the table.
        doc = self._insert_confirmed(now_datetime() + timedelta(minutes=10))
        res = check_table_reservation("_Test Reservation Table 1")
        self.assertEqual(res.name, doc.name)
        self.assertTrue(res.is_lock_window_active)

    def test_check_skipped_when_branch_reservation_disabled(self):
        self._insert_confirmed(now_datetime() + timedelta(minutes=10))
        frappe.db.set_value("Branch", self.branch, "custom_enable_reservation", 0)
        self.addCleanup(frappe.db.set_value, "Branch", self.branch, "custom_enable_reservation", 1)
        self.assertIsNone(check_table_reservation("_Test Reservation Table 1"))

    def test_check_within_grace_still_locks(self):
        # Grace is 15 minutes: a guest 5 minutes late still holds the table.
        self._insert_confirmed(now_datetime() - timedelta(minutes=5))
        res = check_table_reservation("_Test Reservation Table 1")
        self.assertTrue(res.is_lock_window_active)

    def test_check_ignores_overdue_without_writing(self):
        doc = self._insert_confirmed(now_datetime() - timedelta(minutes=20))
        self.assertIsNone(check_table_reservation("_Test Reservation Table 1"))
        doc.reload()
        self.assertEqual(doc.status, "Confirmed")

    def test_check_memo_reads_once_and_returns_copies(self):
        from unittest.mock import patch

        from ury.ury.api import table_reservation

        self._insert_confirmed(now_datetime() + timedelta(minutes=10))
        real = table_reservation._check_table_reservation
        with patch.object(table_reservation, "_check_table_reservation", wraps=real) as spy:
            with table_reservation.table_reservation_memo():
                first = check_table_reservation("_Test Reservation Table 1")
                first["status"] = "changed by caller"
                with table_reservation.table_reservation_memo():
                    second = check_table_reservation("_Test Reservation Table 1")
            self.assertEqual(spy.call_count, 1)
            self.assertEqual(second.status, "Confirmed")

            # Outside the memo every call reads again.
            check_table_reservation("_Test Reservation Table 1")
            check_table_reservation("_Test Reservation Table 1")
            self.assertEqual(spy.call_count, 3)
        self.assertIsNone(getattr(frappe.local, table_reservation._TABLE_RESERVATION_MEMO, None))

    def test_sync_order_runs_with_table_reservation_memo(self):
        from ury.ury.api import table_reservation
        from ury.ury.doctype.ury_order.ury_order import _with_request_memos

        seen = {}

        @_with_request_memos
        def probe():
            seen["memo"] = getattr(frappe.local, table_reservation._TABLE_RESERVATION_MEMO, None)

        probe()
        self.assertEqual(seen["memo"], {})
