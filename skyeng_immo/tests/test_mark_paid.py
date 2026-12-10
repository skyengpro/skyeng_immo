"""A landlord marks a rent invoice as paid (IMMO-08), on a site shared by two landlords and two tenants."""

from unittest import skipUnless
from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, getdate, today

from skyeng_immo.immobilier.doctype.sky_immo_settings.sky_immo_settings import (
	LANDLORD_PAID_MODE,
	create_direct_collection_account,
	create_payment_modes,
)
from skyeng_immo.immobilier.doctype.sky_immo_settings.test_sky_immo_settings import cash_group, save_settings
from skyeng_immo.invitation import link_portal_user
from skyeng_immo.sky_immo import api
from skyeng_immo.sky_immo.notifications import send_payment_emails
from skyeng_immo.tests.utils import COMPANY, SharedSite, make_invoice

PAYMENT_REQUEST = "erpnext.accounts.doctype.payment_request.payment_request"
REFUSED = (frappe.DoesNotExistError, frappe.PermissionError)
WITHOUT_LOCAL_PAYMENTS = ["frappe", "erpnext", "payments", "propms", "skyeng_immo"]


def payments_of(invoice: str) -> list[str]:
	return frappe.get_all(
		"Payment Entry Reference",
		filters={"reference_doctype": "Sales Invoice", "reference_name": invoice, "docstatus": 1},
		pluck="parent",
	)


class MarkPaidCase(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.site = SharedSite()
		cls.account = create_direct_collection_account(COMPANY, cash_group(COMPANY))
		save_settings(
			allow_landlord_mark_paid=1,
			direct_collection_accounts=[{"company": COMPANY, "account": cls.account}],
		)
		create_payment_modes()

	def setUp(self):
		# Each test starts from the settings above, whatever an earlier test changed.
		frappe.db.savepoint("mark_paid_test")
		self.addCleanup(self.restore)

	def restore(self):
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="mark_paid_test")
		frappe.clear_document_cache("Sky Immo Settings", "Sky Immo Settings")

	def invoice_of(self, landlord: str) -> str:
		"""A new due invoice on a unit of `landlord`."""
		s, c = self.site, self.site.customers
		if landlord == "landlord1":
			return make_invoice(s.lease_1a, c["Payer"])
		return make_invoice(s.lease_2a, c["Tenant 2"])

	def mark(self, user: str, invoice: str, **kwargs) -> dict:
		with self.set_user(self.site.users[user]):
			return api.mark_invoice_paid(invoice, **kwargs)

	def can_mark(self, user: str, invoice: str) -> bool:
		with self.set_user(self.site.users[user]):
			return api.get_invoice(invoice)["canMarkPaid"]


class TestMarkPaid(MarkPaidCase):
	def test_each_landlord_confirms_only_their_own_invoices(self):
		own = {"landlord1": self.invoice_of("landlord1"), "landlord2": self.invoice_of("landlord2")}
		for landlord, other in (("landlord1", "landlord2"), ("landlord2", "landlord1")):
			with self.subTest(landlord=landlord):
				with self.assertRaises(REFUSED):
					self.mark(landlord, own[other])
		self.assertEqual(payments_of(own["landlord1"]) + payments_of(own["landlord2"]), [])
		for landlord, invoice in own.items():
			with self.subTest(landlord=landlord):
				self.assertEqual(self.mark(landlord, invoice)["status"], "paid")
				self.assertEqual(len(payments_of(invoice)), 1)

	def test_payment_entry_settles_the_whole_invoice_as_confirmed_by_the_landlord(self):
		invoice = self.invoice_of("landlord1")
		outstanding = frappe.db.get_value("Sales Invoice", invoice, "outstanding_amount")
		paid_on = today()
		self.mark("landlord1", invoice, posting_date=paid_on, reference="_TEST-MOMO-1")

		(name,) = payments_of(invoice)
		pe = frappe.get_doc("Payment Entry", name)
		self.assertEqual(pe.docstatus, 1)
		self.assertEqual(pe.paid_amount, outstanding)
		self.assertEqual(pe.mode_of_payment, LANDLORD_PAID_MODE)
		self.assertEqual(pe.paid_to, self.account)
		self.assertEqual((getdate(pe.posting_date), getdate(pe.reference_date)), (getdate(paid_on),) * 2)
		self.assertEqual(pe.reference_no, "_TEST-MOMO-1")
		self.assertEqual(pe.sky_immo_confirmed_by, self.site.users["landlord1"])
		self.assertEqual(frappe.db.get_value("Sales Invoice", invoice, "outstanding_amount"), 0)

	def test_both_sides_see_the_invoice_paid_and_how(self):
		invoice = self.invoice_of("landlord1")
		self.mark("landlord1", invoice)
		for user in ("landlord1", "tenant1"):
			with self.subTest(user=user), self.set_user(self.site.users[user]):
				detail = api.get_invoice(invoice)
				self.assertEqual(detail["status"], "paid")
				self.assertFalse(detail["canMarkPaid"])
				self.assertEqual([p["paidBy"] for p in detail["payments"]], ["landlord"])
				(row,) = [i for i in api.list_invoices("paid") if i["id"] == invoice]
				self.assertEqual(row["paidWith"], [{"mode": LANDLORD_PAID_MODE, "paidBy": "landlord"}])

	def test_button_and_endpoint_follow_the_setting(self):
		invoice = self.invoice_of("landlord1")
		self.assertTrue(self.can_mark("landlord1", invoice))
		save_settings(allow_landlord_mark_paid=0)
		self.assertFalse(self.can_mark("landlord1", invoice))
		with self.assertRaisesRegex(frappe.ValidationError, "cannot mark invoices as paid"):
			self.mark("landlord1", invoice)
		self.assertEqual(payments_of(invoice), [])

	def test_tenant_gets_no_button_and_is_refused(self):
		invoice = self.invoice_of("landlord1")
		self.assertFalse(self.can_mark("tenant1", invoice))
		with self.assertRaises(frappe.PermissionError):
			self.mark("tenant1", invoice)

	def test_second_confirmation_is_refused_and_records_nothing(self):
		invoice = self.invoice_of("landlord1")
		self.mark("landlord1", invoice)
		with self.assertRaisesRegex(frappe.ValidationError, "not due"):
			self.mark("landlord1", invoice)
		self.assertEqual(len(payments_of(invoice)), 1)

	def test_draft_invoice_is_out_of_scope(self):
		with self.assertRaises(REFUSED):
			self.mark("landlord1", self.site.invoice_unsubmitted)

	def test_refused_without_mode_or_direct_collection_account(self):
		invoice = self.invoice_of("landlord1")
		save_settings(landlord_paid_mode=None)
		with self.assertRaisesRegex(frappe.ValidationError, "No mode of payment"):
			self.mark("landlord1", invoice)
		save_settings(landlord_paid_mode=LANDLORD_PAID_MODE, direct_collection_accounts=[])
		with self.assertRaisesRegex(frappe.ValidationError, "no direct-collection account"):
			self.mark("landlord1", invoice)
		self.assertEqual(payments_of(invoice), [])

	def test_payment_date_is_neither_future_nor_before_the_invoice(self):
		invoice = self.invoice_of("landlord1")
		for paid_on, message in ((add_days(today(), 1), "future"), (add_days(today(), -1), "before")):
			with self.subTest(paid_on=paid_on), self.assertRaisesRegex(frappe.ValidationError, message):
				self.mark("landlord1", invoice, posting_date=paid_on)
		self.assertEqual(payments_of(invoice), [])

	def test_mode_b_manager_confirms_on_the_owner_they_are_linked_to(self):
		invoice = self.invoice_of("landlord2")
		# A manager sees every property, yet decides only for a Customer they are a portal user of.
		self.assertFalse(self.can_mark("manager", invoice))
		with self.assertRaises(frappe.PermissionError):
			self.mark("manager", invoice)
		link_portal_user(self.site.customers["Landlord 2"], self.site.users["manager"])
		self.assertTrue(self.can_mark("manager", invoice))
		self.assertEqual(self.mark("manager", invoice)["status"], "paid")

	def test_landlord_gets_no_notice_of_their_own_confirmation(self):
		invoice = self.invoice_of("landlord1")
		self.mark("landlord1", invoice)
		(pe,) = payments_of(invoice)
		with patch("skyeng_immo.sky_immo.notifications.send") as send:
			send_payment_emails(pe)
		self.assertEqual([c.args[0] for c in send.call_args_list], ["Receipt"])

	def test_desk_payment_still_sends_the_landlord_notice(self):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		invoice = self.invoice_of("landlord1")
		pe = get_payment_entry("Sales Invoice", invoice)
		pe.reference_no = invoice
		pe.insert().submit()
		with patch("skyeng_immo.sky_immo.notifications.send") as send:
			send_payment_emails(pe.name)
		self.assertEqual([c.args[0] for c in send.call_args_list], ["Receipt", "Payment notice"])


@skipUnless("local_payments" in frappe.get_installed_apps(), "local_payments is not installed")
class TestMarkPaidWithOnlinePayment(MarkPaidCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		from local_payments.local_payments.doctype.mtn_momo_settings.test_mtn_momo_settings import (
			make_settings,
		)

		# One of local_payments' own gateways, so its Payment Request hooks apply. Disabled: no provider call.
		settings = make_settings(gateway_name="_test_immo", enabled=0)
		cls.gateway = settings.payment_gateway_name
		cls.gateway_account = (
			frappe.get_doc(
				{
					"doctype": "Payment Gateway Account",
					"payment_gateway": cls.gateway,
					"company": COMPANY,
					"currency": frappe.get_cached_value("Company", COMPANY, "default_currency"),
					"payment_account": "_Test Bank - _TC",
				}
			)
			.insert()
			.name
		)

	def payment_request(self, invoice: str) -> str:
		from erpnext.accounts.doctype.payment_request.payment_request import make_payment_request

		with (
			patch(
				f"{PAYMENT_REQUEST}.PaymentRequest.get_payment_url", return_value="https://example.com/pay"
			),
			patch(f"{PAYMENT_REQUEST}.PaymentRequest.send_email"),
		):
			return make_payment_request(
				dt="Sales Invoice",
				dn=invoice,
				mute_email=1,
				payment_gateway_account=self.gateway_account,
				submit_doc=1,
				return_doc=1,
			).name

	def session(self, request: str, attempt: str, status: str = "Open", authorization: str = "") -> str:
		from local_payments.reconcile import save_state

		values = frappe.db.get_value("Payment Request", request, ["grand_total", "currency"], as_dict=True)
		return save_state(
			frappe.get_doc(
				{
					"doctype": "Local Payment",
					"payment_gateway": self.gateway,
					"reference_doctype": "Payment Request",
					"reference_docname": request,
					"amount": values.grand_total,
					"currency": values.currency,
					"status": status,
					"authorization": authorization,
					"attempts": [{"attempt_id": frappe.generate_hash(length=36), "status": attempt}],
				}
			)
		).name

	def test_refused_while_an_attempt_is_underway(self):
		for attempt in ("Initiated", "Pending", "Unresolved"):
			with self.subTest(attempt=attempt):
				invoice = self.invoice_of("landlord1")
				request = self.payment_request(invoice)
				self.session(request, attempt)
				with self.assertRaisesRegex(frappe.ValidationError, "online payment is in progress"):
					self.mark("landlord1", invoice)
				self.assertEqual(frappe.db.get_value("Payment Request", request, "docstatus"), 1)
				self.assertEqual(payments_of(invoice), [])

	def test_refused_while_a_received_payment_is_not_booked(self):
		invoice = self.invoice_of("landlord1")
		request = self.payment_request(invoice)
		self.session(request, "Succeeded", status="Paid", authorization="Pending")
		with self.assertRaisesRegex(frappe.ValidationError, "online payment is in progress"):
			self.mark("landlord1", invoice)
		self.assertEqual(payments_of(invoice), [])

	def test_open_request_is_cancelled_and_its_link_closed(self):
		invoice = self.invoice_of("landlord1")
		request = self.payment_request(invoice)
		session = self.session(request, "Failed")
		self.assertEqual(self.mark("landlord1", invoice)["status"], "paid")
		self.assertEqual(frappe.db.get_value("Payment Request", request, "docstatus"), 2)
		self.assertEqual(frappe.db.get_value("Local Payment", session, "status"), "Void")
		self.assertEqual(len(payments_of(invoice)), 1)

	def test_without_local_payments_the_request_is_left_to_erpnext(self):
		invoice = self.invoice_of("landlord1")
		request = self.payment_request(invoice)
		with patch("frappe.get_installed_apps", return_value=WITHOUT_LOCAL_PAYMENTS):
			self.assertEqual(self.mark("landlord1", invoice)["status"], "paid")
		# ERPNext allocates the entry to the open request (allocate_open_payment_requests_to_references).
		self.assertEqual(
			frappe.db.get_value("Payment Request", request, ["docstatus", "status"]), (1, "Paid")
		)
