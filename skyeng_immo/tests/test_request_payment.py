"""A landlord requests payment of a rent invoice (IMMO-09), on a site shared by two landlords and two tenants.

Landlord 1 has a gateway in the tests that need one, landlord 2 never does. The invoice of unit 1A is
billed to a third-party payer: the email still goes to the tenant of the lease.
"""

from unittest import skipUnless
from unittest.mock import patch

import frappe
from frappe.utils import today

from skyeng_immo.immobilier.doctype.sky_immo_settings.test_sky_immo_settings import save_settings
from skyeng_immo.invitation import link_portal_user
from skyeng_immo.sky_immo import api
from skyeng_immo.tests.test_mark_paid import PAYMENT_REQUEST, REFUSED, WITHOUT_LOCAL_PAYMENTS, MarkPaidCase
from skyeng_immo.tests.utils import COMPANY

SETTINGS_MODULE = "skyeng_immo.immobilier.doctype.sky_immo_settings.sky_immo_settings"


def requests_of(invoice: str, docstatus: int = 1) -> list[str]:
	return frappe.get_all(
		"Payment Request",
		filters={"reference_doctype": "Sales Invoice", "reference_name": invoice, "docstatus": docstatus},
		pluck="name",
	)


class RequestPaymentCase(MarkPaidCase):
	def setUp(self):
		super().setUp()
		patcher = patch("frappe.sendmail")
		self.sendmail = patcher.start()
		self.addCleanup(patcher.stop)

	def request(self, user: str, invoice: str) -> dict:
		with self.set_user(self.site.users[user]):
			return api.request_invoice_payment(invoice)

	def state(self, user: str, invoice: str) -> dict | None:
		with self.set_user(self.site.users[user]):
			return api.get_invoice(invoice)["paymentRequest"]

	def emails(self) -> list[dict]:
		return [c.kwargs for c in self.sendmail.call_args_list]

	def assert_nothing_done(self, invoice: str):
		self.assertEqual(self.emails(), [])
		self.assertIsNone(frappe.db.get_value("Sales Invoice", invoice, "sky_immo_payment_requested_on"))

	def allow_new_request(self, invoice: str):
		"""Move the last request to another day, so the next one is not today's second."""
		frappe.db.set_value("Sales Invoice", invoice, "sky_immo_payment_requested_on", None)
		self.sendmail.reset_mock()


class TestRequestPayment(RequestPaymentCase):
	def test_landlord_without_gateway_sends_a_reminder_without_link(self):
		invoice = self.invoice_of("landlord2")
		result = self.request("landlord2", invoice)

		self.assertEqual(result["sent"], "reminder")
		self.assertEqual(result["paymentRequest"], {"lastOn": today(), "availableToday": False})
		self.assertEqual(requests_of(invoice), [])
		[email] = self.emails()
		self.assertEqual(email["recipients"], [self.site.users["tenant2"]])
		self.assertIn(invoice, email["message"])
		self.assertIn(frappe.utils.formatdate(result["dueDate"]), email["message"])
		self.assertNotIn("href", email["message"])

	def test_second_request_the_same_day_is_refused(self):
		invoice = self.invoice_of("landlord2")
		self.request("landlord2", invoice)
		self.sendmail.reset_mock()
		with self.assertRaisesRegex(frappe.ValidationError, "already requested today"):
			self.request("landlord2", invoice)
		self.assertEqual(self.emails(), [])

	def test_each_landlord_requests_only_their_own_invoices(self):
		own = {"landlord1": self.invoice_of("landlord1"), "landlord2": self.invoice_of("landlord2")}
		for landlord, other in (("landlord1", "landlord2"), ("landlord2", "landlord1")):
			with self.subTest(landlord=landlord):
				with self.assertRaises(REFUSED):
					self.request(landlord, own[other])
				self.assert_nothing_done(own[other])

	def test_tenant_gets_no_button_and_is_refused(self):
		invoice = self.invoice_of("landlord1")
		self.assertIsNone(self.state("tenant1", invoice))
		with self.assertRaises(frappe.PermissionError):
			self.request("tenant1", invoice)
		self.assert_nothing_done(invoice)

	def test_button_does_not_depend_on_the_mark_paid_setting(self):
		save_settings(allow_landlord_mark_paid=0)
		invoice = self.invoice_of("landlord1")
		self.assertEqual(self.state("landlord1", invoice), {"lastOn": None, "availableToday": True})

	def test_paid_invoice_has_no_button_and_is_refused(self):
		invoice = self.invoice_of("landlord1")
		self.mark("landlord1", invoice)
		self.assertIsNone(self.state("landlord1", invoice))
		with self.assertRaisesRegex(frappe.ValidationError, "not due"):
			self.request("landlord1", invoice)
		self.assert_nothing_done(invoice)

	def test_cancelled_invoice_is_refused(self):
		invoice = self.invoice_of("landlord1")
		frappe.get_doc("Sales Invoice", invoice).cancel()
		with self.assertRaises(REFUSED):
			self.request("landlord1", invoice)
		self.assert_nothing_done(invoice)

	def test_only_the_tenants_of_the_lease_receive_the_email(self):
		# 1A's invoice is billed to the payer, who has an email address of their own.
		frappe.db.set_value(
			"Customer", self.site.customers["Payer"], "email_id", "_test_immo_payer@example.com"
		)
		with patch("frappe.get_installed_apps", return_value=WITHOUT_LOCAL_PAYMENTS):
			self.request("landlord1", self.invoice_of("landlord1"))
		self.assertEqual([e["recipients"] for e in self.emails()], [[self.site.users["tenant1"]]])

	def test_refused_when_the_tenant_has_no_email_address(self):
		tenant = self.site.customers["Tenant 1"]
		frappe.db.delete("Portal User", {"parent": tenant, "parenttype": "Customer"})
		frappe.db.set_value("Customer", tenant, "email_id", None)
		invoice = self.invoice_of("landlord1")
		with self.assertRaisesRegex(frappe.ValidationError, "no email address"):
			self.request("landlord1", invoice)
		self.assert_nothing_done(invoice)

	def test_refused_when_no_email_can_be_sent(self):
		self.sendmail.side_effect = frappe.OutgoingEmailError
		invoice = self.invoice_of("landlord2")
		with self.assertRaisesRegex(frappe.ValidationError, "could not be sent"):
			self.request("landlord2", invoice)
		self.assertIsNone(frappe.db.get_value("Sales Invoice", invoice, "sky_immo_payment_requested_on"))

	def test_property_manager_requests_on_the_customer_own_properties(self):
		# Mode B: the manager acts on properties whose owner they are a portal user of, and only there.
		link_portal_user(self.site.customers["Landlord 1"], self.site.users["manager"])
		own, third_party = self.invoice_of("landlord1"), self.invoice_of("landlord2")
		self.assertIsNotNone(self.state("manager", own))
		self.assertIsNone(self.state("manager", third_party))
		with self.assertRaises(frappe.PermissionError):
			self.request("manager", third_party)
		with patch("frappe.get_installed_apps", return_value=WITHOUT_LOCAL_PAYMENTS):
			self.assertEqual(self.request("manager", own)["sent"], "reminder")


@skipUnless("local_payments" in frappe.get_installed_apps(), "local_payments is not installed")
class TestRequestPaymentWithGateway(RequestPaymentCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		settings = cls.make_gateway("_test_immo_request")
		cls.gateway_settings = (settings.doctype, settings.name)
		cls.gateway = settings.payment_gateway_name
		cls.gateway_account = cls.make_gateway_account(cls.gateway)
		cls.set_landlord_gateway(cls.gateway_account)

	@staticmethod
	def make_gateway(name: str):
		"""An enabled MTN MoMo gateway in the test company's currency. It never calls the provider here."""
		from local_payments.local_payments.doctype.mtn_momo_settings.test_mtn_momo_settings import (
			make_settings,
		)

		# Saved disabled, so ERPNext's payment_gateway_enabled hook adds no account of its own.
		settings = make_settings(gateway_name=name, enabled=0, currency="INR")
		frappe.db.set_value(settings.doctype, settings.name, "enabled", 1)
		return settings

	@classmethod
	def make_gateway_account(cls, gateway: str) -> str:
		return (
			frappe.get_doc(
				{
					"doctype": "Payment Gateway Account",
					"payment_gateway": gateway,
					"company": COMPANY,
					"payment_account": cls.account,
				}
			)
			.insert()
			.name
		)

	@classmethod
	def set_landlord_gateway(cls, gateway_account: str):
		# The test company books in INR; the settings accept only XAF gateways otherwise.
		with patch(f"{SETTINGS_MODULE}.GATEWAY_CURRENCY", "INR"):
			save_settings(
				landlord_gateways=[
					{"landlord": cls.site.customers["Landlord 1"], "payment_gateway_account": gateway_account}
				]
			)

	def session(self, request: str, attempt: str) -> str:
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
					"attempts": [{"attempt_id": frappe.generate_hash(length=36), "status": attempt}],
				}
			)
		).name

	def first_request(self) -> tuple[str, str]:
		"""A new invoice of landlord 1 with one payment request sent; the next request may go today."""
		invoice = self.invoice_of("landlord1")
		self.request("landlord1", invoice)
		[request] = requests_of(invoice)
		self.allow_new_request(invoice)
		return invoice, request

	def assert_gateway_refused(self, invoice: str):
		with self.assertRaisesRegex(frappe.ValidationError, "Online payment is not available"):
			self.request("landlord1", invoice)
		self.assert_nothing_done(invoice)
		self.assertEqual(requests_of(invoice), [])

	def test_payment_link_is_emailed_and_erpnext_sends_nothing(self):
		invoice = self.invoice_of("landlord1")
		with patch(f"{PAYMENT_REQUEST}.PaymentRequest.send_email") as erpnext_email:
			result = self.request("landlord1", invoice)

		self.assertEqual(result["sent"], "link")
		erpnext_email.assert_not_called()
		[name] = requests_of(invoice)
		request = frappe.get_doc("Payment Request", name)
		self.assertEqual(request.payment_gateway_account, self.gateway_account)
		self.assertEqual(
			request.mode_of_payment, frappe.db.get_single_value("Sky Immo Settings", "online_payment_mode")
		)
		self.assertEqual(request.grand_total, result["total"])
		self.assertTrue(request.mute_email)
		[email] = self.emails()
		self.assertEqual(email["recipients"], [self.site.users["tenant1"]])
		self.assertIn(request.payment_url, email["message"])
		self.assertIn(invoice, email["message"])

		self.sendmail.reset_mock()
		with self.assertRaisesRegex(frappe.ValidationError, "already requested today"):
			self.request("landlord1", invoice)
		self.assertEqual((self.emails(), requests_of(invoice)), ([], [name]))

	def test_open_request_with_the_same_gateway_and_amount_is_reused(self):
		invoice, request = self.first_request()
		self.request("landlord1", invoice)
		self.assertEqual(requests_of(invoice), [request])
		self.assertIn(
			frappe.db.get_value("Payment Request", request, "payment_url"), self.emails()[0]["message"]
		)

	def test_open_request_with_another_amount_is_replaced(self):
		invoice, request = self.first_request()
		session = frappe.db.get_value("Local Payment", {"reference_docname": request})
		frappe.db.set_value("Payment Request", request, {"grand_total": 50, "outstanding_amount": 50})
		self.request("landlord1", invoice)
		self.assertEqual(frappe.db.get_value("Payment Request", request, "docstatus"), 2)
		self.assertEqual(frappe.db.get_value("Local Payment", session, "status"), "Void")
		[new] = requests_of(invoice)
		self.assertNotEqual(new, request)

	def test_open_request_with_another_gateway_is_replaced(self):
		invoice, request = self.first_request()
		# Its name comes from the gateway (PaymentGatewayAccount.autoname): another account needs another gateway.
		other = self.make_gateway_account(self.make_gateway("_test_immo_request_2").payment_gateway_name)
		self.set_landlord_gateway(other)
		self.request("landlord1", invoice)
		self.assertEqual(frappe.db.get_value("Payment Request", request, "docstatus"), 2)
		[new] = requests_of(invoice)
		self.assertEqual(frappe.db.get_value("Payment Request", new, "payment_gateway_account"), other)

	def test_failed_request_is_replaced(self):
		# ERPNext deducts every submitted request, a failed one included, from what it may still request.
		invoice, request = self.first_request()
		frappe.db.set_value("Payment Request", request, "status", "Failed")
		self.request("landlord1", invoice)
		self.assertEqual(frappe.db.get_value("Payment Request", request, "docstatus"), 2)
		self.assertEqual(len(requests_of(invoice)), 1)

	def test_refused_while_an_online_attempt_is_underway(self):
		for attempt in ("Initiated", "Pending", "Unresolved"):
			with self.subTest(attempt=attempt):
				invoice, request = self.first_request()
				self.session(request, attempt)
				with self.assertRaisesRegex(frappe.ValidationError, "online payment is in progress"):
					self.request("landlord1", invoice)
				self.assert_nothing_done(invoice)
				self.assertEqual(requests_of(invoice), [request])

	def test_refused_while_staff_handle_a_request_in_the_desk(self):
		for status, docstatus in (
			("Draft", 0),
			("Initiated", 1),
			("Partially Paid", 1),
			("Payment Ordered", 1),
		):
			with self.subTest(status=status):
				invoice, request = self.first_request()
				frappe.db.set_value("Payment Request", request, {"status": status, "docstatus": docstatus})
				with self.assertRaisesRegex(frappe.ValidationError, "handled in the desk"):
					self.request("landlord1", invoice)
				self.assert_nothing_done(invoice)
				self.assertEqual(frappe.db.get_value("Payment Request", request, "docstatus"), docstatus)

	def test_refused_without_reminder_when_the_gateway_is_disabled(self):
		frappe.db.set_value(*self.gateway_settings, "enabled", 0)
		self.assert_gateway_refused(self.invoice_of("landlord1"))

	def test_refused_without_reminder_when_the_gateway_account_is_deleted(self):
		frappe.db.delete("Payment Gateway Account", self.gateway_account)
		self.assert_gateway_refused(self.invoice_of("landlord1"))

	def test_refused_without_reminder_when_the_online_mode_is_not_set(self):
		with patch(f"{SETTINGS_MODULE}.GATEWAY_CURRENCY", "INR"):
			save_settings(online_payment_mode=None)
		self.assert_gateway_refused(self.invoice_of("landlord1"))

	def test_landlord_without_gateway_still_gets_a_reminder(self):
		invoice = self.invoice_of("landlord2")
		self.assertEqual(self.request("landlord2", invoice)["sent"], "reminder")
		self.assertEqual(requests_of(invoice), [])

	def test_without_local_payments_every_request_is_a_reminder(self):
		invoice = self.invoice_of("landlord1")
		with patch("frappe.get_installed_apps", return_value=WITHOUT_LOCAL_PAYMENTS):
			self.assertEqual(self.request("landlord1", invoice)["sent"], "reminder")
		self.assertEqual(requests_of(invoice), [])
		self.assertNotIn("href", self.emails()[0]["message"])
