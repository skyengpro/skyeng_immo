"""Landlords register their tenants and manage the leases of their properties.

See doc/plan-landlord-registers-tenants.md. Only when "Allow landlords to register tenants and manage
leases" is on in Sky Immo Settings, and only for a portal user of the property's owner (the rule of
maintenance decisions and "Mark as paid"). The caller has already checked that the property or lease
is in the user's scope (`access.get_scope`); every rule is checked again here before anything is written.

Landlords hold no DocPerm on Customer, Contact, User or Lease, and PropMS's schedule builder reads with
`frappe.get_list`. Once every check has passed, this module writes the records as Administrator, the
way "Mark as paid" does, and writes only the fields listed here. DocPerms for landlords would instead
open every field of every Lease through /api/resource.

This module calls PropMS's own schedule builder and lease-status rules; it does not modify PropMS.
"""

import frappe
from frappe import _
from frappe.utils import add_days, add_years, cint, flt, formatdate, getdate, today, validate_email_address
from propms.lease_status_utils import get_overlap_blocking_statuses
from propms.property_management_solution.doctype.lease.lease import (
	is_lease_period_overlapping,
	make_lease_invoice_schedule,
)

from skyeng_immo.access import (
	HIDDEN_LEASE_STATUSES,
	TENANT,
	get_customers,
	get_scope,
	is_manager,
	owner_side,
)
from skyeng_immo.invitation import (
	CUSTOMER_ROLE_FIELD,
	get_customer_email,
	get_or_create_user,
	link_portal_user,
	send_invitation,
	without_erpnext_portal_role,
)
from skyeng_immo.user_context import as_administrator

from . import data
from .maintenance import effective_owner, is_linked_to

# PropMS's Lease Item frequencies, as stored.
FREQUENCIES = tuple(data.FREQUENCIES)
# Leases that ran to their end, or were ended in the desk: kept as they are.
ENDED_STATUSES = ("Expired", "Closed", "Terminated")
# PropMS's own status for a lease that never ran (lease_status_master): not active, hidden in the app.
CANCELLED_STATUS = "Not Materialized"
NAME_MAX_LENGTH = 140
PHONE_MAX_LENGTH = 30
NOTICE_MAX_DAYS = 365
# Per landlord account. Each new lease may send an invitation email.
NEW_LEASES_PER_HOUR = 10
# Per landlord account, refused calls included: each answer reveals whether an email is known.
ATTEMPTS_PER_HOUR = 30
# PropMS inserts the whole schedule in the request, one row per period.
MAX_LEASE_YEARS = 10


def is_enabled() -> bool:
	return bool(frappe.get_cached_doc("Sky Immo Settings").allow_landlord_tenants)


def rent_item() -> str | None:
	return frappe.get_cached_doc("Sky Immo Settings").landlord_rent_item


def can_manage(property_name: str | None, user: str) -> bool:
	"""The setting is on and the user is a portal user of the property's owner."""
	return bool(property_name) and is_enabled() and is_linked_to(user, effective_owner(property_name))


def _check_enabled() -> None:
	if not is_enabled():
		frappe.throw(_("Landlords cannot register tenants on this site."), title=_("Not available"))


def _check_owner(property_name: str, user: str) -> str:
	"""Return the property's owner; refuse anyone who is not one of its portal users."""
	owner = effective_owner(property_name)
	if not is_linked_to(user, owner):
		frappe.throw(_("Only the owner of the property can do this."), frappe.PermissionError)
	return owner


# --------------------------------------------------------------------------- #
# Reads                                                                        #
# --------------------------------------------------------------------------- #


def own_tenants(owner: str) -> dict[str, str]:
	"""Customer -> name, for tenants on a lease (past or current) of a property of `owner`.

	Read from the signed-in user's scope, narrowed to the properties of that one owner.
	"""
	scope = owner_side(get_scope(frappe.session.user))
	owners: dict[str, str | None] = {}
	customers = set()
	for lease in data.get_leases(scope.owned_leases):
		if not lease.lease_customer or lease.lease_customer == owner:
			continue
		if lease.property not in owners:
			owners[lease.property] = effective_owner(lease.property)
		if owners[lease.property] == owner:
			customers.add(lease.lease_customer)
	return data.customer_names(customers)


def new_lease_form(property_name: str) -> dict:
	"""What the "Add a tenant" form starts from: the property's terms and the landlord's tenants."""
	_check_enabled()
	owner = _check_owner(property_name, frappe.session.user)
	prop = _unit(property_name)
	return {
		"property": data.property_ref(prop),
		"currency": _currency(prop.company),
		"rent": flt(prop.rent),
		"deposit": flt(prop.security_deposit),
		"frequency": "Monthly",
		"frequencies": list(FREQUENCIES),
		"startDate": today(),
		"tenants": [
			{"id": key, "name": name}
			for key, name in sorted(own_tenants(owner).items(), key=lambda row: row[1].lower())
		],
	}


def lease_actions(lease: frappe._dict, user: str) -> dict:
	"""What the user may do on `lease` from the app: edit it, cancel it."""
	if not lease.property or not can_manage(lease.property, user) or _is_closed(lease):
		return {"canEdit": False, "canCancel": False}
	return {"canEdit": True, "canCancel": not _is_invoiced(lease.name)}


def lease_terms(lease: frappe._dict) -> dict:
	"""The values the edit form starts from. Rent is monthly, as PropMS stores it on the line."""
	lines = frappe.get_all(
		"Lease Item",
		filters={"parenttype": "Lease", "parent": lease.name},
		fields=["lease_item", "amount", "frequency"],
		order_by="idx asc",
	)
	rent_lines = [line for line in lines if _is_rent_item(line.lease_item)]
	line = rent_lines[0] if len(rent_lines) == 1 else None
	return {
		"startDate": data.iso(lease.start_date),
		"endDate": data.iso(lease.end_date),
		"rent": flt(line.amount) if line else None,
		"frequency": (line.frequency if line else None) or lease.frequency or "Monthly",
		"frequencies": list(FREQUENCIES),
		"deposit": flt(lease.security_deposit),
		"noticePeriod": cint(lease.notice_period),
		"invoiced": _is_invoiced(lease.name),
		"today": today(),
	}


# --------------------------------------------------------------------------- #
# Register a tenant                                                            #
# --------------------------------------------------------------------------- #


def register_tenant(
	property_name: str,
	start_date: str,
	end_date: str,
	rent: float,
	notice_period: int,
	frequency: str = "Monthly",
	deposit: float = 0,
	customer: str | None = None,
	tenant_name: str | None = None,
	email: str | None = None,
	phone: str | None = None,
) -> dict:
	"""Create the tenant (or reuse them), the lease, its invoice schedule, and invite them.

	Everything happens in the request's transaction: any refusal or error writes nothing. Frappe
	sends the invitation after the commit, so a failed request sends no email.
	"""
	user = frappe.session.user
	_count_attempt(user)
	_check_enabled()
	_check_rate(user)
	item = rent_item()
	if not item:
		frappe.throw(
			_("No rent item is set for landlords. Ask your property manager."), title=_("Not configured")
		)

	# Locked until the commit: a second request for this unit waits here, then finds the new lease.
	frappe.db.get_value("Property", property_name, "name", for_update=True)
	owner = _check_owner(property_name, user)
	prop = _unit(property_name)
	if prop.status == "In Renovation":
		frappe.throw(_("This unit is in renovation."), title=_("Not available"))

	terms = _terms(start_date, end_date, rent, notice_period, frequency, deposit, new=True)
	_check_free(property_name, terms.start_date, terms.end_date)
	currency = _currency(prop.company)
	if not currency:
		frappe.throw(_("The company of this property has no currency. Ask your property manager."))

	tenant = _resolve_tenant(owner, customer, tenant_name, email, phone)

	with as_administrator():
		if not tenant.customer:
			tenant.customer = _create_customer(tenant.name, tenant.email, tenant.phone)
		lease = frappe.get_doc(
			{
				"doctype": "Lease",
				"property": property_name,
				"company": prop.company,
				"lease_date": today(),
				"lease_customer": tenant.customer,
				"customer": tenant.customer,
				"property_owner": owner,
				"start_date": terms.start_date,
				"end_date": terms.end_date,
				"frequency": terms.frequency,
				"notice_period": terms.notice_period,
				"security_deposit": terms.deposit,
				"security_deposit_currency": currency,
				"sky_immo_created_by": user,
				"lease_item": [
					{
						"lease_item": item,
						"frequency": terms.frequency,
						"amount": terms.rent,
						"currency_code": currency,
						"paid_by": tenant.customer,
						"document_type": "Sales Invoice",
					}
				],
			}
		)
		lease.insert()
		_build_schedule(lease.name)
		invited = _give_access(tenant)

	lease.add_comment("Info", _("Created in Sky Immo by {0}.").format(frappe.utils.get_fullname(user)))
	return {"lease": lease.name, "customer": tenant.customer, "reused": tenant.reused, "invited": invited}


def _attempts_key(user: str) -> str:
	return frappe.cache.make_key(f"sky_immo:register_tenant:{user}")


def _count_attempt(user: str) -> None:
	"""Count every call, refused or not, for an hour. Kept in the cache, so a rollback keeps it."""
	key = _attempts_key(user)
	attempts = frappe.cache.incrby(key, 1)
	if attempts == 1:
		frappe.cache.expire(key, 3600)
	if attempts > ATTEMPTS_PER_HOUR:
		frappe.throw(_("Too many attempts in one hour. Please try again later."))


def reset_attempts(user: str) -> None:
	frappe.cache.delete(_attempts_key(user))


def _check_rate(user: str) -> None:
	recent = frappe.db.count(
		"Lease",
		{"sky_immo_created_by": user, "creation": [">", frappe.utils.add_to_date(None, hours=-1)]},
	)
	if recent >= NEW_LEASES_PER_HOUR:
		frappe.throw(_("Too many new leases in one hour. Please try again later."))


def _unit(property_name: str) -> frappe._dict:
	prop = frappe.db.get_value(
		"Property",
		property_name,
		["name", "name1", "is_group", "parent_property", "company", "rent", "security_deposit", "status"],
		as_dict=True,
	)
	if not prop:
		frappe.throw(_("Not found"), frappe.DoesNotExistError)
	if prop.is_group:
		frappe.throw(_("A lease is made on a unit, not on a building."), title=_("Not a unit"))
	return prop


def _currency(company: str | None) -> str | None:
	return company and frappe.get_cached_value("Company", company, "default_currency")


def _terms(start_date, end_date, rent, notice_period, frequency, deposit, new: bool) -> frappe._dict:
	"""The lease terms a landlord may set, checked."""
	if frequency not in FREQUENCIES:
		frappe.throw(_("Invalid payment frequency."))
	try:
		start, end = getdate(start_date), getdate(end_date)
	except Exception:
		frappe.throw(_("Invalid date."))
	if not start or not end:
		frappe.throw(_("Enter the start and end dates."), title=_("Dates missing"))
	if new and start < getdate(today()):
		frappe.throw(_("The lease cannot start in the past."), title=_("Invalid date"))
	if end <= start:
		frappe.throw(_("The end date must be after the start date."), title=_("Invalid date"))
	if end > add_days(add_years(start, MAX_LEASE_YEARS), -1):
		frappe.throw(_("A lease lasts {0} years at most.").format(MAX_LEASE_YEARS), title=_("Invalid date"))
	# None only on an update of a lease whose rent staff keep (no single rent line).
	rent = None if rent is None else flt(rent)
	deposit = flt(deposit)
	if rent is not None and rent <= 0:
		frappe.throw(_("Enter the monthly rent."), title=_("Rent missing"))
	if deposit < 0:
		frappe.throw(_("The deposit cannot be negative."))
	try:
		notice = int(str(notice_period).strip())
	except ValueError:
		notice = -1  # missing, or not a whole number of days
	if notice < 0 or notice > NOTICE_MAX_DAYS:
		frappe.throw(
			_("Enter the notice period, in days (0 to {0}).").format(NOTICE_MAX_DAYS),
			title=_("Notice period missing"),
		)
	return frappe._dict(
		start_date=start, end_date=end, rent=rent, deposit=deposit, notice_period=notice, frequency=frequency
	)


def _blocking_leases(units: list[str]) -> list[frappe._dict]:
	"""Leases of `units` in a status that blocks overlaps, each with the unit it covers.

	A lease covers a unit as its property, or on a line (a lease made on a building). PropMS checks
	overlaps only for an active status: a lease that has not started yet is Upcoming, and the app
	shows its unit as available until then.
	"""
	if not units:
		return []
	statuses = get_overlap_blocking_statuses() or [""]
	fields = ["name", "property", "start_date", "end_date", "skip_end_date"]
	running = {"lease_status": ["in", statuses], "docstatus": ["<", 2]}
	rows = [
		frappe._dict(row, unit=row.property)
		for row in frappe.get_all("Lease", filters={**running, "property": ["in", units]}, fields=fields)
	]
	lines = frappe.get_all(
		"Lease Item",
		filters={"parenttype": "Lease", "property_unit": ["in", units]},
		fields=["parent", "property_unit"],
	)
	if lines:
		parents = frappe.get_all(
			"Lease", filters={**running, "name": ["in", list({line.parent for line in lines})]}, fields=fields
		)
		by_name = {row.name: row for row in parents}
		rows += [
			frappe._dict(by_name[line.parent], unit=line.property_unit)
			for line in lines
			if line.parent in by_name
		]
	return rows


def let_units(units, on) -> set[str]:
	"""Units with a lease on `on` or after it: no new tenant can start there from that day."""
	from_on = frappe._dict(start_date=on, end_date=None, skip_end_date=1)
	return {row.unit for row in _blocking_leases(list(units)) if is_lease_period_overlapping(from_on, row)}


def _check_free(property_name: str, start, end, exclude: str | None = None) -> None:
	"""No other lease of the unit, in a status that blocks overlaps, covers any day of [start, end]."""
	period = frappe._dict(start_date=start, end_date=end, skip_end_date=0)
	for other in _blocking_leases([property_name]):
		if other.name != exclude and is_lease_period_overlapping(period, other):
			frappe.throw(
				_("The unit is already let from {0} to {1}.").format(
					formatdate(other.start_date),
					formatdate(other.end_date) if other.end_date else "…",
				),
				title=_("Not available"),
			)


def _resolve_tenant(owner, customer, tenant_name, email, phone) -> frappe._dict:
	"""The Customer to put on the lease (None: a new one is made), and the person's details.

	An existing tenant is one of the landlord's own. A new person given by email is reused when the
	email already belongs to an app account or a Customer, and is never changed. Anything that could
	put a desk account, an internal Customer or the owner itself on the lease is refused, with one
	message that does not say which rule applied.
	"""
	if customer:
		if customer not in own_tenants(owner):
			frappe.throw(_("Not found"), frappe.DoesNotExistError)
		_check_reusable_customer(customer)
		return frappe._dict(
			customer=customer,
			name=frappe.db.get_value("Customer", customer, "customer_name"),
			email=get_customer_email(customer) or None,
			phone=None,
			reused=True,
		)

	name = (tenant_name or "").strip()
	if not name:
		frappe.throw(_("Enter the tenant's name."), title=_("Name missing"))
	if len(name) > NAME_MAX_LENGTH or "<" in name or ">" in name:
		frappe.throw(_("Invalid name: {0} characters at most, without < or >.").format(NAME_MAX_LENGTH))
	email = (email or "").strip().lower()
	if not email or not validate_email_address(email):
		frappe.throw(
			_("Enter a valid email address: the invitation is sent there."), title=_("Email missing")
		)
	phone = (phone or "").strip() or None
	if phone and (len(phone) > PHONE_MAX_LENGTH or not frappe.utils.validate_phone_number(phone)):
		frappe.throw(_("Invalid phone number."))

	found = None
	user = frappe.db.get_value("User", email, ["name", "enabled", "user_type"], as_dict=True)
	if user:
		_check_app_user(user)
		customers = get_customers(user.name)
		if len(customers) > 1 or _has_other_customer_links(user.name, customers):
			_refuse()
		found = next(iter(customers), None)
	if not found:
		matches = frappe.get_all("Customer", filters={"email_id": email}, pluck="name")
		if len(matches) > 1:
			_refuse()
		found = matches[0] if matches else None
	if found:
		if found == owner:
			_refuse()
		_check_reusable_customer(found)
		return frappe._dict(
			customer=found,
			name=frappe.db.get_value("Customer", found, "customer_name"),
			email=email,
			phone=None,
			reused=True,
		)
	return frappe._dict(customer=None, name=name, email=email, phone=phone, reused=False)


def _refuse():
	frappe.throw(
		_("This email address cannot be used here. Ask your property manager."), title=_("Not available")
	)


def _check_app_user(user: frappe._dict) -> None:
	"""An enabled account of the app only: no desk access, no staff role."""
	if not user.enabled or user.user_type != "Website User" or is_manager(user.name):
		_refuse()


def _has_other_customer_links(user: str, enabled: frozenset[str]) -> bool:
	"""The user is also a portal user of a disabled Customer: ambiguous, left to staff."""
	rows = frappe.get_all(
		"Portal User",
		filters={"parenttype": "Customer", "parentfield": "portal_users", "user": user},
		pluck="parent",
	)
	return bool(set(rows) - set(enabled))


def _check_reusable_customer(customer: str) -> None:
	"""An enabled, external Customer whose accounts are all app-only accounts."""
	row = frappe.db.get_value("Customer", customer, ["disabled", "is_internal_customer"], as_dict=True)
	if not row or row.disabled or row.is_internal_customer:
		_refuse()
	for user in _portal_users(customer):
		_check_app_user(frappe.db.get_value("User", user, ["name", "enabled", "user_type"], as_dict=True))


def _portal_users(customer: str) -> list[str]:
	return frappe.get_all(
		"Portal User",
		filters={"parenttype": "Customer", "parentfield": "portal_users", "parent": customer},
		pluck="user",
	)


def _create_customer(name: str, email: str, phone: str | None) -> str:
	"""A new Customer for the tenant. ERPNext makes its primary Contact from the email and phone."""
	selling = frappe.get_cached_doc("Selling Settings")
	doc = frappe.get_doc(
		{
			"doctype": "Customer",
			"customer_name": name,
			"customer_type": "Individual",
			"customer_group": selling.customer_group,
			"territory": selling.territory,
			"email_id": email,
			"mobile_no": phone,
			CUSTOMER_ROLE_FIELD: TENANT,
		}
	)
	doc.insert()
	return doc.name


def _give_access(tenant: frappe._dict) -> bool:
	"""The Tenant role for the tenant's app accounts; a new account and its invitation if they have none.

	Return whether an invitation was sent. An existing account already signs in: the lease appears in
	their app. Only the Tenant role is ever given here.
	"""
	accounts = _portal_users(tenant.customer)
	if not accounts and tenant.email:
		user, created = get_or_create_user(tenant.email, tenant.name or tenant.email, [TENANT])
		_check_app_user(frappe._dict(name=user.name, enabled=user.enabled, user_type=user.user_type))
		link_portal_user(tenant.customer, user.name)
		if created:
			try:
				send_invitation(user)
			except frappe.OutgoingEmailError:
				frappe.throw(
					_(
						"No outgoing email is set up, so the invitation cannot be sent. Ask your property manager."
					)
				)
			return True
		accounts = [user.name]
	for account in accounts:
		if TENANT not in frappe.get_roles(account):
			user = frappe.get_doc("User", account)
			user.append_roles(TENANT)
			with without_erpnext_portal_role():
				user.save()
	return False


def _build_schedule(lease: str) -> None:
	"""PropMS's own schedule builder. Its errors raise (`app_error_log` throws); it can also make no
	row at all, for instance when the lease ends before the Invoice Start Date: that is refused too."""
	messages = len(frappe.local.message_log)
	make_lease_invoice_schedule(lease)
	# Its "Check app error log" pop-up means nothing to a landlord.
	del frappe.local.message_log[messages:]
	if not frappe.db.exists(
		"Lease Invoice Schedule",
		{"parenttype": "Lease", "parent": lease, "invoice_number": ["is", "not set"]},
	) and not _is_invoiced(lease):
		frappe.throw(
			_("The rent schedule of this lease could not be made. Ask your property manager."),
			title=_("Not saved"),
		)


# --------------------------------------------------------------------------- #
# Edit, end, cancel                                                            #
# --------------------------------------------------------------------------- #


def _lease_for_change(lease_name: str) -> frappe._dict:
	"""The lease, locked, once the user may change it."""
	_check_enabled()
	row = frappe.db.get_value(
		"Lease",
		lease_name,
		["name", "property", "lease_status", "start_date", "end_date", "docstatus"],
		as_dict=True,
		for_update=True,
	)
	if not row:
		frappe.throw(_("Not found"), frappe.DoesNotExistError)
	_check_owner(row.property, frappe.session.user)
	if _is_closed(row):
		frappe.throw(_("This lease has ended: it can no longer be changed here."), title=_("Lease ended"))
	return row


def _is_closed(lease: frappe._dict) -> bool:
	return (
		lease.docstatus == 2
		or lease.lease_status in ENDED_STATUSES
		or lease.lease_status in HIDDEN_LEASE_STATUSES
	)


def _is_invoiced(lease: str) -> bool:
	"""A schedule row was billed, or an invoice or order names the lease."""
	if frappe.db.exists(
		"Lease Invoice Schedule",
		{"parenttype": "Lease", "parent": lease, "invoice_number": ["is", "set"]},
	) or frappe.db.exists(
		"Lease Invoice Schedule",
		{"parenttype": "Lease", "parent": lease, "sales_order_number": ["is", "set"]},
	):
		return True
	return bool(
		frappe.db.exists("Sales Invoice", {"lease": lease, "docstatus": ["<", 2]})
		or frappe.db.exists("Sales Order", {"lease": lease, "docstatus": ["<", 2]})
	)


def _last_invoiced_start(lease: str):
	"""Start of the last period billed, by an invoice or by a sales order."""
	rows = frappe.get_all(
		"Lease Invoice Schedule",
		filters={"parenttype": "Lease", "parent": lease},
		or_filters={"invoice_number": ["is", "set"], "sales_order_number": ["is", "set"]},
		pluck="schedule_start_date",
		order_by="schedule_start_date desc",
		limit=1,
	)
	return getdate(rows[0]) if rows and rows[0] else None


def update_lease(
	lease_name: str,
	start_date: str,
	end_date: str,
	rent: float,
	notice_period: int,
	frequency: str,
	deposit: float = 0,
) -> str:
	"""Change the terms a landlord may change, then rebuild the uninvoiced part of the schedule."""
	row = _lease_for_change(lease_name)
	doc = frappe.get_doc("Lease", lease_name)
	invoiced = _is_invoiced(lease_name)
	terms = _terms(start_date, end_date, rent, notice_period, frequency, deposit, new=False)

	if terms.start_date != getdate(doc.start_date):
		if invoiced:
			frappe.throw(
				_("The start date cannot change once the lease has been invoiced."), title=_("Invalid date")
			)
		if terms.start_date < getdate(today()):
			frappe.throw(_("The lease cannot start in the past."), title=_("Invalid date"))
	if terms.end_date != getdate(doc.end_date):
		candidates = [getdate(today()), terms.start_date, _last_invoiced_start(lease_name)]
		floor = max(d for d in candidates if d)
		if terms.end_date < floor:
			frappe.throw(
				_("The end date cannot be before {0}.").format(formatdate(floor)),
				title=_("Invalid date"),
			)
	_check_free(row.property, terms.start_date, terms.end_date, exclude=lease_name)

	rent_lines = [line for line in doc.lease_item if _is_rent_item(line.lease_item)]
	line = rent_lines[0] if len(rent_lines) == 1 else None
	if line:
		if invoiced and terms.frequency != line.frequency:
			frappe.throw(
				_("The payment frequency cannot change once the lease has been invoiced."),
				title=_("Not available"),
			)
		if terms.rent is None:
			frappe.throw(_("Enter the monthly rent."), title=_("Rent missing"))
		line.frequency = terms.frequency
		line.amount = terms.rent
		doc.frequency = terms.frequency
	elif terms.rent is not None or terms.frequency != (doc.frequency or "Monthly"):
		# Lines staff set up in the desk (several rent lines, or none): only they change them.
		frappe.throw(
			_("This lease has no single rent line: ask your property manager to change its rent."),
			title=_("Not available"),
		)

	doc.start_date = terms.start_date
	doc.end_date = terms.end_date
	doc.notice_period = terms.notice_period
	doc.security_deposit = terms.deposit
	with as_administrator():
		doc.save()
		_build_schedule(lease_name)
	doc.add_comment(
		"Info", _("Changed in Sky Immo by {0}.").format(frappe.utils.get_fullname(frappe.session.user))
	)
	return lease_name


def _is_rent_item(item: str | None) -> bool:
	return bool(item) and bool(frappe.get_cached_value("Item", item, "sky_immo_is_rent"))


def cancel_lease(lease_name: str) -> str:
	"""A lease that never got invoiced is set to PropMS's "Not Materialized"; its schedule is removed."""
	_lease_for_change(lease_name)
	if _is_invoiced(lease_name):
		frappe.throw(
			_("This lease has invoices: ask your property manager to cancel it, or change its end date."),
			title=_("Not available"),
		)
	doc = frappe.get_doc("Lease", lease_name)
	doc.lease_status = CANCELLED_STATUS
	doc.set("lease_invoice_schedule", [])
	with as_administrator():
		doc.save()
	doc.add_comment(
		"Info", _("Cancelled in Sky Immo by {0}.").format(frappe.utils.get_fullname(frappe.session.user))
	)
	return lease_name
