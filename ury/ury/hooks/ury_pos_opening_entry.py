import frappe

def set_cashier_room(doc,method):
    room = frappe.db.get_value("URY User", {"parent": doc.branch, "user": doc.user}, "room")
    if room:
        doc.custom_room = room
