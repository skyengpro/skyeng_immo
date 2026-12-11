"""Online rent payment through local_payments (doc/ADR: rents payement in Sky immo.md, tickets 3 and 4).

Sky-immo works on a site without local_payments: there, no landlord has a gateway and nothing here
imports it.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from skyeng_immo.user_context import as_administrator

# Payment Request statuses (payment_request.json). A Requested one is waiting for the tenant.
REQUESTED = "Requested"
# Statuses staff move a request to in the desk: Sky-immo leaves those requests to them.
HANDLED_IN_DESK = ("Initiated", "Partially Paid", "Payment Ordered")


def has_local_payments() -> bool:
	return "local_payments" in frappe.get_installed_apps()


def open_requests(invoice: str) -> list[str]:
	"""Submitted, unpaid Payment Requests of the invoice; refuse while a payment is underway on one.

	Only with local_payments: its sessions say whether the tenant is paying online right now.
	"""
	if not has_local_payments():
		return []
	from local_payments import lifecycle
	from local_payments.reconcile import AUTH_DONE

	requests = frappe.get_all(
		"Payment Request",
		filters={
			"reference_doctype": "Sales Invoice",
			"reference_name": invoice,
			"docstatus": 1,
			"status": ["!=", "Paid"],
		},
		pluck="name",
	)
	if not requests:
		return []
	underway = _("An online payment is in progress on this invoice. Try again later.")
	try:
		# No wait: local_payments locks a session, then the invoice; this side already holds the invoice.
		sessions = frappe.db.get_values(
			"Local Payment",
			{"reference_doctype": "Payment Request", "reference_docname": ["in", requests]},
			["name", "status", "authorization"],
			as_dict=True,
			for_update=True,
			wait=False,
		)
	except frappe.QueryTimeoutError:
		frappe.throw(underway, title=_("Payment in progress"))

	if any(s.status == lifecycle.PAID and s.authorization != AUTH_DONE for s in sessions) or (
		sessions
		and frappe.db.exists(
			"Local Payment Attempt",
			{
				"parenttype": "Local Payment",
				"parent": ["in", [s.name for s in sessions]],
				"status": ["in", [lifecycle.INITIATED, lifecycle.PENDING, lifecycle.UNRESOLVED]],
			},
		)
	):
		frappe.throw(underway, title=_("Payment in progress"))
	return requests


def landlord_gateway(owner: str | None) -> str | None:
	"""Payment Gateway Account set for this landlord (Customer) in Sky Immo Settings, if any."""
	if not owner or not has_local_payments():
		return None
	rows = frappe.get_cached_doc("Sky Immo Settings").landlord_gateways
	return next((row.payment_gateway_account for row in rows if row.landlord == owner), None)


def usable_gateway(owner: str | None) -> str | None:
	"""The landlord's gateway account, only when a payment link can be made with it right now.

	Needs the online mode of payment, an existing account, and an enabled local_payments gateway.
	"""
	account = landlord_gateway(owner)
	if not account or not frappe.get_cached_doc("Sky Immo Settings").online_payment_mode:
		return None
	gateway = frappe.db.get_value("Payment Gateway Account", account, "payment_gateway")
	if not gateway:
		return None
	from local_payments.gateway import SETTINGS_DOCTYPES

	settings_doctype, settings_name = frappe.db.get_value(
		"Payment Gateway", gateway, ["gateway_settings", "gateway_controller"]
	) or (None, None)
	if settings_doctype not in SETTINGS_DOCTYPES or not settings_name:
		return None
	return account if frappe.db.get_value(settings_doctype, settings_name, "enabled") else None


def takes_currency(gateway_account: str, currency: str | None) -> bool:
	"""The gateway account collects in `currency`.

	ERPNext refuses a Payment Request in another currency (PaymentRequest.validate_currency).
	"""
	return (
		bool(currency)
		and frappe.db.get_value("Payment Gateway Account", gateway_account, "currency") == currency
	)


def gateway_unavailable():
	frappe.throw(
		_("Online payment is not available for this invoice right now. Contact your property manager."),
		title=_("Online payment unavailable"),
	)


def payment_request_for(invoice: str, gateway_account: str, email_to: str | None = None) -> Document:
	"""A submitted Payment Request with its link, for the invoice's whole outstanding amount.

	An open request with the same gateway account and amount is reused; other open ones are cancelled,
	which closes their links. The caller has checked the invoice is in scope and due, and locked it.
	"""
	mode = frappe.get_cached_doc("Sky Immo Settings").online_payment_mode
	# ERPNext would create a request with no gateway and no link for a missing account (get_gateway_details).
	if not mode or not frappe.db.exists("Payment Gateway Account", gateway_account):
		gateway_unavailable()
	if not takes_currency(gateway_account, frappe.db.get_value("Sales Invoice", invoice, "currency")):
		gateway_unavailable()

	requests = open_requests(invoice)
	if frappe.db.exists(
		"Payment Request", {"reference_doctype": "Sales Invoice", "reference_name": invoice, "docstatus": 0}
	):
		# make_payment_request would take over this draft and leave it unsubmitted, with no link.
		_handled_in_desk()
	rows = frappe.get_all(
		"Payment Request",
		filters={"name": ["in", requests or [""]]},
		fields=["name", "status", "payment_gateway_account", "grand_total", "payment_url"],
	)
	if any(row.status in HANDLED_IN_DESK for row in rows):
		_handled_in_desk()

	outstanding = flt(frappe.db.get_value("Sales Invoice", invoice, "outstanding_amount"))
	reused = next(
		(
			row.name
			for row in rows
			if row.status == REQUESTED
			and row.payment_gateway_account == gateway_account
			and flt(row.grand_total) == outstanding
			and row.payment_url
		),
		None,
	)

	from erpnext.accounts.doctype.payment_request.payment_request import make_payment_request

	# Scope was checked by the caller. ERPNext checks Payment Request and Sales Invoice permissions
	# with no flag to skip them, and landlords and tenants hold none (payment_request.py, make_payment_request).
	with as_administrator():
		# Failed ones too: ERPNext deducts every submitted request from the amount it may still request.
		for row in rows:
			if row.name != reused:
				frappe.get_doc("Payment Request", row.name).cancel()
		try:
			if reused:
				request = frappe.get_doc("Payment Request", reused)
				# Asks the gateway again, which refuses once disabled; local_payments returns the same session.
				request.payment_url = request.get_payment_url()
			else:
				request = make_payment_request(
					dt="Sales Invoice",
					dn=invoice,
					payment_gateway_account=gateway_account,
					mode_of_payment=mode,
					recipient_id=email_to,
					mute_email=1,
					submit_doc=1,
					return_doc=1,
				)
		except frappe.ValidationError:
			frappe.clear_last_message()
			frappe.log_error(
				"Sky Immo: payment link not available",
				reference_doctype="Sales Invoice",
				reference_name=invoice,
				defer_insert=True,
			)
			gateway_unavailable()

	# ERPNext leaves the link empty when the gateway refuses the request (set_payment_request_url).
	if not request.payment_url:
		gateway_unavailable()
	return request


def _handled_in_desk():
	frappe.throw(
		_("A payment request on this invoice is being handled in the desk. Contact your property manager."),
		title=_("Payment request in the desk"),
	)
