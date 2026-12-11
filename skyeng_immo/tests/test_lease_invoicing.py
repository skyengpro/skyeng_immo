"""The Lease form's "Generate this lease's pending invoices" bills one lease only."""

from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, add_months, today
from propms.lease_invoice import _create_schedule_group
from propms.property_management_solution.doctype.lease.lease import make_lease_invoice_schedule
from propms.tests.utils import create_customer, set_settings

from skyeng_immo.immobilier.doctype.sky_immo_settings.test_sky_immo_settings import make_user
from skyeng_immo.sky_immo.lease_invoicing import generate_pending_invoices
from skyeng_immo.tests.utils import make_lease, make_property

CREATE_GROUP = "skyeng_immo.sky_immo.lease_invoicing._create_schedule_group"


def schedule_rows(lease: str) -> list[frappe._dict]:
	return frappe.get_all(
		"Lease Invoice Schedule",
		filters={"parent": lease},
		fields=["name", "invoice_number"],
		order_by="date_to_invoice, name",
	)


def make_due(lease: str, days_ago: list[int]) -> None:
	"""Leave only the first rows due, `days_ago` days ago; the others fall due next year."""
	rows = schedule_rows(lease)
	for i, row in enumerate(rows):
		when = add_days(today(), -days_ago[i]) if i < len(days_ago) else add_months(today(), 13)
		frappe.db.set_value(
			"Lease Invoice Schedule", row.name, "date_to_invoice", when, update_modified=False
		)


def invoiced(lease: str) -> list[str]:
	return [row.invoice_number for row in schedule_rows(lease) if row.invoice_number]


class TestLeasePendingInvoices(IntegrationTestCase):
	def setUp(self):
		set_settings(
			invoice_start_date=add_months(today(), -1),
			auto_submit_sales_invoice=0,
			auto_submit_sales_order=0,
		)
		# Rolled back per class only: each test bills its own two properties.
		tag = self._testMethodName
		landlord = create_customer("_Test Immo Billing Landlord")
		self.lease = make_lease(
			make_property(f"_Test Immo Billing A {tag}", owner=landlord),
			create_customer("_Test Immo Billing A"),
		)
		self.other = make_lease(
			make_property(f"_Test Immo Billing B {tag}", owner=landlord),
			create_customer("_Test Immo Billing B"),
		)
		for lease in (self.lease, self.other):
			make_lease_invoice_schedule(lease)
			make_due(lease, [0])

	def test_only_the_opened_lease_is_billed(self):
		result = generate_pending_invoices(self.lease)

		self.assertEqual(len(result["generated"]), 1)
		self.assertEqual(result["failed"], [])
		made = result["generated"][0]
		self.assertEqual(made["doctype"], "Sales Invoice")
		self.assertEqual(invoiced(self.lease), [made["name"]])
		self.assertEqual(frappe.db.get_value("Sales Invoice", made["name"], "lease"), self.lease)
		self.assertEqual(invoiced(self.other), [], "another lease of the site was billed")

	def test_a_second_click_bills_nothing_more(self):
		generate_pending_invoices(self.lease)

		self.assertEqual(generate_pending_invoices(self.lease), {"generated": [], "failed": []})
		self.assertEqual(len(invoiced(self.lease)), 1)

	def test_a_failed_billing_date_is_reported_and_the_next_one_is_billed(self):
		make_due(self.lease, [1, 0])
		calls = []

		def refuse_first(lease, names):
			calls.append(names)
			if len(calls) == 1:
				frappe.throw("_Test refused")
			return _create_schedule_group(lease, names)

		with patch(CREATE_GROUP, side_effect=refuse_first):
			result = generate_pending_invoices(self.lease)

		self.assertEqual(len(calls), 2)
		self.assertEqual(result["failed"], [{"date": add_days(today(), -1), "error": "_Test refused"}])
		self.assertEqual(len(result["generated"]), 1)
		self.assertEqual(invoiced(self.lease), [result["generated"][0]["name"]])
		self.assertFalse(
			[m for m in frappe.local.message_log if "_Test refused" in str(m)],
			"the refusal pop-up is still queued for the form",
		)

	def test_a_user_who_cannot_edit_the_lease_is_refused(self):
		user = make_user("_test_immo_billing_tenant@example.com", ["Tenant"])
		frappe.set_user(user)
		try:
			with self.assertRaises(frappe.PermissionError):
				generate_pending_invoices(self.lease)
		finally:
			frappe.set_user("Administrator")
		self.assertEqual(invoiced(self.lease), [])
