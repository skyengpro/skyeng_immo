import frappe
from frappe import _
from frappe.model.document import Document

MODE_SKY = "Sky owns an instance"
MODE_CUSTOMER = "A customer owns an instance"

# Record names, stored as written, so they never go through _().
DIRECT_COLLECTION_ACCOUNT = "Rent collected by landlord"
LANDLORD_PAID_MODE = "Payment outside the app"
ONLINE_PAYMENT_MODE = "Payment through a gateway"
GATEWAY_CURRENCY = "XAF"


class SkyImmoSettings(Document):
	def onload(self):
		self.set_onload("has_local_payments", "local_payments" in frappe.get_installed_apps())

	def validate(self):
		self.validate_direct_collection_accounts()
		self.validate_landlord_gateways()
		self.validate_landlord_rent_item()

	def on_update(self):
		# Frappe caches each user's landing page, which depends on the mode.
		frappe.cache.delete_key("home_page")

	def validate_landlord_rent_item(self):
		if not self.allow_landlord_tenants:
			return
		if not self.landlord_rent_item:
			frappe.throw(_("Choose the rent item for leases created by landlords."))
		if not frappe.db.get_value("Item", self.landlord_rent_item, "sky_immo_is_rent"):
			frappe.throw(
				_('Item {0} is not a rent item: tick "Rent item (Sky Immo)" on it first.').format(
					frappe.bold(self.landlord_rent_item)
				)
			)

	def validate_direct_collection_accounts(self):
		seen = set()
		for row in self.direct_collection_accounts:
			if row.company in seen:
				frappe.throw(
					_("Row {0}: company {1} is listed more than once.").format(
						row.idx, frappe.bold(row.company)
					)
				)
			seen.add(row.company)
			if row.account:
				validate_direct_collection_account(row.account, row.company, row.idx)

	def validate_landlord_gateways(self):
		account_by_company = {r.company: r.account for r in self.direct_collection_accounts if r.account}
		seen = set()
		for row in self.landlord_gateways:
			if row.landlord in seen:
				frappe.throw(
					_("Row {0}: landlord {1} is listed more than once.").format(
						row.idx, frappe.bold(row.landlord)
					)
				)
			seen.add(row.landlord)

			gateway = frappe.db.get_value(
				"Payment Gateway Account",
				row.payment_gateway_account,
				["company", "currency", "payment_account"],
				as_dict=True,
			)
			if not gateway:
				# Only after a concurrent delete: Document._validate_links ran before validate.
				continue
			direct_account = account_by_company.get(gateway.company)
			if not direct_account:
				frappe.throw(
					_("Row {0}: company {1} of the gateway has no direct-collection account.").format(
						row.idx, frappe.bold(gateway.company)
					)
				)
			if gateway.currency != GATEWAY_CURRENCY:
				frappe.throw(
					_("Row {0}: the gateway currency must be {1}, not {2}.").format(
						row.idx, GATEWAY_CURRENCY, gateway.currency
					)
				)
			if gateway.payment_account != direct_account:
				frappe.throw(
					_(
						"Row {0}: the gateway payment account must be the direct-collection account {1}."
					).format(row.idx, frappe.bold(direct_account))
				)


def get_operating_mode() -> str:
	return frappe.db.get_single_value("Sky Immo Settings", "operating_mode") or MODE_SKY


def validate_direct_collection_account(account: str, company: str, idx: int) -> None:
	details = frappe.db.get_value(
		"Account", account, ["company", "is_group", "account_type", "disabled"], as_dict=True
	)
	if (
		not details
		or details.company != company
		or details.is_group
		or details.disabled
		or details.account_type not in ("Cash", "Bank")
	):
		frappe.throw(
			_("Row {0}: account {1} must be an enabled Cash or Bank ledger account of company {2}.").format(
				idx, frappe.bold(account), frappe.bold(company)
			)
		)


@frappe.whitelist(methods=["POST"])
def create_direct_collection_account(company: str, parent_account: str) -> str:
	"""Return the company's direct-collection account, creating it under `parent_account` if missing.

	An existing account with that name is returned unchanged.
	"""
	frappe.only_for("System Manager")

	existing = frappe.db.get_value("Account", {"company": company, "account_name": DIRECT_COLLECTION_ACCOUNT})
	if existing:
		return existing

	# ERPNext copies a parent company's new account into every subsidiary (Account.validate).
	if frappe.db.exists("Company", {"parent_company": company}):
		frappe.throw(
			_("Company {0} has subsidiaries: creating the account would add it to each of them.").format(
				frappe.bold(company)
			)
		)

	# The account inherits its parent's root type (Account.set_root_and_report_type), and cash is an Asset.
	parent = frappe.db.get_value(
		"Account", parent_account, ["company", "is_group", "root_type"], as_dict=True
	)
	if not parent or parent.company != company or not parent.is_group or parent.root_type != "Asset":
		frappe.throw(
			_("Parent account {0} must be an Asset group account of company {1}.").format(
				frappe.bold(parent_account), frappe.bold(company)
			)
		)

	# Without a default cash account, ERPNext picks the only Cash ledger account
	# (get_default_bank_cash_account); a second one would stop that.
	if not frappe.get_cached_value("Company", company, "default_cash_account") and (
		frappe.db.count("Account", {"company": company, "account_type": "Cash", "is_group": 0}) == 1
	):
		frappe.throw(
			_(
				"Company {0} has a single Cash account and no default cash account. A second Cash account "
				"would stop ERPNext from selecting it automatically. Set a default cash account on the "
				"company, or pick an existing account in this row."
			).format(frappe.bold(company))
		)

	# System Manager holds no DocPerm on Account; the role was checked above.
	account = frappe.get_doc(
		{
			"doctype": "Account",
			"account_name": DIRECT_COLLECTION_ACCOUNT,
			"company": company,
			"parent_account": parent_account,
			"account_type": "Cash",
			"is_group": 0,
		}
	).insert(ignore_permissions=True)
	return account.name


@frappe.whitelist(methods=["POST"])
def create_payment_modes() -> dict[str, str]:
	"""Create or reuse the two rent modes of payment and link them to each direct-collection account.

	A mode only gains a line for a company it has none for. A line with another account stops the
	whole action before anything is written.
	"""
	frappe.only_for("System Manager")

	settings = frappe.get_single("Sky Immo Settings")
	account_by_company = {r.company: r.account for r in settings.direct_collection_accounts if r.account}

	modes = []
	for name in (LANDLORD_PAID_MODE, ONLINE_PAYMENT_MODE):
		if frappe.db.exists("Mode of Payment", name):
			mode = frappe.get_doc("Mode of Payment", name)
		else:
			mode = frappe.get_doc({"doctype": "Mode of Payment", "mode_of_payment": name, "type": "General"})
		modes.append(mode)

	for mode in modes:
		for line in mode.accounts:
			expected = account_by_company.get(line.company)
			if expected and line.default_account != expected:
				frappe.throw(
					_(
						"Mode of payment {0} already books company {1} to {2}, not {3}. Nothing was changed."
					).format(
						frappe.bold(mode.name),
						line.company,
						frappe.bold(line.default_account),
						frappe.bold(expected),
					)
				)

	# System Manager holds no DocPerm on Mode of Payment; the role was checked above.
	for mode in modes:
		linked = {line.company for line in mode.accounts}
		missing = [c for c in account_by_company if c not in linked]
		for company in missing:
			mode.append("accounts", {"company": company, "default_account": account_by_company[company]})
		if mode.is_new():
			mode.insert(ignore_permissions=True)
		elif missing:
			mode.save(ignore_permissions=True)

	if not settings.landlord_paid_mode or not settings.online_payment_mode:
		settings.landlord_paid_mode = settings.landlord_paid_mode or LANDLORD_PAID_MODE
		settings.online_payment_mode = settings.online_payment_mode or ONLINE_PAYMENT_MODE
		settings.save()

	return {
		"landlord_paid_mode": settings.landlord_paid_mode,
		"online_payment_mode": settings.online_payment_mode,
	}
