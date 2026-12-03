from email import message_from_string
from itertools import count

import frappe
from frappe.tests import IntegrationTestCase
from propms.tests.utils import create_customer

from skyeng_immo.access import get_scope
from skyeng_immo.immobilier.doctype.sky_immo_settings.test_sky_immo_settings import make_user
from skyeng_immo.invitation import invite_customer
from skyeng_immo.tests.utils import make_lease, make_property

INVITER = "_test_immo_inviter@example.com"
_serial = count(1)


def make_invitee(owns: bool = False, rents: bool = False, email: str | None = "") -> tuple[str, str]:
	"""A Customer with a fresh email, optionally owning a property and renting another."""
	n = next(_serial)
	customer = create_customer(f"_Test Immo Invitee {n}")
	email = f"_test_immo_invitee_{n}@example.com" if email == "" else email
	# No primary contact here, so the app falls back to this stored copy of the email.
	frappe.db.set_value("Customer", customer, "email_id", email)
	if owns:
		make_property(f"_Test Immo Invite Owned {n}", owner=customer)
	if rents:
		unit = make_property(
			f"_Test Immo Invite Rented {n}", owner=create_customer("_Test Immo Invite Owner")
		)
		lease = make_lease(unit, customer)
		assert frappe.db.get_value("Lease", lease, "lease_status") == "Active"
	return customer, email


def make_contact(customer: str, email: str) -> None:
	"""A primary contact with `email`, which the Customer's stored copy does not know about."""
	contact = frappe.get_doc(
		{
			"doctype": "Contact",
			"first_name": "_Test",
			"email_ids": [{"email_id": email, "is_primary": 1}],
			"links": [{"link_doctype": "Customer", "link_name": customer}],
		}
	).insert(ignore_permissions=True)
	frappe.db.set_value("Customer", customer, "customer_primary_contact", contact.name)


def make_outgoing_account() -> None:
	"""A default outgoing account, so mails are queued. Frappe opens no SMTP connection in tests."""
	if not frappe.db.exists("Email Account", "_Test Immo Outgoing"):
		frappe.get_doc(
			{
				"doctype": "Email Account",
				"email_account_name": "_Test Immo Outgoing",
				"email_id": "noreply@example.com",
				"enable_outgoing": 1,
				"default_outgoing": 1,
				"smtp_server": "localhost",
				"smtp_port": 25,
				"no_smtp_authentication": 1,
			}
		).insert(ignore_permissions=True)


def sent_to(email: str) -> list[str]:
	"""Text of the messages queued for `email`, decoded from the stored MIME."""
	queues = frappe.get_all("Email Queue Recipient", filters={"recipient": email}, pluck="parent")
	return [decoded_text(frappe.db.get_value("Email Queue", q, "message")) for q in queues]


def decoded_text(raw: str) -> str:
	"""All text parts joined. The raw message is quoted-printable, which folds long lines
	(a link can be split by `=\r\n` wherever the site URL's length puts the fold)."""
	return "\n".join(
		part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8")
		for part in message_from_string(raw).walk()
		if part.get_content_maintype() == "text"
	)


class TestInvitation(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# Property Manager has no DocPerm on Customer; Sales User is the extra role it needs.
		make_user(INVITER, ["Property Manager", "Sales User"])
		make_outgoing_account()

	def invite(self, customer: str) -> dict:
		with self.set_user(INVITER):
			return invite_customer(customer)

	def test_role_follows_what_the_customer_owns_and_rents(self):
		cases = {
			"landlord": (dict(owns=True), ["Landlord"]),
			"tenant": (dict(rents=True), ["Tenant"]),
			"both": (dict(owns=True, rents=True), ["Landlord", "Tenant"]),
		}
		for label, (kwargs, roles) in cases.items():
			customer, email = make_invitee(**kwargs)
			with self.subTest(case=label):
				self.assertEqual(self.invite(customer)["roles"], roles)
				self.assertTrue(set(roles) <= set(frappe.get_roles(email)))

	def test_new_user_is_linked_scoped_and_emailed_a_sky_immo_password_link(self):
		customer, email = make_invitee(owns=True)
		result = self.invite(customer)

		self.assertTrue(result["created"])
		user = frappe.get_doc("User", email)
		self.assertTrue(user.enabled)
		self.assertEqual(user.user_type, "Website User")
		self.assertEqual(user.default_app, "skyeng_immo")
		self.assertEqual(frappe.get_all("Portal User", {"parent": customer}, pluck="user"), [email])
		# The ERPNext Customer role would open the ERPNext portal beside this app.
		self.assertNotIn("Customer", frappe.get_roles(email))
		self.assertTrue(get_scope(email).owned_properties)

		messages = sent_to(email)
		self.assertEqual(len(messages), 1)
		self.assertIn("Sky-immo", messages[0])
		self.assertIn("Your Sky-immo account is ready.", messages[0])
		self.assertIn("/sky-immo/choisir-mot-de-passe?key=", messages[0])

	def test_selected_role_invites_a_customer_before_their_property_or_lease_is_created(self):
		customer, email = make_invitee()
		frappe.db.set_value("Customer", customer, "sky_immo_role", "Tenant")

		result = self.invite(customer)

		self.assertEqual(result["roles"], ["Tenant"])
		self.assertIn("Tenant", frappe.get_roles(email))

	def test_role_chosen_at_invitation_is_saved_on_a_customer_with_no_property_or_lease(self):
		customer, email = make_invitee()

		with self.set_user(INVITER):
			result = invite_customer(customer, role="Landlord")

		self.assertEqual(result["roles"], ["Landlord"])
		self.assertTrue(result["created"])
		self.assertIn("Landlord", frappe.get_roles(email))
		self.assertEqual(frappe.db.get_value("Customer", customer, "sky_immo_role"), "Landlord")
		self.assertEqual(len(sent_to(email)), 1)

	def test_role_chosen_at_invitation_must_be_an_app_role(self):
		customer, email = make_invitee()

		with self.set_user(INVITER), self.assertRaises(frappe.ValidationError):
			invite_customer(customer, role="System Manager")
		self.assertFalse(frappe.db.exists("User", email))

	def test_role_chosen_at_invitation_needs_write_access_to_the_customer(self):
		customer, email = make_invitee()
		# Accounts User reads Customer but cannot write it.
		reader = make_user("_test_immo_invite_reader@example.com", ["Property Manager", "Accounts User"])

		with self.set_user(reader), self.assertRaises(frappe.PermissionError):
			invite_customer(customer, role="Tenant")
		self.assertFalse(frappe.db.get_value("Customer", customer, "sky_immo_role"))
		self.assertFalse(frappe.db.exists("User", email))

	def test_role_is_inferred_when_customer_has_no_selected_role(self):
		customer, _ = make_invitee(owns=True)

		self.assertEqual(self.invite(customer)["roles"], ["Landlord"])

	def test_existing_user_is_reused_and_keeps_their_roles(self):
		customer, email = make_invitee(owns=True)
		make_user(email, ["Sales User"])

		self.assertFalse(self.invite(customer)["created"])
		self.assertEqual(self.invite(customer)["user"], email)

		self.assertTrue({"Sales User", "Landlord"} <= set(frappe.get_roles(email)))
		self.assertEqual(frappe.get_all("Portal User", {"parent": customer}, pluck="user"), [email])
		self.assertEqual(len(sent_to(email)), 2)

	def test_staff_user_keeps_desk_and_their_default_app(self):
		customer, email = make_invitee(owns=True)
		make_user(email, ["Property Manager"])
		frappe.db.set_value("User", email, "default_app", "")

		self.invite(customer)

		user = frappe.get_doc("User", email)
		self.assertEqual(user.user_type, "System User")
		self.assertFalse(user.default_app)

	def test_refused_without_email_or_without_any_role(self):
		cases = {
			"no email": (make_invitee(owns=True, email=None)[0], "no email address"),
			"nothing owned, rented or chosen": (make_invitee()[0], "Choose a Sky Immo role"),
		}
		for label, (customer, message) in cases.items():
			with self.subTest(case=label):
				with self.assertRaises(frappe.ValidationError) as raised:
					self.invite(customer)
				self.assertIn(message, str(raised.exception))

	def test_disabled_user_is_refused(self):
		customer, email = make_invitee(owns=True)
		make_user(email, [])
		frappe.db.set_value("User", email, "enabled", 0)

		with self.assertRaises(frappe.ValidationError) as raised:
			self.invite(customer)
		self.assertIn("is disabled", str(raised.exception))
		self.assertFalse(sent_to(email))

	def test_missing_outgoing_email_account_is_reported(self):
		customer, _ = make_invitee(owns=True)
		frappe.db.set_value("Email Account", "_Test Immo Outgoing", "default_outgoing", 0)
		self.addCleanup(frappe.db.set_value, "Email Account", "_Test Immo Outgoing", "default_outgoing", 1)
		# Frappe keeps the outgoing account it found for the rest of the request.
		self.addCleanup(setattr, frappe.local, "outgoing_email_account", {})
		frappe.local.outgoing_email_account = {}

		with self.assertRaises(frappe.ValidationError) as raised:
			self.invite(customer)
		self.assertIn("No outgoing email account", str(raised.exception))

	def test_email_comes_from_the_primary_contact_not_the_stale_copy(self):
		customer, stale = make_invitee(owns=True)
		live = stale.replace("invitee", "live")
		make_contact(customer, live)

		self.assertEqual(self.invite(customer)["user"], live)
		self.assertFalse(frappe.db.exists("User", stale))

	def test_disabled_customer_is_refused(self):
		customer, email = make_invitee(owns=True)
		frappe.db.set_value("Customer", customer, "disabled", 1)

		with self.assertRaises(frappe.ValidationError):
			self.invite(customer)
		self.assertFalse(frappe.db.exists("User", email))

	def test_a_customer_form_opened_before_the_invitation_cannot_remove_the_link(self):
		customer, email = make_invitee(owns=True)
		stale_form = frappe.get_doc("Customer", customer)

		self.invite(customer)

		with self.assertRaises(frappe.TimestampMismatchError):
			stale_form.save(ignore_permissions=True)
		self.assertEqual(frappe.get_all("Portal User", {"parent": customer}, pluck="user"), [email])

	def test_only_staff_who_can_read_the_customer_may_invite(self):
		customer, email = make_invitee(owns=True)
		outsiders = {
			"landlord": make_user("_test_immo_invite_landlord@example.com", ["Landlord"]),
			"tenant": make_user("_test_immo_invite_tenant@example.com", ["Tenant"]),
			"sales user": make_user("_test_immo_invite_sales@example.com", ["Sales User"]),
			# Staff role but no read access to Customer.
			"manager alone": make_user("_test_immo_invite_alone@example.com", ["Property Manager"]),
		}
		for label, user in outsiders.items():
			with self.subTest(user=label), self.set_user(user):
				with self.assertRaises(frappe.PermissionError):
					invite_customer(customer)
		self.assertFalse(frappe.db.exists("User", email))
