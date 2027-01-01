from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ury.patches.v3_66 import move_user_rooms_to_pos_profile as patch_module

BRANCH = "Room Patch Branch"
C1, C2 = "Room Patch Counter 1", "Room Patch Counter 2"
ASHA, RAVI, CASHIER, MANAGER = (f"room.patch.{name}@example.com" for name in ("asha", "ravi", "cashier", "manager"))


def _row(doctype, **values):
	frappe.get_doc({"doctype": doctype, "name": frappe.generate_hash(length=10), **values}).db_insert()


class TestMoveUserRoomsToPosProfile(FrappeTestCase):
	def setUp(self):
		frappe.db.savepoint("room_patch")
		self.addCleanup(frappe.db.rollback, save_point="room_patch")
		for user in (ASHA, RAVI, CASHIER, MANAGER):
			_row("User", name=user, email=user, first_name=user, enabled=1)
		_row("Has Role", parent=MANAGER, parenttype="User", parentfield="roles", role="URY Manager")

	def _counter(self, name, users=()):
		_row("POS Profile", name=name, branch=BRANCH)
		_row(
			"Role Permitted",
			parent=name,
			parenttype="POS Profile",
			parentfield="transfer_role_permissions",
			role="URY Manager",
		)
		for user in users:
			_row("POS Profile User", parent=name, parenttype="POS Profile", parentfield="applicable_for_users", user=user)

	def _assign(self, *rows):
		for user, room in rows:
			_row("URY User", parent=BRANCH, parenttype="Branch", parentfield="user", user=user, room=room)

	def _run(self):
		with patch.object(patch_module.frappe, "log_error") as log:
			patch_module._move_branch(BRANCH)
		return log

	def _rooms(self, name):
		return frappe.get_all(
			"Multiple Rooms",
			{"parenttype": "POS Profile", "parent": name, "parentfield": "custom_rooms"},
			pluck="room",
			order_by="idx",
		)

	def test_everyone_with_a_room_moves_and_a_second_run_changes_nothing(self):
		self._counter(C1)
		self._assign((ASHA, "Garden"), (RAVI, "Hall"), (RAVI, "Garden"), (MANAGER, None))
		self._run().assert_not_called()
		self.assertEqual(self._rooms(C1), ["Garden", "Hall"])
		self._run()
		self.assertEqual(self._rooms(C1), ["Garden", "Hall"])

	def test_a_user_without_a_room_keeps_every_room_open_and_is_logged(self):
		self._counter(C1, [CASHIER])
		self._assign((ASHA, "Garden"), (CASHIER, None))
		message = self._run().call_args.kwargs["message"]
		self.assertEqual(self._rooms(C1), [])
		for part in (C1, f"{ASHA}: Garden", f"{CASHIER}: all rooms"):
			self.assertIn(part, message)

	def test_each_counter_gets_the_rooms_of_its_own_users(self):
		self._counter(C1, [ASHA])
		self._counter(C2, [RAVI])
		self._assign((ASHA, "Garden"), (RAVI, "Hall"))
		self._run()
		self.assertEqual((self._rooms(C1), self._rooms(C2)), (["Garden"], ["Hall"]))

	def test_a_disabled_user_does_not_count(self):
		self._counter(C1)
		self._assign((ASHA, "Garden"), (RAVI, None))
		frappe.db.set_value("User", RAVI, "enabled", 0)
		self._run()
		self.assertEqual(self._rooms(C1), ["Garden"])

	def test_rooms_already_set_are_kept(self):
		self._counter(C1)
		self._assign((ASHA, "Garden"))
		patch_module._set_rooms(C1, ["Hall"])
		self._run()
		self.assertEqual(self._rooms(C1), ["Hall"])
