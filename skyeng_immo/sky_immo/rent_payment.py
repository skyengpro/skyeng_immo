"""The landlord marks a rent invoice as paid (doc/ADR: rents payement in Sky immo.md, ticket 2).

The landlord says the rent reached them outside the app (cash, MoMo transfer). The invoice is settled
for its whole outstanding amount by one Payment Entry, booked on the company's direct-collection account
with the "outside the app" mode, and marked with who confirmed it (``sky_immo_confirmed_by``).

Who: the same rule as maintenance decisions, a portal user of the property's owner. In mode B, the
property manager decides on the customer's own properties by being a portal user of its Customer.
"""

import frappe
from frappe import _
from frappe.utils import formatdate, getdate, today

from skyeng_immo.user_context import as_administrator

from .maintenance import effective_owner, is_linked_to

REFERENCE_MAX_LENGTH = 140  # Payment Entry.reference_no is a Data field


def _settings() -> frappe._dict:
	settings = frappe.get_cached_doc("Sky Immo Settings")
	return frappe._dict(
		enabled=bool(settings.allow_landlord_mark_paid),
		mode=settings.landlord_paid_mode,
		accounts={row.company: row.account for row in settings.direct_collection_accounts if row.account},
	)


def _owner_of_invoice(lease: str | None) -> str | None:
	return effective_owner(frappe.db.get_value("Lease", lease, "property")) if lease else None


def can_mark_paid(invoice: str, user: str) -> bool:
	"""Show the button: the setting is on, the invoice is due, and the user is linked to its owner."""
	if not _settings().enabled:
		return False
	row = frappe.db.get_value(
		"Sales Invoice", invoice, ["lease", "outstanding_amount", "docstatus"], as_dict=True
	)
	if not row or row.docstatus != 1 or row.outstanding_amount <= 0:
		return False
	return is_linked_to(user, _owner_of_invoice(row.lease))


def mark_paid(invoice: str, posting_date: str, reference: str | None = None) -> str:
	"""Settle `invoice` in full and return the submitted Payment Entry's name.

	The caller has checked that the invoice is in the user's scope. Raises with a message the landlord
	can act on for every refusal; nothing is written then.
	"""
	user = frappe.session.user
	# Locked until the commit: a second confirmation waits here, then finds nothing outstanding.
	row = frappe.db.get_value(
		"Sales Invoice",
		invoice,
		["lease", "company", "posting_date", "outstanding_amount", "docstatus"],
		as_dict=True,
		for_update=True,
	)
	if not row or not is_linked_to(user, _owner_of_invoice(row.lease)):
		frappe.throw(
			_("Only the owner of the property can mark this invoice as paid."), frappe.PermissionError
		)

	settings = _settings()
	if not settings.enabled:
		frappe.throw(_("Landlords cannot mark invoices as paid on this site."), title=_("Not available"))
	if row.docstatus != 1 or row.outstanding_amount <= 0:
		frappe.throw(_("This invoice is not due: it is already paid or cancelled."), title=_("Not due"))
	if not settings.mode:
		frappe.throw(
			_("No mode of payment is set for payments outside the app. Ask your property manager."),
			title=_("Not configured"),
		)
	account = settings.accounts.get(row.company)
	if not account:
		frappe.throw(
			_("Company {0} has no direct-collection account. Ask your property manager.").format(row.company),
			title=_("Not configured"),
		)

	paid_on = getdate(posting_date)
	if paid_on > getdate(today()):
		frappe.throw(_("The payment date cannot be in the future."), title=_("Invalid date"))
	if paid_on < getdate(row.posting_date):
		frappe.throw(
			_("The payment date cannot be before the invoice date ({0}).").format(
				formatdate(row.posting_date)
			),
			title=_("Invalid date"),
		)
	reference = (reference or "").strip()
	if len(reference) > REFERENCE_MAX_LENGTH:
		frappe.throw(
			_("The reference is too long: {0} characters at most.").format(REFERENCE_MAX_LENGTH),
			title=_("Reference too long"),
		)

	requests = _open_online_requests(invoice)

	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

	# Scope and ownership were checked above. ERPNext checks Payment Entry and Company permissions
	# with no flag to skip them, and landlords hold none (frappe/permissions.py, has_permission).
	with as_administrator():
		for name in requests:
			# local_payments voids the request's open sessions on cancel, so its link stops working.
			frappe.get_doc("Payment Request", name).cancel()
		pe = get_payment_entry("Sales Invoice", invoice, bank_account=account, reference_date=paid_on)
		pe.mode_of_payment = settings.mode
		pe.posting_date = paid_on
		pe.reference_date = paid_on
		# Required on a Bank account (PaymentEntry.validate_transaction_reference): the invoice stands in.
		pe.reference_no = reference or invoice
		pe.sky_immo_confirmed_by = user
		pe.insert()
		pe.submit()

	frappe.get_doc("Sales Invoice", invoice).add_comment(
		"Info",
		_("Marked as paid by {0} in Sky Immo ({1}).").format(frappe.utils.get_fullname(user), pe.name),
	)
	return pe.name


def _open_online_requests(invoice: str) -> list[str]:
	"""Payment Requests of the invoice to cancel before recording; refuse while a payment is underway.

	Only with local_payments: its sessions say whether the tenant is paying online right now.
	"""
	if "local_payments" not in frappe.get_installed_apps():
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
