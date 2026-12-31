import frappe
from frappe.tests.utils import FrappeTestCase

from ury.ury.api.session_user import can_open_pos
from ury.ury.tests.factories import make_branch, make_user


class TestCanOpenPos(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		suffix = frappe.generate_hash(length=6)
		self.branch = make_branch(branch=f"_Test Open POS {suffix}").name
		company = frappe.db.get_value("Company", {}, "name")
		profile = frappe.get_doc(
			{
				"doctype": "POS Profile",
				"name": f"_Test Open POS {suffix}",
				"company": company,
				"currency": frappe.db.get_value("Company", company, "default_currency"),
				"warehouse": frappe.db.get_value("Warehouse", {"company": company}, "name"),
				"branch": self.branch,
				"role_allowed_for_billing": [{"role": "Accounts User"}],
			}
		)
		# Only the role tables matter here; skip payment-method and account validation.
		profile.flags.ignore_validate = True
		profile.insert(ignore_permissions=True, ignore_mandatory=True, ignore_links=True)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def _user(self, roles):
		email = f"open-pos-{frappe.generate_hash(length=8)}@example.com"
		return make_user(email=email, roles=roles, first_name="Open POS").name

	def _staff(self, roles):
		user = self._user(roles)
		frappe.get_doc(
			{
				"doctype": "URY User",
				"parent": self.branch,
				"parenttype": "Branch",
				"parentfield": "user",
				"user": user,
			}
		).db_insert()
		return user

	def _can_open_pos(self, user):
		frappe.set_user(user)
		try:
			return can_open_pos()
		finally:
			frappe.set_user("Administrator")

	def test_pos_roles_may_open_pos(self):
		for role in ("URY Captain", "URY Cashier", "URY Manager"):
			self.assertTrue(self._can_open_pos(self._staff([role])), role)

	def test_role_from_pos_profile_may_open_pos(self):
		self.assertTrue(self._can_open_pos(self._staff(["Accounts User"])))

	def test_department_head_may_not_open_pos(self):
		self.assertFalse(self._can_open_pos(self._staff(["URY Department Head", "Stock User"])))

	def test_user_without_branch_may_not_open_pos(self):
		self.assertFalse(self._can_open_pos(self._user(["URY Cashier"])))

	def test_guest_may_not_open_pos(self):
		self.assertFalse(self._can_open_pos("Guest"))
