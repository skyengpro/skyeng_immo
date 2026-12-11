"""A tenant pays a rent invoice online (IMMO-10), on a site shared by two landlords and two tenants.

Landlord 1 has a gateway, landlord 2 never does. The invoice of unit 1A (tenant 1's lease) is billed to
a third-party payer: the receipt still goes to tenant 1. The provider is a fake handed to local_payments'
own `reconcile()`, so settlement runs through local_payments and ERPNext exactly as on a live site.
"""

from decimal import Decimal
from unittest import skipUnless
from unittest.mock import patch

import frappe
from frappe.utils import flt

from skyeng_immo.immobilier.doctype.sky_immo_settings.test_sky_immo_settings import save_settings
from skyeng_immo.sky_immo import api
from skyeng_immo.sky_immo.notifications import send_payment_emails
from skyeng_immo.tests.test_mark_paid import PAYMENT_REQUEST, REFUSED, WITHOUT_LOCAL_PAYMENTS, payments_of
from skyeng_immo.tests.test_request_payment import SETTINGS_MODULE, RequestPaymentCase, requests_of
from skyeng_immo.tests.utils import COMPANY, make_invoice

UNDERWAY = "online payment is in progress"


class FakeProvider:
	"""Answers every status check with the same result."""

	def __init__(self, result):
		self.result = result

	def check_status(self, attempt_id, provider_data):
		return self.result


class TenantPayCase(RequestPaymentCase):
	def can_pay(self, user: str, invoice: str) -> bool:
		with self.set_user(self.site.users[user]):
			return api.get_invoice(invoice)["canPay"]

	def pay(self, user: str, invoice: str) -> str:
		with self.set_user(self.site.users[user]):
			return api.pay_invoice(invoice)["paymentUrl"]


class TestPayButtonWithoutGateway(TenantPayCase):
	def test_no_button_on_a_site_without_local_payments(self):
		invoice = self.invoice_of("landlord1")
		with patch("frappe.get_installed_apps", return_value=WITHOUT_LOCAL_PAYMENTS):
			self.assertFalse(self.can_pay("tenant1", invoice))
			with self.assertRaisesRegex(frappe.ValidationError, "Online payment is not available"):
				self.pay("tenant1", invoice)
		self.assertEqual(requests_of(invoice), [])

	def test_one_payment_for_two_tenants_gives_each_their_own_receipt_without_the_pdf(self):
		# Out of scope for payment, but must not leak: one payer settles the rent of both leases.
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		payer = self.site.customers["Payer"]
		first, second = make_invoice(self.site.lease_1a, payer), make_invoice(self.site.lease_2a, payer)
		pe = get_payment_entry("Sales Invoice", first)
		amount = frappe.db.get_value("Sales Invoice", second, "outstanding_amount")
		pe.append(
			"references",
			{
				"reference_doctype": "Sales Invoice",
				"reference_name": second,
				"total_amount": amount,
				"outstanding_amount": amount,
				"allocated_amount": amount,
			},
		)
		pe.paid_amount = pe.received_amount = pe.paid_amount + amount
		pe.reference_no = pe.reference_date = frappe.utils.today()
		pe.insert().submit()

		with patch("skyeng_immo.sky_immo.notifications.send") as send:
			send_payment_emails(pe.name)
		receipts = [c for c in send.call_args_list if c.args[0] == "Receipt"]
		self.assertEqual(
			sorted((c.args[1][0].name, c.args[2]("en")["invoices"]) for c in receipts),
			sorted([(self.site.users["tenant1"], first), (self.site.users["tenant2"], second)]),
		)
		self.assertEqual([c.kwargs["attach"] for c in receipts], [None, None])

	def test_a_landlord_cannot_use_pay(self):
		invoice = self.invoice_of("landlord1")
		with self.assertRaises(frappe.PermissionError):
			self.pay("landlord1", invoice)
		self.assertEqual(requests_of(invoice), [])


@skipUnless("local_payments" in frappe.get_installed_apps(), "local_payments is not installed")
class TestTenantPay(TenantPayCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		from local_payments.local_payments.doctype.mtn_momo_settings.test_mtn_momo_settings import (
			make_settings,
		)

		# Saved disabled, so ERPNext's payment_gateway_enabled hook adds no account of its own.
		settings = make_settings(gateway_name="_test_immo_pay", enabled=0, currency="INR")
		frappe.db.set_value(settings.doctype, settings.name, "enabled", 1)
		cls.gateway_settings = (settings.doctype, settings.name)
		cls.gateway_account = (
			frappe.get_doc(
				{
					"doctype": "Payment Gateway Account",
					"payment_gateway": settings.payment_gateway_name,
					"company": COMPANY,
					"payment_account": cls.account,
				}
			)
			.insert()
			.name
		)
		# The test company books in INR; the settings accept only XAF gateways otherwise.
		with patch(f"{SETTINGS_MODULE}.GATEWAY_CURRENCY", "INR"):
			save_settings(
				landlord_gateways=[
					{
						"landlord": cls.site.customers["Landlord 1"],
						"payment_gateway_account": cls.gateway_account,
					}
				]
			)

	def request_of(self, invoice: str) -> frappe._dict:
		[name] = requests_of(invoice)
		return frappe.get_doc("Payment Request", name)

	def start_attempt(self, invoice: str, status: str = "Pending") -> str:
		"""What local_payments' start_attempt records once the tenant has entered their number."""
		from local_payments.reconcile import save_state

		request = self.request_of(invoice).name
		session = frappe.get_doc("Local Payment", {"reference_docname": request, "status": "Open"})
		attempt_id = frappe.generate_hash(length=36)
		session.append("attempts", {"attempt_id": attempt_id, "status": status})
		save_state(session)
		return attempt_id

	def provider_says(self, invoice: str, attempt_id: str, status: str):
		from local_payments.lifecycle import ProviderResult
		from local_payments.reconcile import reconcile

		values = frappe.db.get_value(
			"Sales Invoice", invoice, ["outstanding_amount", "currency"], as_dict=True
		)
		result = ProviderResult(status, Decimal(str(values.outstanding_amount)), values.currency, "TX-TEST")
		# reconcile() commits between its steps (local_payments ARCHITECTURE D4); the test keeps one transaction.
		with patch.object(frappe.db, "commit"):
			reconcile(attempt_id, provider=FakeProvider(result))

	def assert_paid_online(self, invoice: str):
		self.assertEqual(flt(frappe.db.get_value("Sales Invoice", invoice, "outstanding_amount")), 0)
		for user in ("tenant1", "landlord1"):
			with self.subTest(user=user), self.set_user(self.site.users[user]):
				self.assertEqual([p["paidBy"] for p in api.get_invoice(invoice)["payments"]], ["online"])
				paid = {i["id"]: i for i in api.list_invoices("paid")}
				self.assertEqual([m["paidBy"] for m in paid[invoice]["paidWith"]], ["online"])

	def test_button_only_when_the_landlord_has_a_usable_gateway(self):
		own, landlord2 = self.invoice_of("landlord1"), self.invoice_of("landlord2")
		self.assertTrue(self.can_pay("tenant1", own))
		self.assertFalse(self.can_pay("tenant2", landlord2))
		self.assertFalse(self.can_pay("landlord1", own))

		frappe.db.set_value(*self.gateway_settings, "enabled", 0)
		self.assertFalse(self.can_pay("tenant1", own))
		frappe.db.set_value(*self.gateway_settings, "enabled", 1)
		with patch(f"{SETTINGS_MODULE}.GATEWAY_CURRENCY", "INR"):
			save_settings(online_payment_mode=None)
		self.assertFalse(self.can_pay("tenant1", own))

	def test_no_button_and_no_request_for_an_invoice_in_another_currency_than_the_gateway(self):
		# ERPNext would refuse the request (PaymentRequest.validate_currency): no button, a clear refusal.
		invoice = self.invoice_of("landlord1")
		frappe.db.set_value("Sales Invoice", invoice, "currency", "USD")
		self.assertFalse(self.can_pay("tenant1", invoice))
		with self.assertRaisesRegex(frappe.ValidationError, "Online payment is not available"):
			self.pay("tenant1", invoice)
		self.assertEqual(requests_of(invoice), [])

	def test_paid_or_cancelled_invoice_has_no_button(self):
		paid, cancelled = self.invoice_of("landlord1"), self.invoice_of("landlord1")
		self.mark("landlord1", paid)
		self.assertFalse(self.can_pay("tenant1", paid))
		with self.assertRaisesRegex(frappe.ValidationError, "not due"):
			self.pay("tenant1", paid)
		frappe.get_doc("Sales Invoice", cancelled).cancel()
		with self.assertRaises(REFUSED):
			self.pay("tenant1", cancelled)
		self.assertEqual(requests_of(cancelled), [])

	def test_pay_opens_the_checkout_for_the_whole_amount_without_email(self):
		invoice = self.invoice_of("landlord1")
		with patch(f"{PAYMENT_REQUEST}.PaymentRequest.send_email") as erpnext_email:
			url = self.pay("tenant1", invoice)

		self.assertIn("/local_payment_checkout?token=", url)
		request = self.request_of(invoice)
		self.assertEqual(request.payment_url, url)
		self.assertEqual(
			request.grand_total, frappe.db.get_value("Sales Invoice", invoice, "outstanding_amount")
		)
		self.assertEqual(request.payment_gateway_account, self.gateway_account)
		erpnext_email.assert_not_called()
		self.assertEqual(self.emails(), [])
		# "Pay" is not the landlord's request: their once-a-day limit is untouched.
		self.assertIsNone(frappe.db.get_value("Sales Invoice", invoice, "sky_immo_payment_requested_on"))

	def test_second_click_reuses_the_open_request(self):
		invoice = self.invoice_of("landlord1")
		url = self.pay("tenant1", invoice)
		request = self.request_of(invoice).name
		self.assertEqual(self.pay("tenant1", invoice), url)
		self.assertEqual(requests_of(invoice), [request])

	def test_request_with_another_amount_is_replaced(self):
		invoice = self.invoice_of("landlord1")
		self.pay("tenant1", invoice)
		old = self.request_of(invoice).name
		frappe.db.set_value("Payment Request", old, {"grand_total": 50, "outstanding_amount": 50})
		self.pay("tenant1", invoice)
		self.assertEqual(frappe.db.get_value("Payment Request", old, "docstatus"), 2)
		self.assertNotEqual(self.request_of(invoice).name, old)

	def test_no_new_attempt_while_one_is_underway(self):
		for status in ("Initiated", "Pending", "Unresolved"):
			with self.subTest(attempt=status):
				invoice = self.invoice_of("landlord1")
				self.pay("tenant1", invoice)
				request = self.request_of(invoice).name
				self.start_attempt(invoice, status)
				with self.assertRaisesRegex(frappe.ValidationError, UNDERWAY):
					self.pay("tenant1", invoice)
				self.assertEqual(requests_of(invoice), [request])

	def test_tenant_cannot_pay_another_tenants_invoice(self):
		own = {"tenant1": self.invoice_of("landlord1"), "tenant2": self.invoice_of("landlord2")}
		for tenant, other in (("tenant1", "tenant2"), ("tenant2", "tenant1")):
			with self.subTest(tenant=tenant):
				with self.assertRaises(REFUSED):
					self.pay(tenant, own[other])
				self.assertEqual(requests_of(own[other]), [])

	def test_confirmed_payment_settles_the_invoice_and_emails_both_parties(self):
		invoice = self.invoice_of("landlord1")
		self.pay("tenant1", invoice)
		self.provider_says(invoice, self.start_attempt(invoice), "Succeeded")

		self.assertEqual(self.request_of(invoice).status, "Paid")
		[name] = payments_of(invoice)
		pe = frappe.get_doc("Payment Entry", name)
		self.assertEqual(
			pe.mode_of_payment, frappe.db.get_single_value("Sky Immo Settings", "online_payment_mode")
		)
		self.assertEqual(pe.paid_to, self.account)
		self.assertFalse(pe.sky_immo_confirmed_by)
		self.assert_paid_online(invoice)

		with patch("skyeng_immo.sky_immo.notifications.send") as send:
			send_payment_emails(pe.name)
		sent = {c.args[0]: [r.name for r in c.args[1]] for c in send.call_args_list}
		# The receipt goes to the tenant of the lease, not to the payer the invoice is billed to.
		self.assertEqual(
			sent, {"Receipt": [self.site.users["tenant1"]], "Payment notice": [self.site.users["landlord1"]]}
		)

	def test_refused_payment_leaves_the_invoice_due_and_a_new_attempt_succeeds(self):
		invoice = self.invoice_of("landlord1")
		url = self.pay("tenant1", invoice)
		self.provider_says(invoice, self.start_attempt(invoice), "Failed")

		self.assertEqual(payments_of(invoice), [])
		self.assertTrue(self.can_pay("tenant1", invoice))
		self.assertEqual(self.pay("tenant1", invoice), url)

		self.provider_says(invoice, self.start_attempt(invoice), "Succeeded")
		self.assert_paid_online(invoice)

	def test_landlord_confirms_one_invoice_while_the_tenant_pays_another(self):
		confirmed, online = self.invoice_of("landlord1"), self.invoice_of("landlord1")
		self.pay("tenant1", online)
		attempt = self.start_attempt(online)

		self.assertEqual(self.mark("landlord1", confirmed)["status"], "paid")
		with self.assertRaisesRegex(frappe.ValidationError, UNDERWAY):
			self.mark("landlord1", online)
		self.assertEqual(payments_of(online), [])

		self.provider_says(online, attempt, "Succeeded")
		self.assert_paid_online(online)
		with self.set_user(self.site.users["landlord1"]):
			self.assertEqual([p["paidBy"] for p in api.get_invoice(confirmed)["payments"]], ["landlord"])
