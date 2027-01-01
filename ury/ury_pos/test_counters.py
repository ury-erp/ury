"""Several counters (POS Profiles) on one branch: which one a user works on,
whose bills they see, and which ones they may open."""

from unittest.mock import MagicMock, patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury_pos import api

C1, C2, C3 = "Counter 1", "Counter 2", "Counter 3"


def fake_branch(
    case,
    user="cashier@example.com",
    profiles=(C1, C2, C3),
    cashier_of=(),
    captain_of=(),
    default=(),
    shifts=None,
    sees=None,
    roles=("URY Cashier",),
):
    """Stand in for the records of one branch's counters.

    `shifts` maps a counter to its open user, `sees` a counter to the others it may see.
    """
    shifts = shifts or {}
    sees = sees or {}

    def get_all(doctype, filters=None, pluck=None, **kwargs):
        if doctype == "POS Profile":
            return list(profiles)
        if doctype == "POS Profile User":
            return list(default if filters.get("default") else cashier_of)
        if doctype == "POS Profile Captain":
            return list(captain_of)
        if doctype == "POS Profile Link":
            return [name for parent in filters["parent"][1] for name in sees.get(parent, [])]
        if doctype == "POS Opening Entry":
            if pluck == "user":
                return [shifts[filters["pos_profile"]]] if filters["pos_profile"] in shifts else []
            return [name for name in filters["pos_profile"][1] if name in shifts]
        raise AssertionError(doctype)

    def get_value(doctype, filters, *args, **kwargs):
        if doctype == "POS Profile":
            return "Branch A" if filters in profiles else "Branch B"
        if doctype == "POS Opening Entry":
            return next((name for name, owner in shifts.items() if owner == filters["user"]), None)
        raise AssertionError(doctype)

    for target, stub in (
        ("frappe.get_all", {"side_effect": get_all}),
        ("frappe.db.get_value", {"side_effect": get_value}),
        ("frappe.get_roles", {"return_value": list(roles)}),
        ("frappe.session", {"new": MagicMock(user=user)}),
    ):
        patcher = patch(f"ury.ury_pos.api.{target}", **stub)
        patcher.start()
        case.addCleanup(patcher.stop)


def _bill(pos_profile, waiter="other@example.com"):
    return frappe._dict(pos_profile=pos_profile, waiter=waiter, branch="Branch A")


class TestCounterLookup(FrappeTestCase):
    def test_counters_listing_the_user_as_cashier_or_captain(self):
        fake_branch(self, cashier_of=[C2], captain_of=[C3])
        self.assertEqual(api.get_user_pos_profiles("Branch A"), [C2, C3])

    def test_a_user_on_no_counter_may_use_every_one(self):
        fake_branch(self)
        self.assertEqual(api.get_user_pos_profiles("Branch A"), [C1, C2, C3])

    def test_administrator_may_use_every_counter(self):
        fake_branch(self, user="Administrator", cashier_of=[C2])
        self.assertEqual(api.get_user_pos_profiles("Branch A"), [C1, C2, C3])

    def test_a_requested_counter_of_the_user_is_used(self):
        fake_branch(self, cashier_of=[C1, C2], shifts={C1: "cashier@example.com"})
        self.assertEqual(api.get_user_pos_profile("Branch A", C2), C2)

    def test_a_requested_counter_of_someone_else_is_refused(self):
        fake_branch(self, cashier_of=[C1])
        with self.assertRaisesRegex(frappe.PermissionError, "do not have access"):
            api.get_user_pos_profile("Branch A", C2)

    def test_a_payment_goes_to_the_payers_own_shift(self):
        fake_branch(self, shifts={C1: "other@example.com", C2: "cashier@example.com"})
        bill = frappe._dict(branch="Branch A", pos_profile=C1)
        self.assertEqual(api.get_settling_pos_profile(bill, C1), C2)

    def test_a_payment_without_own_shift_stays_on_the_bills_open_counter(self):
        fake_branch(self, shifts={C1: "one@example.com", C2: "two@example.com"})
        bill = frappe._dict(branch="Branch A", pos_profile=C2)
        self.assertEqual(api.get_settling_pos_profile(bill, C1), C2)

    def test_a_payment_moves_from_a_closed_counter_to_the_requested_one(self):
        fake_branch(self, cashier_of=[C1], shifts={C1: "one@example.com"})
        bill = frappe._dict(branch="Branch A", pos_profile=C2)
        self.assertEqual(api.get_settling_pos_profile(bill, C1), C1)
        with self.assertRaises(frappe.PermissionError):
            api.get_settling_pos_profile(bill, C3)

    def test_own_shift_comes_before_the_default(self):
        fake_branch(self, default=[C2], shifts={C3: "cashier@example.com"})
        self.assertEqual(api.get_user_pos_profile("Branch A"), C3)

    def test_open_default_comes_before_another_open_counter(self):
        fake_branch(self, default=[C3], shifts={C2: "other@example.com", C3: "third@example.com"})
        self.assertEqual(api.get_user_pos_profile("Branch A"), C3)

    def test_open_counter_comes_before_a_closed_default(self):
        fake_branch(self, default=[C2], shifts={C3: "other@example.com"})
        self.assertEqual(api.get_user_pos_profile("Branch A"), C3)

    def test_default_when_no_counter_is_open(self):
        fake_branch(self, default=[C2])
        self.assertEqual(api.get_user_pos_profile("Branch A"), C2)

    def test_first_open_counter_comes_before_the_first(self):
        fake_branch(self, shifts={C2: "other@example.com", C3: "third@example.com"})
        self.assertEqual(api.get_user_pos_profile("Branch A"), C2)

    def test_first_counter_when_nothing_else_applies(self):
        fake_branch(self)
        self.assertEqual(api.get_user_pos_profile("Branch A"), C1)


class TestRequestedCounter(FrappeTestCase):
    """The counter a screen reads settings from."""

    def test_a_counter_of_the_branch_that_is_not_the_users_is_accepted(self):
        fake_branch(self, cashier_of=[C2])
        self.assertEqual(api.get_requested_pos_profile("Branch A", C1), C1)

    def test_a_counter_of_another_branch_is_refused(self):
        fake_branch(self)
        with self.assertRaises(frappe.PermissionError):
            api.get_requested_pos_profile("Branch A", "Other Branch Counter")

    def test_without_a_name_the_users_own_counter(self):
        fake_branch(self, cashier_of=[C2])
        self.assertEqual(api.get_requested_pos_profile("Branch A"), C2)


class TestCounterCashier(FrappeTestCase):
    def _profile(self, *users):
        return frappe._dict(name=C1, applicable_for_users=[frappe._dict(user=user) for user in users])

    def test_user_of_the_open_shift(self):
        fake_branch(self, user="captain@example.com", shifts={C1: "open@example.com"})
        self.assertEqual(api.get_counter_cashier(self._profile("listed@example.com")), "open@example.com")

    def test_first_listed_user_without_a_shift(self):
        fake_branch(self)
        self.assertEqual(api.get_counter_cashier(self._profile("listed@example.com")), "listed@example.com")

    def test_none_without_a_shift_or_listed_user(self):
        fake_branch(self)
        self.assertIsNone(api.get_counter_cashier(self._profile()))


class TestVisibleCounters(FrappeTestCase):
    def test_own_counters_only_with_an_empty_list(self):
        fake_branch(self, cashier_of=[C2])
        self.assertEqual(api.get_visible_pos_profiles("Branch A"), [C2])
        self.assertTrue(api.is_other_counter(_bill(C1)))
        self.assertFalse(api.is_other_counter(_bill(C2)))
        with self.assertRaisesRegex(frappe.PermissionError, "another counter"):
            api.check_counter_access(_bill(C1))

    def test_a_listed_counter_is_seen_and_others_are_not(self):
        fake_branch(self, cashier_of=[C1], sees={C1: [C2]})
        self.assertEqual(api.get_visible_pos_profiles("Branch A"), [C1, C2])
        self.assertFalse(api.is_other_counter(_bill(C2)))
        self.assertTrue(api.is_other_counter(_bill(C3)))

    def test_being_listed_by_another_counter_gives_nothing_back(self):
        fake_branch(self, cashier_of=[C2], sees={C1: [C2]})
        self.assertEqual(api.get_visible_pos_profiles("Branch A"), [C2])

    def test_a_listed_counter_does_not_pass_on_its_own_list(self):
        fake_branch(self, cashier_of=[C1], sees={C1: [C2], C2: [C3]})
        self.assertEqual(api.get_visible_pos_profiles("Branch A"), [C1, C2])

    def test_listing_every_other_counter_shows_the_branch(self):
        fake_branch(self, cashier_of=[C2], sees={C2: [C1, C3]})
        self.assertIsNone(api.get_visible_pos_profiles("Branch A"))

    def test_a_listed_counter_of_another_branch_is_ignored(self):
        fake_branch(self, cashier_of=[C2], sees={C2: ["Other Branch Counter"]})
        self.assertEqual(api.get_visible_pos_profiles("Branch A"), [C2])

    def test_an_unlisted_user_sees_the_branch(self):
        fake_branch(self)
        self.assertIsNone(api.get_visible_pos_profiles("Branch A"))

    def test_a_one_counter_branch_is_not_filtered(self):
        fake_branch(self, profiles=[C1], cashier_of=[C1])
        self.assertIsNone(api.get_visible_pos_profiles("Branch A"))

    def test_system_manager_sees_the_branch(self):
        fake_branch(self, cashier_of=[C2], roles=["System Manager"])
        self.assertIsNone(api.get_visible_pos_profiles("Branch A"))

    def test_the_waiter_always_sees_their_order(self):
        fake_branch(self, cashier_of=[C2])
        self.assertFalse(api.is_other_counter(_bill(C1, waiter="cashier@example.com")))


class TestAllowedToOpen(FrappeTestCase):
    def _allowed(self, users, captains):
        def get_all(doctype, filters=None, **kwargs):
            if doctype == "POS Profile":
                self.assertEqual(filters.get("branch"), "Branch A")
                return [{"name": C1}, {"name": C2}]
            return users if doctype == "POS Profile User" else captains

        with patch("ury.ury_pos.api.frappe.get_all", side_effect=get_all):
            rows = api._get_allowed_pos_profiles("Company", "me@example.com", "Branch A")
        return [row["name"] for row in rows]

    def test_a_counter_that_lists_the_user_only_as_captain_is_left_out(self):
        self.assertEqual(self._allowed([], [C1]), [C2])

    def test_a_cashier_who_is_also_captain_may_open(self):
        self.assertEqual(self._allowed([{"parent": C1, "user": "me@example.com"}], [C1]), [C1, C2])

    @patch("ury.ury_pos.api._get_allowed_pos_profiles", return_value=[{"name": C1}])
    @patch("ury.ury_pos.api._session_branch", return_value="Branch A")
    @patch("ury.ury_pos.api.frappe.has_permission", return_value=True)
    @patch("ury.ury_pos.api.frappe.get_doc")
    def test_opening_another_counter_is_refused(self, mock_get_doc, *_):
        mock_get_doc.return_value = MagicMock(branch="Branch B", company="Company")
        with self.assertRaises(frappe.PermissionError):
            api.create_pos_opening_entry(C2)
        mock_get_doc.assert_called_once_with("POS Profile", C2)


class TestOpeningScreenCounter(FrappeTestCase):
    def _screen(self, requested, opened=()):
        def get_pos_profile(pos_profile=None):
            return {"pos_profile": pos_profile or C1, "branch": "Branch A"}

        def get_doc(doctype, name):
            doc = MagicMock()
            doc.payments = [MagicMock(mode_of_payment=f"Cash of {name}")]
            return doc

        with (
            patch("ury.ury_pos.api._session_branch", return_value="Branch A"),
            patch("ury.ury_pos.api._get_allowed_pos_profiles", return_value=[{"name": C1}, {"name": C2}]),
            patch("ury.ury_pos.api.getPosProfile", side_effect=get_pos_profile),
            patch("ury.ury_pos.api.validate_pos_close", side_effect=lambda name: "Failed" if name == C2 else "Success"),
            patch("ury.ury_pos.api.frappe.get_doc", side_effect=get_doc),
            patch("ury.ury_pos.api.get_open_pos_profiles", return_value=list(opened)),
            patch("ury.ury_pos.api.frappe.get_all", return_value=[]),
        ):
            return api.get_pos_opening_screen_data(requested)

    def test_offers_a_free_counter_when_another_is_open(self):
        self.assertEqual(self._screen(None, opened=[C1])["selected_profile"], C2)
        self.assertEqual(self._screen(None, opened=[C1, C2])["selected_profile"], C1)

    def test_follows_the_chosen_counter(self):
        data = self._screen(C2)
        self.assertEqual(data["selected_profile"], C2)
        self.assertEqual(data["payment_modes"][0]["mode_of_payment"], f"Cash of {C2}")
        self.assertTrue(data["daily_close_pending"])

    def test_a_counter_the_user_cannot_open_is_not_selected(self):
        self.assertEqual(self._screen(C3)["selected_profile"], C1)


class TestOrderList(FrappeTestCase):
    """The list query runs against the site for every status."""

    def test_every_status_runs_with_and_without_a_counter_filter(self):
        for visible in (None, [C1, C2]):
            with patch("ury.ury_pos.api.getBranch", return_value="Branch A"), patch(
                "ury.ury_pos.api.get_visible_pos_profiles", return_value=visible
            ):
                for status in ("Draft", "Unbilled", "Recently Paid", "Paid", "Consolidated", "Return"):
                    self.assertEqual(api.getPosInvoice(status, 10, 0), {"data": [], "next": False})


class TestRooms(FrappeTestCase):
    def _rooms(self, rooms, managers=("URY Manager",), **branch):
        """`rooms` maps a counter to its Rooms list; the rest goes to `fake_branch`."""
        fake_branch(self, **branch)
        profiles = {
            name: frappe._dict(
                custom_rooms=[frappe._dict(room=room) for room in rooms.get(name, [])],
                transfer_role_permissions=[frappe._dict(role=role) for role in managers],
            )
            for name in (C1, C2, C3)
        }
        with patch("ury.ury_pos.api.frappe.get_cached_doc", side_effect=lambda doctype, name: profiles[name]):
            return api.get_user_rooms("Branch A")

    def test_a_cashier_and_a_captain_get_their_counters_rooms(self):
        for user in ({"cashier_of": [C1]}, {"captain_of": [C1], "roles": ["URY Captain"]}):
            self.assertEqual(self._rooms({C1: ["Garden"], C2: ["Hall"]}, **user), {"Garden"})

    def test_an_empty_list_means_every_room(self):
        self.assertIsNone(self._rooms({C2: ["Hall"]}, cashier_of=[C1]))

    def test_rooms_of_several_counters_add_up(self):
        self.assertEqual(self._rooms({C1: ["Garden"], C2: ["Hall"]}, captain_of=[C1, C2]), {"Garden", "Hall"})
        self.assertIsNone(self._rooms({C1: ["Garden"]}, captain_of=[C1, C2]))

    def test_a_user_on_no_counter_is_limited_by_all_of_them(self):
        self.assertEqual(self._rooms({C1: ["Garden"]}, profiles=[C1]), {"Garden"})

    def test_managers_have_no_limit(self):
        self.assertIsNone(self._rooms({C1: ["Garden"]}, cashier_of=[C1], roles=["URY Manager"]))
        self.assertIsNone(self._rooms({C1: ["Garden"]}, cashier_of=[C1], roles=["System Manager"]))

    def test_a_table_outside_the_rooms_is_refused(self):
        with patch("ury.ury_pos.api.frappe.db.get_value", return_value=("Branch A", "Hall")):
            with patch("ury.ury_pos.api.get_user_rooms", return_value={"Garden"}):
                self.assertRaisesRegex(frappe.PermissionError, "outside your counter", api.check_room_access, "T1")
            for rooms in ({"Garden", "Hall"}, None):
                with patch("ury.ury_pos.api.get_user_rooms", return_value=rooms):
                    api.check_room_access("T1")

    def test_the_room_list_holds_only_enabled_rooms_of_the_counter(self):
        with (
            patch("ury.ury_pos.api.frappe.get_list", return_value=[]) as get_list,
            patch("ury.ury_pos.api.get_user_rooms", return_value={"Garden"}),
        ):
            api.getRoom("Branch A")
        self.assertEqual(
            get_list.call_args.kwargs["filters"], {"branch": "Branch A", "disabled": 0, "name": ["in", ["Garden"]]}
        )

    def test_joining_and_reserving_outside_the_rooms_is_refused(self):
        from ury.ury.api import table_reservation
        from ury.ury.doctype.ury_order import ury_order

        refuse = frappe.PermissionError("outside")
        with (
            patch.object(ury_order, "_check_table_access"),
            patch.object(ury_order.frappe.db, "get_value", return_value="Hall"),
            patch.object(ury_order, "check_room_access", side_effect=refuse) as check,
        ):
            self.assertRaisesRegex(frappe.PermissionError, "outside", ury_order.merge_tables_batch, "T1", ["T2"])
            check.assert_called_once_with("T1")
        booked = frappe._dict(status="Confirmed", reserved_table="T1")
        with (
            patch.object(table_reservation, "check_room_access", side_effect=refuse),
            patch.object(table_reservation.frappe, "get_doc", return_value=booked),
        ):
            self.assertRaisesRegex(
                frappe.PermissionError, "outside", table_reservation.create_table_reservation, "T2", "Guest", "2027-01-01 20:00"
            )
            self.assertRaisesRegex(frappe.PermissionError, "outside", table_reservation.update_table_reservation, "R1", "T2")

    def test_a_room_of_another_branch_cannot_be_set(self):
        from ury.ury.hooks.ury_pos_profile import validate_rooms

        profile = frappe._dict(branch="Branch A", custom_rooms=[frappe._dict(room="Garden")])
        with patch("ury.ury.hooks.ury_pos_profile.frappe.get_all", return_value=[]):
            validate_rooms(profile)
        with patch("ury.ury.hooks.ury_pos_profile.frappe.get_all", return_value=["Garden"]):
            self.assertRaisesRegex(frappe.ValidationError, "Garden not in branch Branch A", validate_rooms, profile)
