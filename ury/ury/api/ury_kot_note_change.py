"""Put a changed note on the tickets the kitchen already has.

Only the wording changes: quantities, item states and stock are left alone.
Added plates still get their own ticket, and then the plates already sent keep
their note.
"""

import frappe
from frappe.utils import flt

from ury.ury.api.realtime import publish_to_branch
from ury.ury.api.ury_kot_remaining_quantity import ORDER_KOT_TYPES


def apply_note_changes(invoice_id, previous_items, items, previous_comments, comments):
    """Update the unserved tickets of an order whose dish or order note changed."""
    lines = sent_lines(previous_items, items)
    dish_notes = any(old != new for old, new in lines.values())
    order_changed = order_note_changed(previous_comments, comments)
    if not (dish_notes or order_changed):
        return

    tickets = {ticket.name: ticket for ticket in _open_tickets(invoice_id)}
    if not tickets:
        return
    touched = _update_dish_notes(list(tickets), lines) if dish_notes else set()
    if order_changed:
        values = {"comments": comments.strip(), "order_note_changed": 1}
        frappe.db.bulk_update("URY KOT", {name: values for name in tickets})
        touched = set(tickets)

    for name in touched:
        _refresh_kitchen_screen(tickets[name])


def sent_lines(previous_items, items):
    """Map (item code, line key) -> (old note, new note) for dishes already sent."""
    # Only lines whose saved note is known can be compared.
    saved = {
        _line(row): (str(row.get("saved_comment") or "").strip(), flt(row.get("qty")))
        for row in previous_items or []
        if _line(row) and "saved_comment" in row
    }
    lines = {}
    for item in items or []:
        line = _line(item)
        if line in saved and flt(item.get("qty")) > 0:
            old, saved_qty = saved[line]
            new = str(item.get("comment") or item.get("comments") or "").strip()
            # A new note that comes with more plates belongs to the new plates,
            # which get their own ticket.
            lines[line] = (old, old if flt(item.get("qty")) > saved_qty else new)
    return lines


def order_note_changed(previous_note, note):
    """`None` means the caller did not send a note, so nothing changed."""
    return note is not None and note.strip() != (previous_note or "").strip()


def note_for_ticket_row(row, lines):
    """New note for one ticket row, or None if it keeps the one it shows."""
    by_ref = {"ref:{0}:{1}".format(*line): notes for line, notes in lines.items()}
    if row.reservation_line_key in by_ref:
        old, new = by_ref[row.reservation_line_key]
        return new if new != old else None

    # A screen that sends no line id leaves one that does not match the bill's:
    # match the dish and the note on show. Plates that cannot be told apart get
    # every note that applies to them.
    shown = (row.comments or "").strip()
    matches = [notes for line, notes in lines.items() if line[0] == row.item and notes[0] == shown]
    if all(old == new for old, new in matches):
        return None
    return " / ".join(dict.fromkeys(new for _old, new in matches if new))


def _line(row):
    """One dish line: item code and the key shared by its saved and sent rows."""
    item_code = row.get("item") or row.get("item_code")
    key = row.get("reservation_line_key")
    return (item_code, key) if item_code and key else None


def _open_tickets(invoice_id):
    """Tickets the kitchen has not served yet."""
    return frappe.get_all(
        "URY KOT",
        filters={
            "invoice": invoice_id,
            "docstatus": 1,
            "type": ["in", ORDER_KOT_TYPES],
            "order_status": ["!=", "Served"],
        },
        fields=["name", "branch", "production", "pos_profile"],
    )


def _update_dish_notes(ticket_names, lines):
    """Write the new notes and return the names of the tickets that changed."""
    rows = frappe.get_all(
        "URY KOT Items",
        filters={"parent": ["in", ticket_names], "parenttype": "URY KOT"},
        fields=["name", "parent", "item", "comments", "reservation_line_key"],
    )
    updates, touched = {}, set()
    for row in rows:
        note = note_for_ticket_row(row, lines)
        if note is not None:
            updates[row.name] = {"comments": note, "note_changed": 1}
            touched.add(row.parent)
    if updates:
        frappe.db.bulk_update("URY KOT Items", updates)
    return touched


def _refresh_kitchen_screen(ticket):
    """Reload the screen and sound the alert; no new card is added."""
    channel = "{}_{}_{}".format("kot_update", ticket.branch, ticket.production)
    audio_file = frappe.db.get_value("POS Profile", ticket.pos_profile, "custom_kot_alert_sound", cache=True)
    publish_to_branch(
        ticket.branch, channel, {"reload": True, "audio_file": audio_file}, after_commit=True
    )
