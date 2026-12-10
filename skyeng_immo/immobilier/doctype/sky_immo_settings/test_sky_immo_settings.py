from unittest.mock import patch

import frappe
from frappe.tests import IntegrationTestCase
from propms.tests.utils import create_customer

from skyeng_immo.immobilier.doctype.sky_immo_settings.sky_immo_settings import (
	DIRECT_COLLECTION_ACCOUNT,
	LANDLORD_PAID_MODE,
	MODE_CUSTOMER,
	MODE_SKY,
	ONLINE_PAYMENT_MODE,
	create_direct_collection_account,
	create_payment_modes,
	get_operating_mode,
)

# These tests build their own records. ERPNext's generated ones reach Payment Gateway
# (payments app), and the settings must be testable on a site without it.
IGNORE_TEST_RECORD_DEPENDENCIES = [
	"Mode of Payment",
	"Company",
	"Account",
	"Customer",
	"Payment Gateway Account",
]

TEST_USERS = {
	"System Manager": "_test_immo_sysman@example.com",
	"Property Manager": "_test_immo_pm@example.com",
	"Landlord": "_test_immo_landlord@example.com",
	"Tenant": "_test_immo_tenant@example.com",
}

RENT_PAYMENT_FIELDS = (
	"allow_landlord_mark_paid",
	"landlord_paid_mode",
	"online_payment_mode",
	"direct_collection_accounts",
	"landlord_gateways",
)

# Two companies with their own chart of accounts, as on a site that already does accounting.
COMPANY_A = ("_Test Immo Company A", "_TIA")
COMPANY_B = ("_Test Immo Company B", "_TIB")


def make_user(email: str, roles: list[str]) -> str:
	if not frappe.db.exists("User", email):
		frappe.get_doc(
			{"doctype": "User", "email": email, "first_name": "_Test", "send_welcome_email": 0}
		).insert(ignore_permissions=True)
	user = frappe.get_doc("User", email)
	user.set("roles", [])
	user.add_roles(*roles)
	return email


def make_company(name: str, abbr: str) -> str:
	if not frappe.db.exists("Company", name):
		frappe.get_doc(
			{
				"doctype": "Company",
				"company_name": name,
				"abbr": abbr,
				"default_currency": "XAF",
				"country": "Cameroon",
				"chart_of_accounts": "Standard",
			}
		).insert()
	return name


def make_account(company: str, account_name: str, account_type: str, currency: str = "XAF") -> str:
	return (
		frappe.get_doc(
			{
				"doctype": "Account",
				"account_name": account_name,
				"company": company,
				"parent_account": cash_group(company),
				"account_type": account_type,
				"account_currency": currency,
			}
		)
		.insert()
		.name
	)


def cash_group(company: str) -> str:
	"""The group holding the company's default cash account."""
	cash = frappe.db.get_value("Company", company, "default_cash_account")
	return frappe.db.get_value("Account", cash, "parent_account")


def snapshot(doctype: str) -> dict[str, str]:
	return dict(frappe.get_all(doctype, fields=["name", "modified"], as_list=True))


def save_settings(**values) -> None:
	settings = frappe.get_single("Sky Immo Settings")
	settings.update(values)
	settings.save()


class TestSkyImmoSettings(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.company_a = make_company(*COMPANY_A)
		cls.company_b = make_company(*COMPANY_B)

	def setUp(self):
		# Each test starts from the companies above, whatever an earlier test created or changed.
		frappe.db.savepoint("sky_immo_settings_test")
		self.addCleanup(self.restore)

	def restore(self):
		frappe.set_user("Administrator")
		frappe.db.rollback(save_point="sky_immo_settings_test")
		for company in (self.company_a, self.company_b):
			frappe.clear_document_cache("Company", company)

	def test_operating_mode_offers_exactly_the_two_modes(self):
		field = frappe.get_meta("Sky Immo Settings").get_field("operating_mode")
		self.assertEqual(field.fieldtype, "Select")
		self.assertEqual(field.options.split("\n"), [MODE_SKY, MODE_CUSTOMER])

	def test_operating_mode_round_trips(self):
		settings = frappe.get_single("Sky Immo Settings")
		settings.operating_mode = MODE_CUSTOMER
		settings.save(ignore_permissions=True)
		self.assertEqual(get_operating_mode(), MODE_CUSTOMER)

	def test_only_system_and_property_managers_can_open_and_edit(self):
		for role, email in TEST_USERS.items():
			make_user(email, [role])
			allowed = role in ("System Manager", "Property Manager")
			for ptype in ("read", "write"):
				with self.subTest(role=role, ptype=ptype):
					self.assertEqual(
						bool(frappe.has_permission("Sky Immo Settings", ptype, user=email)), allowed
					)

	def test_rent_payment_fields(self):
		meta = frappe.get_meta("Sky Immo Settings")
		self.assertEqual(meta.get_field("allow_landlord_mark_paid").fieldtype, "Check")
		self.assertEqual(meta.get_field("allow_landlord_mark_paid").default, "0")
		for fieldname in ("landlord_paid_mode", "online_payment_mode"):
			self.assertEqual(meta.get_field(fieldname).options, "Mode of Payment")
		self.assertEqual(meta.get_field("direct_collection_accounts").options, "Sky Immo Company Account")
		self.assertEqual(meta.get_field("landlord_gateways").options, "Sky Immo Landlord Gateway")
		help_text = (
			frappe.get_meta("Sky Immo Landlord Gateway").get_field("payment_gateway_account").description
		)
		self.assertIn("withdraw", help_text)

	def test_only_system_manager_reads_and_edits_rent_payment(self):
		for role, email in TEST_USERS.items():
			make_user(email, [role])
			frappe.set_user(email)
			settings = frappe.get_single("Sky Immo Settings")
			for fieldname in RENT_PAYMENT_FIELDS:
				for ptype in ("read", "write"):
					with self.subTest(role=role, field=fieldname, ptype=ptype):
						self.assertEqual(
							settings.has_permlevel_access_to(fieldname, permission_type=ptype),
							role == "System Manager",
						)
			frappe.set_user("Administrator")

	def test_property_manager_save_keeps_rent_payment_values(self):
		save_settings(allow_landlord_mark_paid=1)
		frappe.set_user(make_user(TEST_USERS["Property Manager"], ["Property Manager"]))
		settings = frappe.get_single("Sky Immo Settings")
		settings.allow_landlord_mark_paid = 0
		settings.operating_mode = MODE_CUSTOMER
		settings.save()
		self.assertEqual(frappe.db.get_single_value("Sky Immo Settings", "allow_landlord_mark_paid"), 1)
		self.assertEqual(get_operating_mode(), MODE_CUSTOMER)

	def test_actions_are_refused_to_other_roles(self):
		frappe.set_user(make_user(TEST_USERS["Property Manager"], ["Property Manager"]))
		with self.assertRaises(frappe.PermissionError):
			create_direct_collection_account(self.company_a, cash_group(self.company_a))
		with self.assertRaises(frappe.PermissionError):
			create_payment_modes()

	def test_create_account_leaves_existing_accounts_untouched(self):
		before = snapshot("Account")
		account = create_direct_collection_account(self.company_a, cash_group(self.company_a))

		self.assertEqual(account, f"{DIRECT_COLLECTION_ACCOUNT} - {COMPANY_A[1]}")
		details = frappe.db.get_value(
			"Account", account, ["account_type", "is_group", "parent_account"], as_dict=True
		)
		self.assertEqual((details.account_type, details.is_group), ("Cash", 0))
		self.assertEqual(details.parent_account, cash_group(self.company_a))
		after = snapshot("Account")
		after.pop(account)
		self.assertEqual(after, before)

	def test_existing_account_is_reused_unchanged(self):
		account = create_direct_collection_account(self.company_a, cash_group(self.company_a))
		modified = frappe.db.get_value("Account", account, "modified")
		self.assertEqual(
			create_direct_collection_account(self.company_a, cash_group(self.company_a)), account
		)
		self.assertEqual(frappe.db.get_value("Account", account, "modified"), modified)

	def test_creation_refused_when_it_would_hide_the_only_cash_account(self):
		parent = cash_group(self.company_b)
		frappe.db.set_value("Company", self.company_b, "default_cash_account", None)
		cash_accounts = {"company": self.company_b, "account_type": "Cash", "is_group": 0}
		self.assertEqual(frappe.db.count("Account", cash_accounts), 1)

		with self.assertRaisesRegex(frappe.ValidationError, "selecting it automatically"):
			create_direct_collection_account(self.company_b, parent)
		self.assertEqual(frappe.db.count("Account", cash_accounts), 1)

	def test_creation_refused_for_a_parent_company(self):
		# Only parent_company is read by the check, so the nested set is left as it is.
		frappe.db.set_value("Company", self.company_b, "parent_company", self.company_a)
		with self.assertRaisesRegex(frappe.ValidationError, "subsidiaries"):
			create_direct_collection_account(self.company_a, cash_group(self.company_a))

	def test_creation_refused_under_a_group_outside_assets(self):
		income = frappe.db.get_value(
			"Account", {"company": self.company_a, "root_type": "Income", "is_group": 1}
		)
		with self.assertRaisesRegex(frappe.ValidationError, "Asset group"):
			create_direct_collection_account(self.company_a, income)
		self.assertFalse(
			frappe.db.exists(
				"Account", {"company": self.company_a, "account_name": DIRECT_COLLECTION_ACCOUNT}
			)
		)

	def test_two_companies_have_their_own_account(self):
		accounts = {
			company: create_direct_collection_account(company, cash_group(company))
			for company in (self.company_a, self.company_b)
		}
		save_settings(direct_collection_accounts=[{"company": c, "account": a} for c, a in accounts.items()])
		saved = frappe.get_single("Sky Immo Settings").direct_collection_accounts
		self.assertEqual({r.company: r.account for r in saved}, accounts)
		self.assertEqual(len(set(accounts.values())), 2)

	def test_row_needs_a_cash_or_bank_ledger_of_its_company(self):
		receivable = frappe.db.get_value(
			"Account", {"company": self.company_a, "account_type": "Receivable", "is_group": 0}
		)
		disabled = make_account(self.company_a, "_Test Immo Disabled", "Cash")
		frappe.db.set_value("Account", disabled, "disabled", 1)
		wrong = {
			"group": cash_group(self.company_a),
			"disabled": disabled,
			"receivable": receivable,
			"other company": frappe.db.get_value("Company", self.company_b, "default_cash_account"),
		}
		for case, account in wrong.items():
			with self.subTest(case=case), self.assertRaises(frappe.ValidationError):
				save_settings(direct_collection_accounts=[{"company": self.company_a, "account": account}])

		bank = make_account(self.company_a, "_Test Immo Bank", "Bank")
		save_settings(direct_collection_accounts=[{"company": self.company_a, "account": bank}])

	def test_company_listed_once(self):
		row = {"company": self.company_a}
		with self.assertRaisesRegex(frappe.ValidationError, "more than once"):
			save_settings(direct_collection_accounts=[row, row])

	def test_create_modes_is_idempotent_and_leaves_other_modes_untouched(self):
		accounts = self.set_direct_accounts()
		others = {k: v for k, v in snapshot("Mode of Payment").items() if k not in self.mode_names()}

		create_payment_modes()
		first = self.mode_lines()
		create_payment_modes()

		self.assertEqual(self.mode_lines(), first)
		for name in self.mode_names():
			self.assertEqual(first[name], accounts)
			self.assertEqual(frappe.db.get_value("Mode of Payment", name, "type"), "General")
		settings = frappe.get_single("Sky Immo Settings")
		self.assertEqual(
			(settings.landlord_paid_mode, settings.online_payment_mode),
			(LANDLORD_PAID_MODE, ONLINE_PAYMENT_MODE),
		)
		after = {k: v for k, v in snapshot("Mode of Payment").items() if k not in self.mode_names()}
		self.assertEqual(after, others)

	def test_existing_mode_only_gains_missing_lines(self):
		accounts = self.set_direct_accounts()
		mode = self.make_mode(LANDLORD_PAID_MODE, self.company_a, accounts[self.company_a])

		create_payment_modes()

		self.assertEqual(self.mode_lines()[LANDLORD_PAID_MODE], accounts)
		self.assertEqual(frappe.db.get_value("Mode of Payment", mode, "type"), "Cash")

	def test_conflicting_line_stops_the_action_and_changes_nothing(self):
		self.set_direct_accounts()
		other_cash = frappe.db.get_value("Company", self.company_a, "default_cash_account")
		self.make_mode(LANDLORD_PAID_MODE, self.company_a, other_cash)
		before = snapshot("Mode of Payment")
		lines = self.mode_lines()

		with self.assertRaisesRegex(frappe.ValidationError, "Nothing was changed"):
			create_payment_modes()
		self.assertEqual(snapshot("Mode of Payment"), before)
		self.assertEqual(self.mode_lines(), lines)

	def test_landlord_row_rules(self):
		if not frappe.db.exists("DocType", "Payment Gateway"):
			self.skipTest("the payments app is not installed")
		accounts = self.set_direct_accounts(companies=(self.company_a,))
		direct = accounts[self.company_a]
		landlord = create_customer("_Test Immo Gateway Landlord")
		eur = make_account(self.company_a, "_Test Immo EUR", "Cash", currency="EUR")
		gateways = {
			"valid": make_gateway_account("Valid", self.company_a, direct),
			"company without direct-collection account": make_gateway_account(
				"Company",
				self.company_b,
				frappe.db.get_value("Company", self.company_b, "default_cash_account"),
			),
			"not XAF": make_gateway_account("Currency", self.company_a, eur, currency="EUR"),
			"other payment account": make_gateway_account(
				"Account",
				self.company_a,
				frappe.db.get_value("Company", self.company_a, "default_cash_account"),
			),
		}
		failures = {
			"company without direct-collection account": "no direct-collection account",
			"not XAF": "currency must be XAF",
			"other payment account": "must be the direct-collection account",
		}
		for case, message in failures.items():
			with self.subTest(case=case), self.assertRaisesRegex(frappe.ValidationError, message):
				save_settings(
					landlord_gateways=[{"landlord": landlord, "payment_gateway_account": gateways[case]}]
				)

		# Two landlords of one company, each with a gateway paying into its direct-collection account.
		second = create_customer("_Test Immo Gateway Landlord 2")
		row = {"landlord": landlord, "payment_gateway_account": gateways["valid"]}
		other = {
			"landlord": second,
			"payment_gateway_account": make_gateway_account("Valid 2", self.company_a, direct),
		}
		save_settings(landlord_gateways=[row, other])
		saved = frappe.get_single("Sky Immo Settings").landlord_gateways
		self.assertEqual({r.landlord for r in saved}, {landlord, second})
		with self.assertRaisesRegex(frappe.ValidationError, "more than once"):
			save_settings(landlord_gateways=[row, row])

	def test_settings_work_without_local_payments(self):
		accounts = self.set_direct_accounts()
		with patch("frappe.get_installed_apps", return_value=["frappe", "erpnext", "propms", "skyeng_immo"]):
			settings = frappe.get_single("Sky Immo Settings")
			settings.run_method("onload")
			self.assertFalse(settings.get_onload().has_local_payments)
			settings.allow_landlord_mark_paid = 1
			settings.save()
			create_payment_modes()
		self.assertEqual(self.mode_lines()[ONLINE_PAYMENT_MODE], accounts)

	def test_install_and_migrate_create_and_change_no_accounting_record(self):
		from skyeng_immo.install import after_install, after_migrate

		doctypes = ("Account", "Mode of Payment", "Payment Gateway Account")
		before = {doctype: snapshot(doctype) for doctype in doctypes}
		after_install()
		after_migrate()
		after_migrate()
		self.assertEqual({doctype: snapshot(doctype) for doctype in doctypes}, before)

	def set_direct_accounts(self, companies: tuple[str, ...] | None = None) -> dict[str, str]:
		accounts = {
			company: create_direct_collection_account(company, cash_group(company))
			for company in companies or (self.company_a, self.company_b)
		}
		save_settings(direct_collection_accounts=[{"company": c, "account": a} for c, a in accounts.items()])
		return accounts

	@staticmethod
	def mode_names() -> tuple[str, str]:
		return (LANDLORD_PAID_MODE, ONLINE_PAYMENT_MODE)

	def mode_lines(self) -> dict[str, dict[str, str]]:
		return {
			name: dict(
				frappe.get_all(
					"Mode of Payment Account",
					filters={"parent": name, "parenttype": "Mode of Payment"},
					fields=["company", "default_account"],
					as_list=True,
				)
			)
			for name in self.mode_names()
		}

	@staticmethod
	def make_mode(name: str, company: str, account: str) -> str:
		"""A mode the site already had, with its own type and a line for `company`."""
		if frappe.db.exists("Mode of Payment", name):
			frappe.delete_doc("Mode of Payment", name)
		return (
			frappe.get_doc(
				{
					"doctype": "Mode of Payment",
					"mode_of_payment": name,
					"type": "Cash",
					"accounts": [{"company": company, "default_account": account}],
				}
			)
			.insert()
			.name
		)


def make_gateway_account(label: str, company: str, payment_account: str, currency: str = "XAF") -> str:
	# One gateway per account: ERPNext names a PGA "<gateway> - <currency> - <company abbr>".
	gateway = f"_Test Immo Gateway {label}"
	if not frappe.db.exists("Payment Gateway", gateway):
		frappe.get_doc({"doctype": "Payment Gateway", "gateway": gateway}).insert()
	# PGA names itself from `currency` before validate copies it from the account.
	return (
		frappe.get_doc(
			{
				"doctype": "Payment Gateway Account",
				"payment_gateway": gateway,
				"company": company,
				"payment_account": payment_account,
				"currency": currency,
			}
		)
		.insert()
		.name
	)
