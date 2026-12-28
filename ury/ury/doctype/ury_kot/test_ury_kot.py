# Copyright (c) 2023, Tridz Technologies Pvt. Ltd. and Contributors
# See license.txt

from unittest.mock import patch

import frappe
from frappe.realtime import clear_realtime_log
from frappe.tests.utils import FrappeTestCase

from ury.ury.doctype.ury_kot.ury_kot import URYKOT


class TestURYKOT(FrappeTestCase):
	pass


class TestKOTDisplayRealtimeAfterCommit(FrappeTestCase):
	def setUp(self):
		# The test runner may stub publish_realtime; the real one queues the event on the transaction.
		self._publish_realtime = frappe.publish_realtime
		frappe.publish_realtime = frappe.realtime.publish_realtime
		self.addCleanup(self._restore_publish_realtime)
		self._reset_transaction_state()
		self.addCleanup(self._reset_transaction_state)

		users = patch("ury.ury.api.realtime.frappe.get_all", return_value=["cashier@a.com"])
		users.start()
		self.addCleanup(users.stop)
		emit = patch("frappe.realtime.emit_via_redis")
		self.emit = emit.start()
		self.addCleanup(emit.stop)
		# A cache miss, and no last_kot_time written to the site's cache.
		cache = patch("frappe.cache")
		cache.start().return_value.get_value.return_value = None
		self.addCleanup(cache.stop)
		# The POS Profile lookup only fetches the alert sound, which these tests do not check.
		sound = patch("frappe.db.get_value", return_value=None)
		sound.start()
		self.addCleanup(sound.stop)

		# kotDisplayRealtime only reads these fields of the KOT.
		self.kot = frappe._dict(branch="Branch A", production=None, invoice=None, pos_profile=None, time="10:00:00")

	def _restore_publish_realtime(self):
		frappe.publish_realtime = self._publish_realtime

	def _reset_transaction_state(self):
		frappe.db.after_commit.reset()
		frappe.db.after_rollback.reset()
		clear_realtime_log()

	def test_nothing_emitted_before_commit(self):
		URYKOT.kotDisplayRealtime(self.kot)

		self.emit.assert_not_called()

	def test_emitted_once_after_commit(self):
		URYKOT.kotDisplayRealtime(self.kot)
		frappe.db.after_commit.run()

		self.emit.assert_called_once()
		event, _message, room = self.emit.call_args.args
		self.assertEqual(event, "kot_update_Branch A_None")
		self.assertEqual(room, frappe.realtime.get_user_room("cashier@a.com"))

	def test_rollback_drops_event(self):
		URYKOT.kotDisplayRealtime(self.kot)
		frappe.db.rollback()
		frappe.db.after_commit.run()

		self.emit.assert_not_called()
		self.assertFalse(hasattr(frappe.local, "_realtime_log"))
