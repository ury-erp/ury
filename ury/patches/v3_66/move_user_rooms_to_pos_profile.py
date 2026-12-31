"""Move the room of each Branch user to the Rooms list of their counter (POS Profile).

A counter's rooms limit all of its users, while the old room limited one person
and an empty one meant every room. So a counter gets rooms only when everyone it
limits had one; otherwise its list stays empty and the old rooms are logged.
`URY User.room` keeps its values. Counters that already have rooms are skipped,
so the patch is safe to run again.
"""

from collections import defaultdict

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

LOG_TITLE = "Rooms not moved to POS Profile"


def execute():
	# Custom Field fixtures are synced after the patches.
	create_custom_fields(
		{
			"POS Profile": [
				{
					"fieldname": "custom_rooms",
					"fieldtype": "Table MultiSelect",
					"options": "Multiple Rooms",
					"label": "Rooms",
					"insert_after": "applicable_for_users",
				}
			]
		}
	)
	for branch in frappe.get_all("URY User", {"parenttype": "Branch", "room": ["is", "set"]}, pluck="parent", distinct=True):
		_move_branch(branch)


def _move_branch(branch):
	rooms_of = defaultdict(set)
	for row in frappe.get_all("URY User", {"parenttype": "Branch", "parent": branch}, ["user", "room"]):
		rooms_of[row.user].add(row.room)

	profiles = frappe.get_all("POS Profile", {"branch": branch}, pluck="name")
	users_of = {name: _listed_users(name) for name in profiles}
	listed = set().union(*users_of.values())

	for name in profiles:
		if frappe.db.exists("Multiple Rooms", {"parenttype": "POS Profile", "parent": name}):
			continue
		# A user on no counter works on all of them.
		limited = {
			user: rooms
			for user, rooms in rooms_of.items()
			if (user in users_of[name] or user not in listed) and _is_limited(user, name)
		}
		if any(not room for rooms in limited.values() for room in rooms):
			_log(name, limited)
		else:
			_set_rooms(name, sorted(set().union(*limited.values())))


def _listed_users(profile):
	return {
		user
		for child in ("POS Profile User", "POS Profile Captain")
		for user in frappe.get_all(child, {"parenttype": "POS Profile", "parent": profile}, pluck="user")
	}


def _is_limited(user, profile):
	"""Managers were never limited to their room, and disabled users do not count."""
	if not frappe.db.get_value("User", user, "enabled"):
		return False
	managers = frappe.get_all(
		"Role Permitted",
		{"parenttype": "POS Profile", "parent": profile, "parentfield": "transfer_role_permissions"},
		pluck="role",
	)
	return not {"System Manager", *managers} & set(frappe.get_roles(user))


def _set_rooms(profile, rooms):
	for idx, room in enumerate(rooms, 1):
		frappe.get_doc(
			{
				"doctype": "Multiple Rooms",
				"parenttype": "POS Profile",
				"parentfield": "custom_rooms",
				"parent": profile,
				"idx": idx,
				"room": room,
			}
		).db_insert()
	frappe.clear_document_cache("POS Profile", profile)


def _log(profile, limited):
	if not any(room for rooms in limited.values() for room in rooms):
		return
	lines = [f"{user}: {', '.join(sorted(filter(None, rooms))) or 'all rooms'}" for user, rooms in limited.items()]
	frappe.log_error(
		title=LOG_TITLE,
		message="\n".join(
			[f"POS Profile {profile} covers all rooms, because some of its users had no room.",
			"Set its Rooms list to limit it. The old rooms were:", *lines]
		),
	)
