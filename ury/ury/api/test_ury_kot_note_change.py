import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api.ury_kot_note_change import (
	note_for_ticket_row,
	order_note_changed,
	sent_lines,
)


def saved(note="", key="a", qty=1):
	return {"item_code": "DISH", "reservation_line_key": key, "qty": qty, "saved_comment": note}


def sent(note="", key="a", qty=1):
	return {"item": "DISH", "reservation_line_key": key, "qty": qty, "comment": note}


def row(comments="", key="ref:DISH:a", item="DISH"):
	return frappe._dict(item=item, comments=comments, reservation_line_key=key)


class TestSentLines(FrappeTestCase):
	def test_old_and_new_note_of_a_sent_line(self):
		self.assertEqual(sent_lines([saved()], [sent("NO NUTS")]), {("DISH", "a"): ("", "NO NUTS")})

	def test_added_plates_leave_the_sent_note_alone(self):
		lines = sent_lines([saved("no nuts")], [sent("extra spicy", qty=2)])
		self.assertEqual(lines, {("DISH", "a"): ("no nuts", "no nuts")})
		self.assertIsNone(note_for_ticket_row(row("no nuts"), lines))

	def test_fewer_plates_still_take_the_new_note(self):
		lines = sent_lines([saved("mild", qty=3)], [sent("NO NUTS", qty=2)])
		self.assertEqual(lines, {("DISH", "a"): ("mild", "NO NUTS")})

	def test_new_and_removed_lines_are_not_sent_lines(self):
		self.assertEqual(sent_lines([saved()], [sent("x", key="b")]), {})
		self.assertEqual(sent_lines([saved()], [sent("x", qty=0)]), {})

	def test_unknown_saved_note_is_not_compared(self):
		previous = {"item_code": "DISH", "reservation_line_key": "a", "qty": 1}
		self.assertEqual(sent_lines([previous], [sent("x")]), {})

	def test_order_note_not_sent_is_not_a_change(self):
		self.assertFalse(order_note_changed("rush", None))
		self.assertFalse(order_note_changed(None, ""))
		self.assertTrue(order_note_changed("rush", ""))


class TestNoteForTicketRow(FrappeTestCase):
	lines = {("DISH", "a"): ("mild", "NO NUTS"), ("DISH", "b"): ("spicy", "spicy")}

	def test_row_of_the_changed_line(self):
		self.assertEqual(note_for_ticket_row(row("mild"), self.lines), "NO NUTS")

	def test_other_lines_are_left_alone(self):
		self.assertIsNone(note_for_ticket_row(row("spicy", key="ref:DISH:b"), self.lines))
		self.assertIsNone(note_for_ticket_row(row("mild", key="ref:OTHER:a", item="OTHER"), self.lines))

	def test_row_without_a_matching_id_is_matched_by_its_note(self):
		self.assertEqual(note_for_ticket_row(row("mild", key="pos:DISH:1"), self.lines), "NO NUTS")
		self.assertIsNone(note_for_ticket_row(row("spicy", key=None), self.lines))

	def test_plates_that_cannot_be_told_apart_get_every_note(self):
		lines = {("DISH", "a"): ("", "NO NUTS"), ("DISH", "b"): ("", "")}
		self.assertEqual(note_for_ticket_row(row(key=None), lines), "NO NUTS")
		lines = {("DISH", "a"): ("mild", ""), ("DISH", "b"): ("mild", "mild")}
		self.assertEqual(note_for_ticket_row(row("mild", key=None), lines), "mild")
