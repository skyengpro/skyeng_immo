"""What the Sky Immo print formats show that the printed document does not hold itself.

Exposed to Jinja through `hooks.jinja`. Each function reads only what is tied to the document it is
given, so it shows no more than printing that document already allows: the app's `download` checks the
scope first, desk staff need print permission on the document.
"""

import frappe

from . import data
from .rent_payment import owner_of_invoice

# Names of the formats, shipped as fixtures and used by `api.download`.
RENT_INVOICE = "Sky Immo Rent Invoice"
RECEIPT = "Sky Immo Receipt"


def _unit(lease: str | None) -> str | None:
	prop = lease and frappe.db.get_value("Lease", lease, "property")
	return data.ref_for(prop, {})["displayName"] if prop else None


def _landlord(lease: str | None) -> str | None:
	owner = owner_of_invoice(lease)
	return owner and (frappe.db.get_value("Customer", owner, "customer_name") or owner)


def sky_immo_rent_invoice(doc) -> dict:
	"""Unit, landlord and payments of a rent invoice."""
	return {
		"unit": _unit(doc.get("lease")),
		"landlord": _landlord(doc.get("lease")),
		"payments": data.payments_for([doc.name]) if doc.docstatus == 1 else [],
	}


def sky_immo_receipt(doc) -> dict:
	"""The rent invoices a payment settles, each with its period and unit, and their landlord."""
	refs = [ref for ref in doc.get("references") or [] if ref.reference_doctype == "Sales Invoice"]
	names = [ref.reference_name for ref in refs]
	rows = names and frappe.get_all(
		"Sales Invoice",
		filters={"name": ["in", names]},
		fields=["name", "lease", "from_date", "to_date"],
		ignore_permissions=True,
	)
	invoices = {row.name: row for row in rows or []}
	lines = []
	for ref in refs:
		invoice = invoices.get(ref.reference_name) or frappe._dict(lease=None)
		lines.append(
			{
				"invoice": ref.reference_name,
				"from_date": invoice.from_date,
				"to_date": invoice.to_date,
				"unit": _unit(invoice.lease),
				"amount": ref.allocated_amount,
			}
		)
	landlords = {_landlord(invoice.lease) for invoice in invoices.values()} - {None}
	return {
		"lines": lines,
		"landlord": landlords.pop() if len(landlords) == 1 else None,
		"paid_by": data.payment_kinds().get(doc.mode_of_payment),
		**_payer_contact(doc),
	}


def _payer_contact(doc) -> dict:
	"""Email and mobile of the paying Customer: the payment's own contact first, else the Customer's."""
	customer = frappe._dict()
	if doc.party_type == "Customer" and doc.party:
		customer = (
			frappe.db.get_value("Customer", doc.party, ["email_id", "mobile_no"], as_dict=True) or customer
		)
	return {"payer_email": doc.get("contact_email") or customer.email_id, "payer_mobile": customer.mobile_no}
