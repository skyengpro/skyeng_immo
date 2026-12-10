"""Read models for the app screens, built from PropMS and ERPNext records.

Nothing here checks permissions: callers pass names that already went
through :func:`skyeng_immo.access.get_scope`. Reads use ``ignore_permissions``
because landlords and tenants have no doctype permission at all.
"""

import math
from collections import defaultdict
from datetime import date

import frappe
from frappe.query_builder import DocType
from frappe.utils import add_days, add_months, date_diff, flt, get_first_day, getdate, today

# PropMS frequency → app key, and its length in months.
FREQUENCIES = {
	"Monthly": ("monthly", 1),
	"Bi-Monthly": ("bimonthly", 2),
	"Quarterly": ("quarterly", 3),
	"6 months": ("semiannual", 6),
	"Annually": ("annual", 12),
}

ENDING_SOON_DAYS = 90

LEASE_STATUS = {
	"Active": "active",
	"Renewal to Previous Lease": "active",
	"Adendum to Previous Lease": "active",
	"Vacating": "notice_given",
	"Upcoming": "upcoming",
	"Expired": "expired",
	"Closed": "expired",
	"Terminated": "expired",
}

DEPOSIT_STATUS = {
	"Received": "received",
	"Received in part": "partly_received",
	"Return in part": "returned",
	"Returned": "returned",
	"Recovered for rent": "returned",
	"Recovered for repairs": "returned",
	"Proforma Invoice raised": "requested",
}

# ERPNext's Issue statuses, and the ones PropMS replaces them with (property setter).
ISSUE_STATUS = {
	"Open": "open",
	"Replied": "in_progress",
	"In Progress": "in_progress",
	"In Discussion": "in_progress",
	"Under Observation": "in_progress",
	"Appointment": "in_progress",
	"On Hold": "on_hold",
	"Hold": "on_hold",
	"Awaiting Parts": "on_hold",
	"Resolved": "resolved",
	"Closed": "closed",
}

# App category → Issue Type created by install.py. Staff see the French name in the desk.
ISSUE_CATEGORIES = {
	"plumbing": "Plomberie",
	"electricity": "Électricité",
	"locksmith": "Serrurerie",
	"painting": "Peinture",
	"air_conditioning": "Climatisation",
	"other": "Autre",
}
APPROVAL_STATUS = {
	"Awaiting approval": "awaiting_approval",
	"In progress": "in_progress",
	"Rejected": "rejected",
	"Completed": "completed",
}
ISSUE_TYPE_TO_CATEGORY = {value: key for key, value in ISSUE_CATEGORIES.items()}


def iso(value) -> str | None:
	return str(getdate(value)) if value else None


def frequency_of(code: str | None) -> tuple[str, int]:
	return FREQUENCIES.get(code or "", ("monthly", 1))


# --------------------------------------------------------------------------- #
# Properties                                                                   #
# --------------------------------------------------------------------------- #

PROPERTY_FIELDS = [
	"name",
	"parent_property",
	"is_group",
	"unit_owner",
	"status",
	"type",
	"bedroom",
	"master_bedroom",
	"common_bathroom",
	"builtup_area",
	"no_of_parking",
	"smoking",
	"furnished",
	"description",
	"rent",
	"lft",
	"rgt",
]


def amenities(property_name: str) -> list[str]:
	"""Amenities listed on a unit in the desk (Property Amenity rows), in their desk order."""
	return [
		row.amenity_name
		for row in frappe.get_all(
			"Property Amenity",
			filters={"parent": property_name, "parenttype": "Property"},
			fields=["amenity_name"],
			order_by="idx asc",
			ignore_permissions=True,
		)
		if row.amenity_name
	]


def get_properties(names) -> dict[str, frappe._dict]:
	if not names:
		return {}
	rows = frappe.get_all(
		"Property",
		filters={"name": ["in", list(names)]},
		fields=PROPERTY_FIELDS,
		order_by="lft asc",
		ignore_permissions=True,
	)
	return {row.name: row for row in rows}


def property_ref(prop: frappe._dict) -> dict:
	parent = prop.parent_property
	return {
		"id": prop.name,
		"name": prop.name,
		"displayName": f"{parent} · {prop.name}" if parent else prop.name,
	}


def ref_for(name: str, cache: dict) -> dict:
	"""Reference for a property name, loading it once when the caller has not."""
	if name not in cache:
		cache.update(get_properties([name]))
	prop = cache.get(name)
	return property_ref(prop) if prop else {"id": name, "name": name, "displayName": name}


def customer_names(names) -> dict[str, str]:
	names = [name for name in set(names) if name]
	if not names:
		return {}
	return {
		row.name: row.customer_name or row.name
		for row in frappe.get_all(
			"Customer",
			filters={"name": ["in", names]},
			fields=["name", "customer_name"],
			ignore_permissions=True,
		)
	}


# --------------------------------------------------------------------------- #
# Leases                                                                       #
# --------------------------------------------------------------------------- #

LEASE_FIELDS = [
	"name",
	"property",
	"customer",
	"lease_customer",
	"start_date",
	"end_date",
	"frequency",
	"lease_status",
	"security_deposit",
	"security_status",
	"notice_period",
	"company",
]


def get_leases(names=None, filters=None) -> list[frappe._dict]:
	if names is not None and not names:
		return []
	query_filters = dict(filters or {})
	if names is not None:
		query_filters["name"] = ["in", list(names)]
	return frappe.get_all(
		"Lease",
		filters=query_filters,
		fields=LEASE_FIELDS,
		order_by="start_date desc",
		ignore_permissions=True,
	)


def lease_status(lease: frappe._dict, on: date) -> str:
	status = LEASE_STATUS.get(lease.lease_status or "")
	if status:
		return status
	start, end = getdate(lease.start_date), getdate(lease.end_date) if lease.end_date else None
	if start and start > on:
		return "upcoming"
	if end and end < on:
		return "expired"
	return "active"


def is_current(lease: frappe._dict, on: date) -> bool:
	"""Running today: not ended, not cancelled, already started."""
	if lease_status(lease, on) not in ("active", "notice_given"):
		return False
	start = getdate(lease.start_date) if lease.start_date else None
	end = getdate(lease.end_date) if lease.end_date else None
	return (not start or start <= on) and (not end or end >= on)


def current_lease_by_property(leases: list[frappe._dict], on: date) -> dict[str, frappe._dict]:
	current: dict[str, frappe._dict] = {}
	for lease in leases:  # newest first
		if lease.property and lease.property not in current and is_current(lease, on):
			current[lease.property] = lease
	return current


def lease_items(lease_names) -> dict[str, list[frappe._dict]]:
	"""Billing lines in force today, per lease: one per item, the latest valid_from wins."""
	if not lease_names:
		return {}
	rows = frappe.get_all(
		"Lease Item",
		filters={"parent": ["in", list(lease_names)], "parenttype": "Lease"},
		fields=["parent", "lease_item", "amount", "frequency", "valid_from", "is_active", "idx"],
		order_by="idx asc",
		ignore_permissions=True,
	)
	on = getdate(today())
	chosen: dict[tuple[str, str], frappe._dict] = {}
	for row in rows:
		if row.valid_from and getdate(row.valid_from) > on:
			continue
		key = (row.parent, row.lease_item)
		best = chosen.get(key)
		if best is None or getdate(row.valid_from or "1900-01-01") >= getdate(
			best.valid_from or "1900-01-01"
		):
			chosen[key] = row
	per_lease: dict[str, list[frappe._dict]] = defaultdict(list)
	for (parent, _item), row in chosen.items():
		per_lease[parent].append(row)
	return per_lease


def item_names(codes) -> dict[str, str]:
	codes = [code for code in set(codes) if code]
	if not codes:
		return {}
	return {
		row.name: row.item_name or row.name
		for row in frappe.get_all(
			"Item", filters={"name": ["in", codes]}, fields=["name", "item_name"], ignore_permissions=True
		)
	}


def lease_frequency(lease: frappe._dict, items: list[frappe._dict]) -> tuple[str, int]:
	"""How often the lease is paid: the frequency set on its Lease Items, as PropMS bills them.

	The Lease's own frequency field is not what PropMS schedules from, so it is only the fallback
	for a lease with no item. With items on different frequencies, the first one (the rent) speaks."""
	for item in sorted(items, key=lambda item: item.idx or 0):
		if item.frequency:
			return frequency_of(item.frequency)
	return frequency_of(lease.frequency)


def amount_per_period(lease: frappe._dict, items: list[frappe._dict]) -> float:
	"""Lease Item amounts are monthly in PropMS; one period covers ``months`` of them."""
	_key, months = lease_frequency(lease, items)
	return sum(flt(item.amount) for item in items) * months


def lease_summary(
	lease: frappe._dict, items: list[frappe._dict], tenants: dict, props: dict, on: date
) -> dict:
	key, _months = lease_frequency(lease, items)
	return {
		"id": lease.name,
		"status": lease_status(lease, on),
		"tenant": {"id": lease.customer, "name": tenants.get(lease.customer, lease.customer)},
		"property": ref_for(lease.property, props),
		"startDate": iso(lease.start_date),
		"endDate": iso(lease.end_date),
		"frequency": key,
		"amountPerPeriod": amount_per_period(lease, items),
	}


def lease_summaries(leases: list[frappe._dict], props: dict, on: date) -> list[dict]:
	items = lease_items([lease.name for lease in leases])
	tenants = customer_names([lease.customer for lease in leases])
	return [lease_summary(lease, items.get(lease.name, []), tenants, props, on) for lease in leases]


def deposit(lease: frappe._dict) -> dict | None:
	if not flt(lease.security_deposit):
		return None
	return {
		"amount": flt(lease.security_deposit),
		"status": DEPOSIT_STATUS.get(lease.security_status or "", "unknown"),
	}


def period_end_of(start: date, months: int, lease_end: date | None) -> date:
	"""The day before the next period starts, as PropMS counts it, cut at the (inclusive) lease end."""
	period_end = getdate(add_days(add_months(start, months), -1))
	return min(period_end, lease_end) if lease_end else period_end


def billed_qty(start: date, months: int, lease_end: date | None) -> float:
	"""Months billed for a period: ``months``, or fewer for a last period cut short by the lease end.

	Uses PropMS's own proration so a projected period matches the row PropMS will write."""
	if not lease_end or getdate(add_days(add_months(start, months), -1)) <= lease_end:
		return float(months)
	from propms.auto_custom import getDateMonthDiff

	return flt(getDateMonthDiff(start, lease_end, 1))


def schedule_lines(
	lease: frappe._dict, items: list[frappe._dict], invoices: dict[str, dict], on: date
) -> list[dict]:
	"""Rent schedule: PropMS schedule rows, then the periods still to come until the lease ends.

	PropMS may write schedule rows only part of the way. The tenant wants to see the whole lease,
	so later periods are projected from the lease items and shown as "upcoming"; they have no
	invoice yet. Each item keeps its own frequency (monthly, every 6 months...), as in PropMS.
	"""
	end = getdate(lease.end_date) if lease.end_date else None

	rows = frappe.get_all(
		"Lease Invoice Schedule",
		filters={"parent": lease.name, "parenttype": "Lease"},
		fields=[
			"name",
			"lease_item",
			"schedule_start_date",
			"date_to_invoice",
			"qty",
			"rate",
			"invoice_number",
		],
		order_by="schedule_start_date asc, idx asc",
		ignore_permissions=True,
	)
	periods: dict[date, dict] = {}

	def add(start: date, period_end: date, amount: float, line_id: str, invoice: str | None = None):
		line = periods.setdefault(
			start, {"start": start, "end": period_end, "amount": 0.0, "invoices": [], "id": line_id}
		)
		line["end"] = max(line["end"], period_end)
		line["amount"] += amount
		if invoice and invoice not in line["invoices"]:
			line["invoices"].append(invoice)

	# Where each item's PropMS rows stop: its projections carry on from the day after.
	next_start: dict[str, date] = {}
	for row in rows:
		start = getdate(row.schedule_start_date or row.date_to_invoice)
		if not start:
			continue
		# qty is the number of months the row bills (6 for "6 months", a fraction for a short last one)
		period_end = period_end_of(start, max(1, math.ceil(flt(row.qty))), end)
		add(start, period_end, flt(row.qty) * flt(row.rate), row.name, row.invoice_number)
		following = getdate(add_days(period_end, 1))
		next_start[row.lease_item] = max(next_start.get(row.lease_item, following), following)

	if lease.start_date:
		this_month = get_first_day(on)
		for item in items:
			if not flt(item.amount):
				continue
			_key, months = frequency_of(item.frequency or lease.frequency)
			anchor = next_start.get(item.lease_item, getdate(lease.start_date))
			for n in range(240):
				# from the anchor each time: stepping from the previous date drifts after a 29th-31st
				cursor = getdate(add_months(anchor, n * months))
				if end and cursor > end:
					break
				period_end = period_end_of(cursor, months, end)
				if period_end >= this_month:
					qty = billed_qty(cursor, months, end)
					add(cursor, period_end, flt(item.amount) * qty, f"{lease.name}:{cursor}")
				if end is None and cursor > add_months(on, 12):
					break

	lines = []
	for start in sorted(periods):
		line = periods[start]
		period_end = line["end"]
		linked = [invoices[name] for name in line["invoices"] if name in invoices]
		if line["invoices"] and not linked:
			# Invoiced, but not to this user (another payer): neither theirs nor "upcoming".
			continue
		if linked:
			outstanding = sum(invoice["outstanding"] for invoice in linked)
			amount = sum(invoice["total"] for invoice in linked)
			due = min(invoice["dueDate"] for invoice in linked)
			statuses = {invoice["status"] for invoice in linked}
			status = (
				"paid"
				if outstanding <= 0
				else "overdue"
				if "overdue" in statuses
				else "partly_paid"
				if "partly_paid" in statuses
				else "due"
			)
		else:
			amount = flt(line["amount"], 2)  # qty is a fraction for a short last period
			outstanding, due = amount, iso(start)
			status = "upcoming"
		lines.append(
			{
				"id": line["id"],
				"periodStart": iso(start),
				"periodEnd": iso(period_end),
				"dueDate": due,
				"amount": amount,
				"outstanding": outstanding,
				"status": status,
				"invoiceId": linked[0]["id"] if linked else None,
			}
		)
	return lines


# --------------------------------------------------------------------------- #
# Invoices and payments                                                        #
# --------------------------------------------------------------------------- #

INVOICE_FIELDS = [
	"name",
	"customer",
	"customer_name",
	"lease",
	"posting_date",
	"due_date",
	"from_date",
	"to_date",
	"grand_total",
	"outstanding_amount",
	"currency",
]


def invoice_status(total: float, outstanding: float, due: date | None, on: date) -> str:
	if outstanding <= 0:
		return "paid"
	if due and due < on:
		return "overdue"
	if outstanding < total:
		return "partly_paid"
	return "due"


def invoice_summaries(filters: dict, lease_property: dict[str, str], props: dict, on: date) -> list[dict]:
	rows = frappe.get_all(
		"Sales Invoice",
		filters=filters,
		fields=INVOICE_FIELDS,
		order_by="due_date desc, name desc",
		ignore_permissions=True,
	)
	missing = {lease_property.get(row.lease) for row in rows} - set(props) - {None}
	if missing:
		props.update(get_properties(missing))
	result = []
	for row in rows:
		total, outstanding = flt(row.grand_total), flt(row.outstanding_amount)
		due = getdate(row.due_date) if row.due_date else None
		status = invoice_status(total, outstanding, due, on)
		prop = lease_property.get(row.lease)
		result.append(
			{
				"id": row.name,
				"status": status,
				"tenant": {"id": row.customer, "name": row.customer_name or row.customer},
				"property": ref_for(prop, props) if prop else None,
				"leaseId": row.lease,
				"postingDate": iso(row.posting_date),
				"dueDate": iso(row.due_date or row.posting_date),
				"periodStart": iso(row.from_date or row.posting_date),
				"periodEnd": iso(row.to_date or row.from_date or row.posting_date),
				"total": total,
				"outstanding": outstanding,
				"daysLate": date_diff(on, due) if status == "overdue" else 0,
			}
		)
	return result


def payment_kinds() -> dict[str, str]:
	"""Mode of payment -> how the app labels it: paid to the landlord, or online."""
	settings = frappe.get_cached_doc("Sky Immo Settings")
	kinds = {settings.landlord_paid_mode: "landlord", settings.online_payment_mode: "online"}
	return {mode: kind for mode, kind in kinds.items() if mode}


def payments_for(invoice_names, since=None, until=None) -> list[dict]:
	"""Submitted Payment Entries allocated to these invoices, newest first; dated ``since``..``until``.

	``paidBy`` is "landlord" or "online" for the two rent modes of Sky Immo Settings, else None.
	"""
	if not invoice_names:
		return []
	kinds = payment_kinds()
	pe = DocType("Payment Entry")
	ref = DocType("Payment Entry Reference")
	rows = (
		frappe.qb.from_(ref)
		.join(pe)
		.on(ref.parent == pe.name)
		.select(
			pe.name,
			pe.posting_date,
			pe.mode_of_payment,
			pe.reference_no,
			pe.party_name,
			ref.reference_name,
			ref.allocated_amount,
		)
		.where(pe.docstatus == 1)
		.where(ref.parenttype == "Payment Entry")
		.where(ref.reference_doctype == "Sales Invoice")
		.where(ref.reference_name.isin(list(invoice_names)))
		.where(pe.posting_date >= since if since else pe.docstatus == 1)
		.where(pe.posting_date <= until if until else pe.docstatus == 1)
		.orderby(pe.posting_date, order=frappe.qb.desc)
		.orderby(pe.name, order=frappe.qb.desc)
	).run(as_dict=True)
	return [
		{
			"id": row.name,
			"invoiceId": row.reference_name,
			"date": iso(row.posting_date),
			"amount": flt(row.allocated_amount),
			"mode": row.mode_of_payment,
			"paidBy": kinds.get(row.mode_of_payment),
			"reference": row.reference_no,
			"payerName": row.party_name,
		}
		for row in rows
	]


def invoice_items(invoice_name: str) -> list[dict]:
	rows = frappe.get_all(
		"Sales Invoice Item",
		filters={"parent": invoice_name, "parenttype": "Sales Invoice"},
		fields=["item_name", "item_code", "amount", "idx"],
		order_by="idx asc",
		ignore_permissions=True,
	)
	return [{"label": row.item_name or row.item_code, "amount": flt(row.amount)} for row in rows]


# --------------------------------------------------------------------------- #
# Maintenance                                                                  #
# --------------------------------------------------------------------------- #

ISSUE_FIELDS = [
	"name",
	"subject",
	"status",
	"issue_type",
	"priority",
	"opening_date",
	"opening_time",
	"creation",
	"property_name",
	"customer",
	"customer_name",
	"sky_immo_status",
]


def issue_summary(row: frappe._dict, props: dict) -> dict:
	created = (
		f"{row.opening_date}T{str(row.opening_time or '00:00:00')[:8]}"
		if row.opening_date
		else str(row.creation)
	)
	return {
		"id": row.name,
		"title": row.subject,
		"category": ISSUE_TYPE_TO_CATEGORY.get(row.issue_type or "", "other"),
		"urgent": (row.priority or "") in ("High", "Urgent"),
		"status": ISSUE_STATUS.get(row.status or "", "open"),
		# Owner decision: awaiting_approval, in_progress, rejected or completed.
		"approval": APPROVAL_STATUS.get(row.get("sky_immo_status") or "", "awaiting_approval"),
		"createdAt": created.replace(" ", "T"),
		"property": ref_for(row.property_name, props) if row.property_name else None,
		"tenantName": row.customer_name or row.customer,
	}
