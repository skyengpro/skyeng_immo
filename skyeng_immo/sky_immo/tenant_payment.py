"""The tenant pays a rent invoice online (doc/ADR: rents payement in Sky immo.md, ticket 4).

"Pay" opens local_payments' checkout page for the invoice's whole outstanding amount, through the
landlord's own gateway. No email is sent. Once the provider confirms, local_payments settles the
Payment Request and ERPNext books the Payment Entry (mode "Payment through a gateway", on the
direct-collection account); `notifications.on_payment_entry_submit` then sends the receipt and notice.
Sky Immo adds no hook of its own to that flow.
"""

import frappe
from frappe import _

from .online_payment import gateway_unavailable, payment_request_for, takes_currency, usable_gateway
from .rent_payment import owner_of_invoice

INVOICE_FIELDS = ["lease", "outstanding_amount", "docstatus", "currency"]


def _is_due(row) -> bool:
	return bool(row) and row.docstatus == 1 and row.outstanding_amount > 0


def _gateway_for(row) -> str | None:
	"""The landlord's usable gateway, if it collects in the invoice's currency."""
	gateway = usable_gateway(owner_of_invoice(row.lease))
	return gateway if gateway and takes_currency(gateway, row.currency) else None


def can_pay(invoice: str) -> bool:
	"""Show the button: the invoice is due and its landlord has a usable gateway in its currency.

	The caller has checked that the invoice is in the tenant's scope.
	"""
	row = frappe.db.get_value("Sales Invoice", invoice, INVOICE_FIELDS, as_dict=True)
	return _is_due(row) and bool(_gateway_for(row))


def pay(invoice: str) -> str:
	"""Return the checkout link of the invoice's payment request, made or reused for this payment.

	The caller has checked that the invoice is in the tenant's scope. Raises with a message the tenant
	can act on for every refusal, including a payment already underway on the invoice.
	"""
	# Locked until the commit, as payment_request_for expects: a second click waits, then reuses.
	row = frappe.db.get_value("Sales Invoice", invoice, INVOICE_FIELDS, as_dict=True, for_update=True)
	if not _is_due(row):
		frappe.throw(_("This invoice is not due: it is already paid or cancelled."), title=_("Not due"))
	gateway = _gateway_for(row)
	if not gateway:
		gateway_unavailable()
	email = frappe.db.get_value("User", frappe.session.user, "email")
	return payment_request_for(invoice, gateway, email).payment_url
