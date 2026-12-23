"""A landlord registers a tenant on a free unit and manages the leases of their properties.

doc/plan-landlord-registers-tenants.md. Site shared by two landlords and two tenants (tests/utils.py).
All data is obviously fake.
"""

from unittest.mock import patch

import frappe
from erpnext.selling.doctype.sales_order.test_sales_order import make_sales_order
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, add_months, getdate, today
from propms.tests.utils import create_item

from skyeng_immo.access import LANDLORD, TENANT, get_scope
from skyeng_immo.immobilier.doctype.sky_immo_settings.test_sky_immo_settings import make_user, save_settings
from skyeng_immo.sky_immo import api, landlord_leases
from skyeng_immo.tests.test_invitation import make_outgoing_account
from skyeng_immo.tests.utils import SharedSite, make_invoice, make_property

REFUSED = (frappe.DoesNotExistError, frappe.PermissionError)
RENT_ITEM = "_Test Immo LL Rent"


def rent_item() -> str:
	item = create_item(RENT_ITEM)
	frappe.db.set_value("Item", item, "sky_immo_is_rent", 1)
	return item


def schedule_rows(lease: str) -> int:
	return frappe.db.count("Lease Invoice Schedule", {"parenttype": "Lease", "parent": lease})


def queued_to(email: str) -> int:
	return frappe.db.count("Email Queue Recipient", {"recipient": email})


class LandlordLeaseCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.site = SharedSite()
		cls.item = rent_item()
		make_outgoing_account()
		frappe.db.set_single_value(
			"Property Management Settings", "invoice_start_date", add_months(today(), -36)
		)
		save_settings(allow_landlord_tenants=1, landlord_rent_item=cls.item)

	def setUp(self):
		frappe.db.savepoint("landlord_leases_test")
		self.addCleanup(self.restore)
		# Free units: one of landlord 1 (inherits building 1), one of landlord 2.
		self.free1 = make_property("_Test Immo LL Free 1", parent=self.site.building1)
		self.free2 = make_property("_Test Immo LL Free 2", parent=self.site.building2)
		frappe.db.set_value("Property", self.free1, {"rent": 250, "security_deposit": 500})
		# The hourly attempt counter lives in the cache, outside the rolled-back transaction.
		for user in self.site.users.values():
			landlord_leases.reset_attempts(user)

	def restore(self):
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="landlord_leases_test")
		frappe.clear_document_cache("Sky Immo Settings", "Sky Immo Settings")
		frappe.local.message_log = []

	def as_user(self, key: str):
		return self.set_user(self.site.users.get(key, key))

	def register(self, user: str, unit: str, **values) -> dict:
		terms = {
			"start_date": today(),
			# PropMS counts the end date in the lease: twelve whole months end the day before.
			"end_date": add_days(add_months(today(), 12), -1),
			"rent": 250,
			"notice_period": 30,
			"frequency": "Monthly",
			"deposit": 500,
		}
		if "customer" not in values:
			terms.update(tenant_name="_Test Immo New Tenant", email="_test_immo_ll_new@example.com")
		terms.update(values)
		with self.as_user(user):
			return api.register_tenant(unit, **terms)


class TestRegisterTenant(LandlordLeaseCase):
	def test_creates_customer_lease_schedule_user_and_invitation(self):
		# ERPNext sets this guard and never clears it: an earlier test would hide its Customer role.
		frappe.flags.setting_role = False
		result = self.register("landlord1", self.free1, phone="+237600000000")

		lease = frappe.get_doc("Lease", result["lease"])
		customer = result["customer"]
		self.assertEqual(
			(lease.property, lease.lease_customer, lease.customer), (self.free1, customer, customer)
		)
		self.assertEqual(lease.sky_immo_created_by, self.site.users["landlord1"])
		self.assertEqual(lease.notice_period, 30)
		(line,) = lease.lease_item
		self.assertEqual((line.lease_item, line.amount, line.paid_by), (self.item, 250, customer))
		self.assertEqual(lease.lease_status, "Active")
		self.assertEqual(schedule_rows(lease.name), 12)
		# Only the schedule: invoices are left to PropMS's daily job.
		self.assertFalse(frappe.db.exists("Sales Invoice", {"lease": lease.name}))

		email = "_test_immo_ll_new@example.com"
		self.assertEqual(frappe.db.get_value("Customer", customer, "sky_immo_role"), TENANT)
		self.assertTrue(frappe.db.get_value("Customer", customer, "customer_primary_contact"))
		# Not ERPNext's Customer role either: it would open the ERPNext portal beside this app.
		self.assertEqual(
			set(frappe.get_roles(email)) & {TENANT, LANDLORD, "System Manager", "Customer"}, {TENANT}
		)
		self.assertEqual(frappe.db.get_value("User", email, "user_type"), "Website User")
		self.assertTrue(result["invited"])
		self.assertEqual(queued_to(email), 1)

		# The new tenant sees the lease, the landlord sees it on their side.
		self.assertIn(lease.name, get_scope(email).rented_leases)
		self.assertIn(lease.name, get_scope(self.site.users["landlord1"]).owned_leases)

	def test_another_landlords_unit_is_refused_and_nothing_written(self):
		leases = frappe.db.count("Lease")
		for user, unit in (("landlord1", self.free2), ("landlord2", self.free1), ("tenant1", self.free1)):
			with self.subTest(user=user), self.assertRaises(REFUSED):
				self.register(user, unit)
		self.assertEqual(frappe.db.count("Lease"), leases)
		self.assertFalse(frappe.db.exists("User", "_test_immo_ll_new@example.com"))

	def test_setting_off_refuses_and_hides_the_button(self):
		save_settings(allow_landlord_tenants=0)
		with self.as_user("landlord1"):
			self.assertFalse(api.get_property(self.free1)["canAddTenant"])
		with self.assertRaisesRegex(frappe.ValidationError, "cannot register tenants"):
			self.register("landlord1", self.free1)

	def test_button_only_on_free_units_of_the_owner(self):
		with self.as_user("landlord1"):
			units = {
				u["id"]: u["canAddTenant"]
				for s in api.list_properties()["sections"]
				for g in s["groups"]
				for u in g["units"]
			}
		self.assertTrue(units[self.free1])
		self.assertFalse(units[self.site.unit1a])  # let
		with self.as_user("landlord1"):
			self.assertFalse(api.get_property(self.site.building1)["canAddTenant"])

	def test_form_is_prefilled_from_the_property(self):
		with self.as_user("landlord1"):
			form = api.get_new_lease_form(self.free1)
		self.assertEqual((form["rent"], form["deposit"]), (250, 500))
		# Landlord 1's tenants only: tenant 1 and tenant 2 (former tenant of 1A), never "Payer".
		self.assertEqual(
			{t["id"] for t in form["tenants"]},
			{self.site.customers["Tenant 1"], self.site.customers["Tenant 2"]},
		)

	def test_existing_tenant_of_the_landlord_gets_a_second_lease(self):
		customer = self.site.customers["Tenant 1"]
		result = self.register("landlord1", self.free1, customer=customer)
		self.assertEqual(result["customer"], customer)
		self.assertFalse(result["invited"])
		self.assertIn(result["lease"], get_scope(self.site.users["tenant1"]).rented_leases)

	def test_tenant_of_another_landlord_cannot_be_picked_but_can_be_named_by_email(self):
		# Tenant 1 rents 1A from landlord 1, so landlord 2 cannot pick them from the tenant list.
		with self.assertRaises(REFUSED):
			self.register("landlord2", self.free2, customer=self.site.customers["Tenant 1"])
		# Given by email, the same person is reused unchanged.
		result = self.register(
			"landlord2", self.free2, tenant_name="Ignored", email=self.site.users["tenant1"]
		)
		self.assertEqual(result["customer"], self.site.customers["Tenant 1"])
		self.assertTrue(result["reused"])
		self.assertNotEqual(frappe.db.get_value("Customer", result["customer"], "customer_name"), "Ignored")

		# The tenant sees both leases; each landlord only their own, and only their own invoices.
		self.assertTrue(
			{self.site.lease_1a, result["lease"]} <= get_scope(self.site.users["tenant1"]).rented_leases
		)
		invoice = make_invoice(result["lease"], self.site.customers["Tenant 1"])
		landlord1 = get_scope(self.site.users["landlord1"])
		self.assertNotIn(result["lease"], landlord1.leases)
		with self.as_user("landlord1"), self.assertRaises(REFUSED):
			api.get_invoice(invoice)
		with self.as_user("landlord2"):
			self.assertEqual(api.get_invoice(invoice)["id"], invoice)
			with self.assertRaises(REFUSED):
				api.get_lease(self.site.lease_1a)

	def test_desk_accounts_and_the_owner_cannot_be_put_on_a_lease(self):
		staff = make_user("_test_immo_ll_staff@example.com", ["Property Manager"])
		for email in (staff, self.site.users["landlord1"]):
			with self.subTest(email=email), self.assertRaisesRegex(frappe.ValidationError, "cannot be used"):
				self.register("landlord1", self.free1, email=email)
		self.assertNotIn(TENANT, frappe.get_roles(staff))

	def test_overlapping_upcoming_lease_is_refused(self):
		start = add_days(today(), 60)
		self.register("landlord1", self.free1, start_date=start, end_date=add_months(start, 6))
		with self.assertRaisesRegex(frappe.ValidationError, "already let"):
			self.register("landlord1", self.free1, email="_test_immo_ll_other@example.com")

	def test_terms_are_checked(self):
		cases = {
			"start in the past": {"start_date": add_days(today(), -1)},
			"end before start": {"end_date": today()},
			"no rent": {"rent": 0},
			"no notice period": {"notice_period": ""},
			"bad frequency": {"frequency": "Weekly"},
			"bad email": {"email": "not-an-email"},
			"markup in name": {"tenant_name": "<b>x</b>"},
			"notice period not a number": {"notice_period": "abc"},
			"notice period with a unit": {"notice_period": "30d"},
			"lease longer than the maximum": {"end_date": add_months(today(), 12 * 10 + 1)},
		}
		for label, values in cases.items():
			with self.subTest(label), self.assertRaises(frappe.ValidationError):
				self.register("landlord1", self.free1, **values)
		self.assertFalse(frappe.db.exists("Lease", {"property": self.free1}))

	def test_every_attempt_counts_toward_the_hourly_limit(self):
		# Refused attempts count too: otherwise emails could be probed without limit.
		staff = make_user("_test_immo_ll_staff@example.com", ["Property Manager"])
		with patch.object(landlord_leases, "ATTEMPTS_PER_HOUR", 3):
			for _attempt in range(3):
				with self.assertRaisesRegex(frappe.ValidationError, "cannot be used"):
					self.register("landlord1", self.free1, email=staff)
			with self.assertRaisesRegex(frappe.ValidationError, "Too many"):
				self.register("landlord1", self.free1)
			# Per account: another landlord is not affected.
			self.register("landlord2", self.free2)

	def test_button_hidden_while_the_next_lease_has_not_started(self):
		start = add_days(today(), 30)
		self.register("landlord1", self.free1, start_date=start, end_date=add_months(start, 6))
		with self.as_user("landlord1"):
			self.assertEqual(api.get_property(self.free1)["status"], "available")
			self.assertFalse(api.get_property(self.free1)["canAddTenant"])
			units = {
				u["id"]: u["canAddTenant"]
				for s in api.list_properties()["sections"]
				for g in s["groups"]
				for u in g["units"]
			}
		self.assertFalse(units[self.free1])


class TestManageLease(LandlordLeaseCase):
	def setUp(self):
		super().setUp()
		self.lease = self.register("landlord1", self.free1)["lease"]

	def update(self, user: str, **values) -> dict:
		lease = frappe.get_doc("Lease", self.lease)
		terms = {
			"start_date": str(lease.start_date),
			"end_date": str(lease.end_date),
			"rent": lease.lease_item[0].amount,
			"notice_period": lease.notice_period,
			"frequency": lease.lease_item[0].frequency,
			"deposit": lease.security_deposit,
		}
		terms.update(values)
		with self.as_user(user):
			return api.update_lease(self.lease, **terms)

	def test_owner_edits_terms_and_the_schedule_follows(self):
		with self.as_user("landlord1"):
			detail = api.get_lease(self.lease)
		self.assertEqual(detail["actions"], {"canEdit": True, "canCancel": True})
		self.assertEqual(detail["terms"]["rent"], 250)

		self.update("landlord1", rent=300, end_date=add_days(add_months(today(), 6), -1), notice_period=60)
		lease = frappe.get_doc("Lease", self.lease)
		self.assertEqual((lease.lease_item[0].amount, lease.notice_period), (300, 60))
		self.assertEqual(schedule_rows(self.lease), 6)
		self.assertEqual(
			set(frappe.get_all("Lease Invoice Schedule", filters={"parent": self.lease}, pluck="rate")), {300}
		)

	def test_other_users_cannot_edit_or_cancel(self):
		for user in ("landlord2", "tenant1"):
			with self.subTest(user=user):
				with self.assertRaises(REFUSED):
					self.update(user, rent=1)
				with self.as_user(user), self.assertRaises(REFUSED):
					api.cancel_lease(self.lease)
		self.assertEqual(frappe.get_doc("Lease", self.lease).lease_item[0].amount, 250)

	def test_invoiced_lease_keeps_its_start_and_cannot_be_cancelled(self):
		invoice = make_invoice(self.lease, frappe.db.get_value("Lease", self.lease, "lease_customer"))
		row = frappe.get_all(
			"Lease Invoice Schedule",
			filters={"parent": self.lease},
			pluck="name",
			order_by="schedule_start_date asc",
			limit=1,
		)[0]
		frappe.db.set_value("Lease Invoice Schedule", row, "invoice_number", invoice)
		with self.assertRaisesRegex(frappe.ValidationError, "start date cannot change"):
			self.update("landlord1", start_date=add_days(today(), 3))
		with self.as_user("landlord1"), self.assertRaisesRegex(frappe.ValidationError, "has invoices"):
			api.cancel_lease(self.lease)
		# Ending it earlier is still possible, from the invoiced period on.
		self.update("landlord1", end_date=add_months(today(), 2))
		self.assertEqual(
			getdate(frappe.db.get_value("Lease", self.lease, "end_date")), getdate(add_months(today(), 2))
		)
		with self.assertRaises(frappe.ValidationError):
			self.update("landlord1", end_date=add_days(today(), -1))

	def test_cancel_frees_the_unit_and_hides_the_lease(self):
		with self.as_user("landlord1"):
			api.cancel_lease(self.lease)
		self.assertEqual(frappe.db.get_value("Lease", self.lease, "lease_status"), "Not Materialized")
		self.assertEqual(schedule_rows(self.lease), 0)
		self.assertNotIn(self.lease, get_scope(self.site.users["landlord1"]).leases)
		# The unit can be let again.
		self.register("landlord1", self.free1, email="_test_immo_ll_next@example.com")

	def test_end_date_never_cuts_an_invoiced_period(self):
		customer = frappe.db.get_value("Lease", self.lease, "lease_customer")
		rows = frappe.get_all(
			"Lease Invoice Schedule",
			filters={"parent": self.lease},
			fields=["name", "schedule_start_date"],
			order_by="schedule_start_date asc",
		)[:3]
		for row in rows:  # the first three months are billed, in order
			frappe.db.set_value(
				"Lease Invoice Schedule", row.name, "invoice_number", make_invoice(self.lease, customer)
			)
		third = rows[-1].schedule_start_date
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be before"):
			self.update("landlord1", end_date=str(add_days(third, -1)))
		self.update("landlord1", end_date=str(add_days(add_months(third, 1), -1)))
		self.assertEqual(schedule_rows(self.lease), 3)

	def test_end_date_never_cuts_a_period_billed_by_sales_order(self):
		rows = frappe.get_all(
			"Lease Invoice Schedule",
			filters={"parent": self.lease},
			fields=["name", "schedule_start_date"],
			order_by="schedule_start_date asc",
		)[:3]
		customer = frappe.db.get_value("Lease", self.lease, "lease_customer")
		for row in rows:
			order = make_sales_order(customer=customer, do_not_submit=True)
			frappe.db.set_value("Lease Invoice Schedule", row.name, "sales_order_number", order.name)
		with self.assertRaisesRegex(frappe.ValidationError, "cannot be before"):
			self.update("landlord1", end_date=str(add_days(rows[-1].schedule_start_date, -1)))


class TestEnrollmentStaysWithStaff(IntegrationTestCase):
	def test_only_managers_invite_and_give_the_landlord_role(self):
		from skyeng_immo.invitation import invite_customer

		landlord = make_user("_test_immo_ll_landlord@example.com", [LANDLORD])
		with self.set_user(landlord), self.assertRaises(frappe.PermissionError):
			invite_customer("_Test Customer", role=LANDLORD)
