import frappe
from frappe.tests import IntegrationTestCase

from skyeng_immo.user_context import USER_STATE, as_administrator


class TestAsAdministrator(IntegrationTestCase):
	def test_puts_the_caller_back_after_the_block(self):
		with self.set_user("Guest"):
			frappe.local.form_dict = frappe._dict(name="x")
			session = frappe.local.session
			with as_administrator():
				self.assertEqual(frappe.session.user, "Administrator")
				frappe.flags.ignore_account_permission = True
			self.assertIs(frappe.local.session, session)
			self.assertEqual(frappe.session.user, "Guest")
			self.assertEqual(frappe.local.form_dict, {"name": "x"})
			self.assertFalse(frappe.flags.ignore_account_permission)

	def test_puts_the_caller_back_when_the_block_raises(self):
		with self.set_user("Guest"):
			with self.assertRaises(frappe.ValidationError), as_administrator():
				frappe.throw("refused")
			self.assertEqual(frappe.session.user, "Guest")

	def test_restores_everything_set_user_replaces(self):
		before = dict(iter(frappe.local))
		frappe.set_user("Guest")
		replaced = {name for name, value in iter(frappe.local) if before.get(name) is not value}
		frappe.set_user("Administrator")
		self.assertLessEqual(replaced, {*USER_STATE, "cache"})
