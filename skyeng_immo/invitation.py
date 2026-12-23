"""Invite a Customer to Sky-immo from Desk.

The inviter needs a staff role and read access to the Customer. Only after both checks does the
code create the User and the Portal User row with `ignore_permissions`, since the staff member
usually cannot write either.
"""

from contextlib import contextmanager
from urllib.parse import parse_qs, urlencode, urlparse

import frappe
from frappe import _
from frappe.utils import get_url, now_datetime

from skyeng_immo.access import LANDLORD, MANAGER_ROLES, TENANT

INVITATION_TEMPLATE = "Sky Immo account invitation"
CUSTOMER_ROLE_FIELD = "sky_immo_role"


@frappe.whitelist(methods=["POST"])
def invite_customer(customer: str, role: str | None = None) -> dict:
	"""Create or reuse the user of `customer`, link them and email a link to set a password.

	A `role` given here is saved on the Customer first, so no property or lease is needed yet.
	"""
	frappe.only_for(MANAGER_ROLES)
	frappe.has_permission("Customer", "read", doc=customer, throw=True)

	if frappe.db.get_value("Customer", customer, "disabled"):
		frappe.throw(_("Customer {0} is disabled.").format(customer))

	email = get_customer_email(customer)
	if not email:
		frappe.throw(
			_("Customer {0} has no email address. Add one to their primary contact.").format(customer)
		)

	if role:
		set_selected_role(customer, role)

	roles = get_app_roles(customer)
	if not roles:
		frappe.throw(
			_(
				"Choose a Sky Immo role for customer {0}, or give them a property or an active lease first."
			).format(customer)
		)

	user, created = get_or_create_user(
		email, frappe.db.get_value("Customer", customer, "customer_name"), roles
	)
	if not created:
		user.append_roles(*roles)
		with without_erpnext_portal_role():
			user.save(ignore_permissions=True)
	link_portal_user(customer, user.name)

	try:
		send_invitation(user)
	except frappe.OutgoingEmailError:
		frappe.throw(_("No outgoing email account is set up, so the invitation cannot be sent."))

	return {"user": user.name, "roles": roles, "created": created}


def get_customer_email(customer: str) -> str:
	"""Email of the primary contact. Customer.email_id only copies it when the Customer is saved."""
	contact, stored = frappe.db.get_value("Customer", customer, ["customer_primary_contact", "email_id"])
	live = frappe.db.get_value("Contact", contact, "email_id") if contact else None
	return (live or stored or "").strip().lower()


def get_app_roles(customer: str) -> list[str]:
	"""Use the selected role, or infer it from the customer's property and leases.

	Owning a unit through its parent means the parent names the customer, so no tree walk is needed.
	"""
	selected_role = get_selected_role(customer)
	if selected_role:
		return [selected_role]

	roles = []
	if frappe.db.exists("Property", {"unit_owner": customer}):
		roles.append(LANDLORD)
	if frappe.db.exists("Lease", {"lease_customer": customer, "lease_status": "Active"}):
		roles.append(TENANT)
	return roles


def get_selected_role(customer: str) -> str | None:
	"""Return the optional role selected on Customer, if its fixture is installed."""
	if not frappe.get_meta("Customer").has_field(CUSTOMER_ROLE_FIELD):
		return None

	role = frappe.db.get_value("Customer", customer, CUSTOMER_ROLE_FIELD)
	if not role:
		return None
	validate_role(role)
	return role


def set_selected_role(customer: str, role: str) -> None:
	"""Store `role` on the Customer, which needs write access to it."""
	validate_role(role)
	frappe.has_permission("Customer", "write", doc=customer, throw=True)
	frappe.db.set_value("Customer", customer, CUSTOMER_ROLE_FIELD, role)


def validate_role(role: str) -> None:
	if role not in {LANDLORD, TENANT}:
		frappe.throw(_("Invalid Sky Immo role."))


def get_or_create_user(email: str, full_name: str, roles: list[str]):
	if frappe.db.exists("User", email):
		user = frappe.get_doc("User", email)
		if not user.enabled:
			frappe.throw(_("User {0} is disabled. Enable them before sending an invitation.").format(email))
		return user, False

	user = frappe.get_doc(
		{
			"doctype": "User",
			"email": email,
			"first_name": full_name,
			"roles": [{"role": role} for role in roles],
			"send_welcome_email": 0,
		}
	)
	with without_erpnext_portal_role():
		user.insert(ignore_permissions=True)
	return user, True


@contextmanager
def without_erpnext_portal_role():
	"""Save a User without ERPNext's Customer or Supplier role.

	ERPNext's User.on_update (`erpnext.portal.utils.set_default_role`) gives that role to a user whose
	email is on a Contact of a Customer or Supplier, and the role opens the ERPNext portal beside this
	app. Its own guard flag skips it; the flag is put back afterwards.
	"""
	previous = frappe.flags.setting_role
	frappe.flags.setting_role = True
	try:
		yield
	finally:
		frappe.flags.setting_role = previous


def send_invitation(user) -> None:
	"""Send the Sky Immo account email with a link to the branded password page."""
	user.send_login_mail(
		_("Welcome to Sky-immo"),
		"new_user",
		{
			"link": password_setup_link(user),
			"site_url": get_url(),
			"app_name": "Sky-immo",
		},
		custom_template=INVITATION_TEMPLATE,
		wrapper=None,
	)


def password_setup_link(user) -> str:
	"""Create a standard Frappe reset key and route it to Sky Immo's password page."""
	key = parse_qs(urlparse(user._reset_password()).query)["key"][0]
	return get_url(f"/sky-immo/choisir-mot-de-passe?{urlencode({'key': key})}", allow_header_override=False)


def link_portal_user(customer: str, user: str) -> None:
	"""Add `user` to the Customer's Portal Users, once.

	The row is inserted on its own instead of saving the Customer: ERPNext would give the
	user its Customer role, which opens the ERPNext portal beside this app.
	"""
	filters = {"parenttype": "Customer", "parentfield": "portal_users", "parent": customer}
	if frappe.db.exists("Portal User", {**filters, "user": user}):
		return
	idx = frappe.db.count("Portal User", filters) + 1
	frappe.get_doc({"doctype": "Portal User", **filters, "user": user, "idx": idx}).insert(
		ignore_permissions=True
	)
	# Saving a Customer form opened before this row existed would delete it. A new `modified`
	# makes that save fail with a "reload the document" error instead.
	frappe.db.set_value("Customer", customer, "modified", now_datetime(), update_modified=False)
	frappe.clear_document_cache("Customer", customer)
