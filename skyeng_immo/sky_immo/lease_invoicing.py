"""Generate the due invoices of one lease, from its Lease form.

PropMS's "Generate Pending Invoice" bills the due schedule rows of every lease on the site
(`propms.lease_invoice.leaseInvoiceAutoCreate` takes no lease). This runs the same billing over
one lease: the same due rows, the same grouping, and PropMS's own `_create_schedule_group` to
build each invoice, so no billing rule is copied here. Drop it once PropMS takes a lease filter.
"""

import frappe
from frappe import _
from frappe.utils import today
from propms.lease_invoice import _create_schedule_group

SAVEPOINT = "sky_immo_lease_invoice"


@frappe.whitelist(methods=["POST"])
def generate_pending_invoices(lease: str) -> dict:
	"""Bill the due schedule rows of `lease`; a failed group never stops the others.

	Returns the invoices (or sales orders) made and, per failed group, its billing date and the reason.
	"""
	frappe.has_permission("Lease", "write", lease, throw=True)
	start = frappe.db.get_single_value("Property Management Settings", "invoice_start_date")
	if not start:
		frappe.throw(_("Please set Invoice Start Date in Property Management Settings"))

	groups = due_groups(lease, start)
	for doctype in {key[-1] for key in groups}:
		frappe.has_permission(doctype, "create", throw=True)

	result = {"generated": [], "failed": []}
	for key, names in groups.items():
		messages = len(frappe.local.message_log)
		frappe.db.savepoint(SAVEPOINT)
		try:
			invoice = _create_schedule_group(lease, names)
		except frappe.ValidationError as e:
			frappe.db.rollback(save_point=SAVEPOINT)
			# The reason goes back in the result; drop its pop-up, shown once by the form.
			del frappe.local.message_log[messages:]
			result["failed"].append({"date": key[0], "error": str(e)})
		except Exception:
			frappe.db.rollback(save_point=SAVEPOINT)
			del frappe.local.message_log[messages:]
			frappe.log_error(
				title="Lease pending invoices failed", reference_doctype="Lease", reference_name=lease
			)
			result["failed"].append({"date": key[0], "error": _("Unexpected error, see the Error Log.")})
		else:
			if invoice:
				result["generated"].append({"doctype": invoice.doctype, "name": invoice.name})
	return result


def due_groups(lease: str, start) -> dict[tuple, list[str]]:
	"""Due rows of `lease`, grouped one invoice per group, as `leaseInvoiceAutoCreate` does."""
	rows = frappe.get_all(
		"Lease Invoice Schedule",
		filters={
			"parenttype": "Lease",
			"parent": lease,
			"date_to_invoice": ["between", (start, today())],
			"invoice_number": ["is", "not set"],
			"sales_order_number": ["is", "not set"],
			"rate": ["!=", 0],
		},
		fields=["name", "paid_by", "invoice_item_group", "date_to_invoice", "currency", "document_type"],
		order_by="paid_by, invoice_item_group, date_to_invoice, currency, name",
	)
	groups = {}
	for row in rows:
		key = (
			str(row.date_to_invoice),
			row.paid_by,
			row.invoice_item_group,
			row.currency,
			row.document_type or "Sales Invoice",
		)
		groups.setdefault(key, []).append(row.name)
	return groups
