import frappe
from frappe.permissions import add_permission, update_permission_property
from frappe.tests.utils import FrappeTestCase

from ury.patches.v2_0 import default_permissions
from ury.patches.v3_50 import remove_user_permlevel1_access as patch_module
from ury.ury.api.session_user import get_session_user_access
from ury.ury.tests.factories import make_user

ROLES = ("URY Captain", "URY Cashier")


def _perm(role, permlevel):
	return frappe.db.get_value(
		"Custom DocPerm",
		{"parent": "User", "role": role, "permlevel": permlevel},
		["read", "write", "create"],
		as_dict=True,
	)


def _make_staff(role):
	"""A user with one role, self-shared with write like every real user (User.on_update)."""
	email = f"permlevel-{frappe.generate_hash(length=8)}@example.com"
	user = make_user(email=email, roles=[role], first_name="Staff")
	user.share_with_self()
	return user


def _seed_old_grant(role):
	"""Recreate the pre-fix state: level-1 read + write on User."""
	add_permission("User", role, 1)
	update_permission_property("User", role, 1, "read", 1, validate=False)
	update_permission_property("User", role, 1, "write", 1, validate=False)
	frappe.clear_cache(doctype="User")


class TestRemoveUserPermlevel1Access(FrappeTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")

	def test_patch_deletes_level1_rows(self):
		for role in ROLES:
			_seed_old_grant(role)
			self.assertEqual(_perm(role, 1).write, 1)

		patch_module.execute()

		for role in ROLES:
			self.assertIsNone(_perm(role, 1), role)
			self.assertEqual(_perm(role, 0).read, 1, f"{role} keeps level-0 read")

	def test_patch_is_idempotent(self):
		_seed_old_grant("URY Captain")
		patch_module.execute()
		patch_module.execute()
		self.assertIsNone(_perm("URY Captain", 1))

	def test_patch_leaves_manager_rows_alone(self):
		before = (_perm("URY Manager", 0), _perm("URY Manager", 1))
		patch_module.execute()
		self.assertEqual((_perm("URY Manager", 0), _perm("URY Manager", 1)), before)

	def test_baseline_creates_no_level1_rows(self):
		for role in ROLES:
			frappe.db.delete("Custom DocPerm", {"parent": "User", "role": role, "permlevel": 1})
		default_permissions.execute()
		for role in ROLES:
			self.assertIsNone(_perm(role, 1), role)
			self.assertEqual(_perm(role, 0).read, 1, role)

	def test_old_grant_allowed_escalation(self):
		"""Control: with the pre-fix grant a Captain can make themselves System Manager."""
		_seed_old_grant("URY Captain")
		user = _make_staff("URY Captain")
		frappe.set_user(user.name)
		doc = frappe.get_doc("User", user.name)
		doc.append("roles", {"role": "System Manager"})
		doc.save()
		frappe.set_user("Administrator")
		self.assertIn("System Manager", frappe.get_roles(user.name))

	def test_restaurant_role_cannot_escalate_own_user(self):
		for role in ROLES:
			_seed_old_grant(role)
		patch_module.execute()

		for role in ROLES:
			user = _make_staff(role)
			frappe.set_user(user.name)

			doc = frappe.get_doc("User", user.name)
			doc.append("roles", {"role": "System Manager"})
			doc.restrict_ip = "0.0.0.0/0"
			doc.first_name = "Edited"
			doc.save()

			frappe.set_user("Administrator")
			stored = frappe.get_doc("User", user.name)
			self.assertNotIn("System Manager", [r.role for r in stored.roles], role)
			self.assertFalse(stored.restrict_ip, role)
			self.assertEqual(stored.first_name, "Edited", "level-0 self edit must still work")

	def test_session_user_access_returns_own_roles_without_level1(self):
		patch_module.execute()
		for role in ROLES:
			user = _make_staff(role)
			frappe.set_user(user.name)

			# What the browser gets from GET /api/resource/User/<self>: level-1 fields stripped.
			from frappe.client import get as client_get

			self.assertFalse(client_get("User", user.name).get("roles"), "User doc hides level-1 roles")

			access = get_session_user_access()
			self.assertEqual(access["user"], user.name)
			self.assertIn(role, access["roles"])
			self.assertNotIn("System Manager", access["roles"])
			frappe.set_user("Administrator")

	def test_session_user_access_rejects_guest(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			get_session_user_access()
