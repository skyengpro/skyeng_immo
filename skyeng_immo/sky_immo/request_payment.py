"""The landlord asks the tenants to pay a rent invoice (doc/ADR: rents payement in Sky immo.md, ticket 3).

With a gateway (local_payments installed and a row for the landlord in Sky Immo Settings), the tenants of
the lease get a link to pay online; without one, a plain reminder. At most one request per invoice per
day, whichever path, kept on the invoice (``sky_immo_payment_requested_on``).

Who: the rule of "Mark as paid", without its setting: a portal user of the property's owner. In mode B,
the property manager acts on the customer's own properties by being a portal user of its Customer.
"""

import frappe
from frappe import _
from frappe.utils import get_fullname, getdate, today

from .maintenance import is_linked_to
from .notifications import INVOICE_CONTEXT_FIELDS, invoice_context, send, tenant_recipients
from .online_payment import landlord_gateway, payment_request_for
from .rent_payment import owner_of_invoice, owns_due_invoice

REQUESTED_ON = "sky_immo_payment_requested_on"


def can_request_payment(invoice: str, user: str) -> bool:
	"""Show the button: the invoice is due and the user is linked to its owner. No setting involved."""
	return owns_due_invoice(invoice, user)


def requested_today(requested_on) -> bool:
	return bool(requested_on) and getdate(requested_on) == getdate(today())


def request_payment(invoice: str) -> str:
	"""Email the tenants of the invoice's lease; return "link" or "reminder", the email they got.

	The caller has checked that the invoice is in the user's scope. Raises with a message the landlord
	can act on for every refusal; nothing is written or sent then.
	"""
	user = frappe.session.user
	# Locked until the commit: a second request sent at once waits here, then finds today's date.
	row = frappe.db.get_value(
		"Sales Invoice",
		invoice,
		["docstatus", REQUESTED_ON, *INVOICE_CONTEXT_FIELDS],
		as_dict=True,
		for_update=True,
	)
	owner = owner_of_invoice(row.lease) if row else None
	if not row or not is_linked_to(user, owner):
		frappe.throw(
			_("Only the owner of the property can request payment of this invoice."), frappe.PermissionError
		)
	if row.docstatus != 1 or row.outstanding_amount <= 0:
		frappe.throw(_("This invoice is not due: it is already paid or cancelled."), title=_("Not due"))
	if requested_today(row.get(REQUESTED_ON)):
		frappe.throw(
			_("Payment of this invoice was already requested today. You can ask again tomorrow."),
			title=_("Already requested today"),
		)

	# The tenants of the lease, not the invoice's payer.
	tenant = frappe.db.get_value("Lease", row.lease, "lease_customer")
	recipients = [r for r in tenant_recipients(tenant) if r.email] if tenant else []
	if not recipients:
		frappe.throw(
			_("The tenant of this lease has no email address. Ask your property manager to add one."),
			title=_("No email address"),
		)

	gateway = landlord_gateway(owner)
	if gateway:
		request = payment_request_for(invoice, gateway, recipients[0].email)
		key, context = "Payment request", invoice_context(row, payment_url=request.payment_url)
	else:
		key, context = "Payment reminder", invoice_context(row)

	if not send(key, recipients, context, ("Sales Invoice", invoice)):
		frappe.throw(
			_("The email could not be sent. Contact your property manager."), title=_("Email not sent")
		)

	frappe.db.set_value("Sales Invoice", invoice, REQUESTED_ON, today(), update_modified=False)
	frappe.get_doc("Sales Invoice", invoice).add_comment(
		"Info", _("Payment requested by {0} in Sky Immo.").format(get_fullname(user))
	)
	return "link" if gateway else "reminder"
