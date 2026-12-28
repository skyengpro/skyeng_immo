# skyeng_immo

Frappe app that gives landlords and tenants their own interface on top of ERPNext and PropMS. PropMS
and the desk stay the back office: staff manage landlords, properties, leases, tenants, accounts and
payments there. This app adds the **landlord and tenant app** (epic EP-01), served from the same
site. Targets Frappe v16 (frappe, erpnext and propms on `version-16`). ERPNext and PropMS are
required (`required_apps` in `hooks.py`). Earlier versions are out of scope.

## Source of truth

When sources disagree, follow this order:

1. Design docs in `doc/` and ADRs once they exist:
   - `doc/app-usage-flows-immo.md`: roles, onboarding, invoicing, maintenance, per-role flows.
   - `doc/screens-immo-mode-a.mermaid` / `.pdf` and `doc/screens-immo-mode-b.mermaid` / `.pdf`:
     the screens to build, per mode.
   - `doc/ADR: rents payement in Sky immo.md`: rent payment (landlord confirmation, online
     payment through `local_payments`), delivered in four tickets.
2. Installed source of frappe, erpnext, propms (see "Method")
3. Community skills `.claude/skills/frappe-*` (generic, not written for this app)
4. Your own recollection

If a task would contradict a documented decision, stop and say so; never deviate silently.
If the docs are silent on a point, ask instead of guessing.

## What we are building

One app serves every role. The signed-in person's role decides the home screen and the data shown.

| Role | Sees | Can do in the app |
| --- | --- | --- |
| Landlord | Properties they own (`unit_owner`), their units, tenants, leases, invoices | Approve or reject maintenance requests, request payment of a due invoice, mark it as paid (when the setting allows), register a tenant on a free unit and edit, end or cancel the leases of their properties (when the setting allows) |
| Tenant | Units on their leases (possibly several), leases, invoices, receipts | Create a maintenance request, mark it completed, pay a due invoice online (when its landlord has a gateway) |
| Property Manager (mode B only) | Every property on the site, grouped by landlord | Same screens as the landlord, over the whole site |

Screens, for both modes: Home, My properties, Property, Tenants and Tenant (landlord side),
Invoices and receipts (tenant side), Maintenance, Account (language). Landlord and tenant screens are
identical in both modes.

Two operating modes, same code:

- **Mode A**: Sky owns the instance. One company (Sky's), every landlord on the same site, no
  Property Manager in the app. Landlords never see each other's properties.
- **Mode B**: a customer owns the instance. Third-party landlords are optional. The customer's own
  properties have the customer's own Customer as owner. Only a user linked to the owner (a portal
  user of that Customer) approves or rejects maintenance, so a Property Manager decides on the
  customer's own properties by being a portal user of the customer's Customer.

The owner is always set on every property, even when it is the customer's own company, so visibility
rules are the same in both modes.

## Scope: what the app does NOT do

- No payment recording by staff from the app: staff record payments in the desk (cash, transfer,
  MoMo outside the app). The app settles a rent invoice three ways only (rent payment ADR): the
  landlord's "Mark as paid" (ticket 2, `sky_immo/rent_payment.py`), the landlord's "Request payment"
  (ticket 3, `sky_immo/request_payment.py`), which emails a local_payments link when the landlord has a
  gateway, and the tenant's "Pay" (ticket 4, `sky_immo/tenant_payment.py`), which opens the
  local_payments payment page. The checkout page does not lead back to the app after paying.
- No third-party payer: the tenant of the lease (`lease_customer`) is taken to be the payer and gets
  the receipt.
- No creation or editing of landlords, properties or accounts in the app: only SkyEngPro staff
  enroll landlords, from the desk ("Invite to Sky-immo"). Public sign-up stays off.
- Tenants and leases: staff manage them in the desk. When "Allow landlords to register tenants and
  manage leases" is on in Sky Immo Settings, the owner of a property also registers a tenant on a
  free unit (Customer, Lease, PropMS schedule, Tenant account, invitation; never another role) and
  edits, ends or cancels the leases of their properties (`doc/plan-landlord-registers-tenants.md`).
  Invoices still come from PropMS's daily job.
- Writes: maintenance (tenant creates and completes, landlord approves or rejects), the
  landlord's "Mark as paid", "Request payment", "Add a tenant" and lease changes, the tenant's "Pay".
  Statuses: `Awaiting approval` -> `In progress` or `Rejected` -> `Completed`. The work itself is
  organised outside the app.

## Layout

- `skyeng_immo/`: the Frappe app (`hooks.py`, `install.py`, `modules.txt`, `patches/`).
- `doc/`: functional docs and screens. Behaviour change => update the matching doc in the same PR.
- Module `Immobilier`: doctypes `Occupant`, `Visitor Log`, `Vehicle`, `Parking Space`
  (`skyeng_immo/immobilier/doctype/`).
- `install.py`: roles (`Gardien`, `Property Manager`, `Technicien`), Asset custom fields, and
  PropMS's Lease Status / Property Status records (its seeding patches, skipped by a fresh install),
  run on `after_install` and `after_migrate`. Must stay idempotent. `before_uninstall` drops the
  Asset custom fields.
- `fixtures/`: roles `Landlord` and `Tenant` (`desk_access = 0`, restored on every migrate), the print
  formats `Sky Immo Rent Invoice` and `Sky Immo Receipt` (their Jinja is in `templates/print_formats/`,
  their data in `sky_immo/print_context.py`, exposed through `hooks.jinja`; tables only, for wkhtmltopdf), then
  Number Cards, Dashboard Charts, Reports, Workspace, Workspace Sidebar, Desktop Icon of the
  `Immobilier` dashboard. Order in `hooks.fixtures` matters (cards/charts before workspace).
- Access: `access.py` holds `get_scope(user)`, the one computation of what a user may see (owner
  inherited along `parent_property`, leases, invoices, maintenance requests). Every endpoint in
  `api.py` and in `sky_immo/api.py` (the app screens) starts from it; landlord screens use
  `owner_side`, tenant screens `tenant_side`. Never add a second scope computation.
  `sky_immo/maintenance.py` holds the approve, reject and complete decisions.
  `sky_immo/rent_payment.py` holds "Mark as paid"; it builds the Payment Entry as Administrator
  (`user_context.as_administrator`) after the scope check, because ERPNext's `get_payment_entry`
  checks doctype permissions with no flag to skip them.
  `sky_immo/request_payment.py` holds "Request payment" (one per invoice per day, kept in
  `Sales Invoice.sky_immo_payment_requested_on`). `sky_immo/online_payment.py` holds what both
  online-payment tickets share: the landlord's gateway (`usable_gateway` for "Pay": enabled, with the
  online mode set), the "payment underway" check, and the Payment Request with its link
  (`payment_request_for`), created as Administrator after the scope check. `sky_immo/tenant_payment.py`
  holds "Pay"; settlement is local_payments' own flow (`on_payment_authorized`, then `set_as_paid`),
  with no Sky Immo hook. Receipts go to the lease's tenant (`notifications.send_payment_emails`).
  `sky_immo/landlord_leases.py` holds "Add a tenant" and the lease changes; it writes as Administrator
  after the scope and owner checks, and only allowlisted fields.
  `invitation.py` backs the "Invite to Sky-immo" button
  (`public/js/customer.js`). `navigation.py` holds the apps tile, the landing page and the default app.
  `sky_immo/validation.py` holds the desk data rules (owner, single customer, company currency on a
  lease); `public/js/lease.js` the Lease form defaults (rent and deposit from the property) and the
  "Generate this lease's pending invoices" action, served by `sky_immo/lease_invoicing.py` (one lease,
  on top of PropMS's own billing).
- `Sky Immo Settings` (Single, module `Immobilier`): operating mode of the site (System Manager and
  Property Manager), and the rent payment settings at permlevel 1 (System Manager only): landlord
  confirmation switch, the two modes of payment, one direct-collection account per company
  (`Sky Immo Company Account`), one Payment Gateway Account per landlord (`Sky Immo Landlord Gateway`,
  hidden without `local_payments`). Its "Create account" and "Create modes" actions create accounting
  records only on an administrator's click. An existing account is never changed; an existing mode
  only gains a line for a company it has none for. Install and migrate create none. Also at
  permlevel 1: the switch letting landlords register tenants and manage leases, and the rent item of
  those leases.
- Landlord and tenant app: Vue 3 + frappe-ui + Vite in `frontend/`, served at `/sky-immo` by
  `www/sky_immo.py` through `website_route_rules`. `bench build` builds it into
  `skyeng_immo/public/frontend/` and `skyeng_immo/www/sky_immo.html` (both gitignored).
- Translations: `skyeng_immo/locale/fr.po` (Frappe gettext), loaded by the frontend from
  `skyeng_immo.api.get_translations`.
- `scripts/check_packaging.py`: CI guard for invariant 2 (no framework package as pip dependency).

## Invariants (never break)

1. PropMS is never modified. This app extends it (reads `Property` / `Lease`), it does not patch it.
2. `frappe`, `erpnext`, `propms` are never pip dependencies in `pyproject.toml`: uv would resolve the
   framework and the Press build dies with exit 167. `[tool.bench.frappe-dependencies]` is fine.
3. Data visibility is enforced **on the server**, by role and ownership (landlord: `unit_owner`;
   tenant: own leases). Hiding something in the UI is never the access control. A landlord must never
   read another landlord's data, a tenant must never read another tenant's.
4. API endpoints check permissions explicitly. No `allow_guest`, no `ignore_permissions` to make a
   screen work; fix the permission model instead.
   Known exceptions, each after an explicit scope and owner check: "Mark as paid" and the online
   payment (ERPNext checks permissions with no flag to skip them), and the landlord's tenants and
   leases (`landlord_leases.py`: DocPerms on Lease would expose every field through /api/resource,
   the endpoints write allowlisted fields only).
5. Fixtures are explicit allowlists by name. Never a broad filter (e.g. `is_public = 1`): it would
   make this app own and overwrite ERPNext's built-in records on every migrate.
6. A fresh install yields a working app: roles, custom fields and config ship in code or fixtures,
   never as hand-configured site data. `install.py` hooks must stay idempotent.
7. Personal data (identity, ID documents, names, phone numbers, amounts tied to a person) never in
   logs, fixtures, tests or commit messages. Tests use obviously fake data.

## Frappe rules

- No `frappe.db.commit()` in controllers or hooks.
- Deliverables are app code. No Server Scripts, no Client Scripts created in the desk.
- Code must work on v16. Check APIs in the installed v16 sources.

## Method

- **Don't reinvent.** Before adding a helper, doctype or field, search `frappe`, `erpnext`, `propms`
  for it. State what exists and the specific limit that blocks reuse. Installed sources are readable
  through `additionalDirectories` (`.claude/settings.json`).
- **Verify version-sensitive APIs in source, not in a skill or from memory.** Known case: the
  community skill `frappe-core-cache` teaches `frappe.lock()`, which does not exist in v16. Cite the
  file you checked.
- Check the role and field names the docs rely on (`Landlord`, `Tenant`, `unit_owner`) against the
  installed PropMS before building on them.

## Commands

```bash
bench --site <test-site> run-tests --app skyeng_immo  # needs a fresh site (erpnext, propms, this app)
pre-commit run --all-files                            # hygiene, ruff, gitleaks (staged)
python scripts/check_packaging.py                     # packaging guard
gitleaks git --config .gitleaks.toml --redact .       # full-history secret scan
cd frontend && yarn dev                               # frontend dev server (proxies to bench)
bench build --app skyeng_immo                         # frontend build + compile translations
bench generate-pot-file --app skyeng_immo             # refresh locale/main.pot, then update fr.po
```

Never run `bench migrate`, `restore`, `reinstall` or `drop-site` against a non-dev site.

## Conventions

Code, identifiers, comments, commit messages: English. New user-facing strings are written in
English and translated in `skyeng_immo/locale/fr.po`; the older French labels of the `Immobilier`
doctypes stay as they are.
PRs target `develop`.

## Done means

Site tests green (including a test that one landlord or tenant cannot read another's data), linters
green (pre-commit, packaging guard, gitleaks, semgrep, pip-audit), docs updated, and the invariants
above checked on the diff.
