"""Data entry rules the app relies on, checked when staff save in the desk (EP-01, "Desk setup").

* a Property always has an owner: its own ``unit_owner`` or that of one of its parent properties,
  even when it is the company itself. That is what decides which landlord sees it;
* a Lease has a single Customer, used as tenant and as payer on every lease line:
  that is what decides which tenant sees it and its invoices;
* a Lease is billed in its company's currency, on every lease line and for its deposit. PropMS
  defaults both to USD: a foreign-currency invoice is booked to the customer at its exchange rate,
  so its outstanding amount is no longer in the invoice's currency, and no gateway takes it.
"""

import frappe
from frappe import _
from frappe.utils import flt


def validate_property(doc, method=None):
	if not doc.unit_owner and not _parent_has_owner(doc.get("parent_property")):
		frappe.throw(
			_(
				"Please set the owner (Unit Owner) of {0}, or of one of its parent properties. Use the company's own Customer when it owns the property."
			).format(frappe.bold(doc.name1 or doc.name)),
			title=_("Owner missing"),
		)


def _parent_has_owner(parent: str | None) -> bool:
	from .maintenance import effective_owner

	return bool(effective_owner(parent))


def validate_lease(doc, method=None):
	validate_lease_currency(doc)
	validate_lease_customer(doc)


def validate_lease_currency(doc):
	"""Every lease line and the deposit in the company's currency.

	A value nobody chose is set to it: empty, or PropMS's own default on a line or lease not saved
	yet. Any other currency is refused, so an amount is never silently read in another currency.
	"""
	company = doc.company or frappe.db.get_value("Property", doc.property, "company")
	currency = company and frappe.get_cached_value("Company", company, "default_currency")
	if not currency:
		return  # PropMS asks for the property, and ERPNext for the company's currency.

	before = doc.get_doc_before_save()
	saved_lines = {row.name for row in before.get("lease_item")} if before else set()
	line_default = frappe.get_meta("Lease Item").get_field("currency_code").default
	for row in doc.get("lease_item") or []:
		if not row.currency_code or (row.name not in saved_lines and row.currency_code == line_default):
			row.currency_code = currency
		elif row.currency_code != currency:
			frappe.throw(
				_("Row {0}: {1} is in {2}, but leases of company {3} are billed in {4}.").format(
					row.idx, row.lease_item, row.currency_code, company, currency
				),
				title=_("Wrong currency"),
			)

	deposit_default = frappe.get_meta("Lease").get_field("security_deposit_currency").default
	if (
		not doc.security_deposit_currency
		or not flt(doc.security_deposit)
		or (not before and doc.security_deposit_currency == deposit_default)
	):
		doc.security_deposit_currency = currency
	elif doc.security_deposit_currency != currency:
		frappe.throw(
			_("The security deposit is in {0}, but leases of company {1} are billed in {2}.").format(
				doc.security_deposit_currency, company, currency
			),
			title=_("Wrong currency"),
		)


def validate_lease_customer(doc):
	customer = doc.customer or doc.lease_customer
	if not customer:
		return  # PropMS already asks for it before invoicing.
	if doc.lease_customer and doc.customer and doc.lease_customer != doc.customer:
		frappe.throw(
			_(
				"A lease has a single tenant: Customer ({0}) and Lease Customer ({1}) must be the same."
			).format(doc.customer, doc.lease_customer),
			title=_("Several customers on one lease"),
		)
	doc.customer = doc.lease_customer = customer

	for row in doc.get("lease_item") or []:
		if not row.paid_by:
			row.paid_by = customer
		elif row.paid_by != customer:
			frappe.throw(
				_("Row {0}: {1} is paid by {2}, but the tenant of this lease is {3}.").format(
					row.idx, row.lease_item, row.paid_by, customer
				),
				title=_("Several customers on one lease"),
			)
