# Plan: landlords register their tenants and manage their leases

Branch `restrict-customer-enrollment-to-skyengpro`. This plan guides the implementation and fixes
its scope. It is an update of the existing decisions (EP-01, `ADR Sky Immo.md`, usage flows): no new
ADR.

## Ticket

Keep control of customer enrollment at SkyEngPro for now:

1. Only SkyEngPro staff create and enroll landlords.
2. SkyEngPro configures and activates landlord accounts.
3. No public self-registration for landlords.
4. An enrolled landlord registers their own tenants from the app, without desk access.

Points 1 to 3 already hold (checked in the code, see "Enrollment" below). Point 4 is the work.

## Decisions taken with the product owner (2026-12-23)

| # | Decision |
| --- | --- |
| 1 | Update the existing docs; no new ADR. |
| 2 | A landlord may put one of their existing tenants on a lease of another of their properties. A person who is already a tenant of another landlord may be put on the lease too (by their email): a tenant sees every lease they are on. |
| 3 | The landlord edits a lease (end date, rent, frequency, deposit, notice period; start date only while nothing is invoiced), ends it, and cancels it when PropMS allows it. Never: property, tenant, company. |
| 4 | The rent item of those leases is set in Sky Immo Settings. One rent line per lease. |
| 5 | Creating a lease builds its invoice schedule only. PropMS's daily job creates the invoices. |
| 6 | A switch in Sky Immo Settings turns the feature on (off by default). |
| 7 | The landlord enters the notice period. |

## Enrollment (points 1 to 3): already true, now covered by tests

- The Landlord role is only given by `invitation.invite_customer` (`frappe.only_for(MANAGER_ROLES)`).
- Frappe v16 ships with sign-up disabled (`website_settings.json`, `disable_signup` default 1). Even
  when a site turns it on, `frappe.core.doctype.user.user.sign_up` gives the Portal Settings default
  role, never Landlord or Tenant.
- The new endpoint gives the **Tenant** role only, hard-coded; it takes no role argument.

## Who may do what

"Owner user" = a portal user of the property's effective owner (`maintenance.is_linked_to(user,
effective_owner(property))`), the rule of maintenance decisions and "Mark as paid". In mode B, a
Property Manager does it on the customer's own properties as a portal user of its Customer.
Every action needs the setting on, and is re-checked on the server; the UI only hides buttons.

## What is built

### Settings (Sky Immo Settings, permlevel 1, System Manager)

- `allow_landlord_tenants` (Check, default 0): "Allow landlords to register tenants and manage leases".
- `landlord_rent_item` (Link Item, only items with "Rent item (Sky Immo)"): mandatory when the switch is on.

### Custom field

- `Lease-sky_immo_created_by` (Link User, read only): the landlord who created the lease in the app.
  Fixture, by name.

### Server: `skyeng_immo/sky_immo/landlord_leases.py`, endpoints in `sky_immo/api.py`

| Endpoint | Does |
| --- | --- |
| `get_new_lease_form(property)` (GET) | Prefill from the property: rent, deposit, currency, frequency; the landlord's existing tenants (customers on leases of properties of the same owner). |
| `register_tenant(property, ...)` (POST, 30 calls and 10 new leases per account per hour) | Creates (or reuses) the tenant, the lease, its schedule, the user and the invitation, in one transaction. |
| `update_lease(lease, ...)` (POST) | Changes allowlisted fields, rebuilds the schedule (PropMS keeps invoiced rows). |
| `cancel_lease(lease)` (POST) | Only when nothing was invoiced: status `Not Materialized` (PropMS's own "aborted" status, hidden in the app), uninvoiced schedule rows removed. |

Ending a lease is `update_lease` with an earlier end date; PropMS's daily job then marks it Expired.

`register_tenant`, step by step:

1. Setting on, owner user, property is a unit (not a group), not "In Renovation". The Property row is
   locked (`for_update`) so two requests cannot both create a lease.
2. No lease on the unit in a status that blocks overlapping leases (PropMS
   `get_overlap_blocking_statuses`, `is_lease_period_overlapping`) over the new period. PropMS only
   checks this for active statuses, and the app shows a unit as available while its next lease has
   not started.
3. Dates: start today or later (a past start would make the daily job bill past periods), end after
   start, 10 years at most (PropMS inserts every schedule row in the request). Rent > 0, deposit >= 0,
   notice period a whole number of days from 0 to 365, frequency one of PropMS's.
4. The tenant:
   - an existing tenant of the landlord (a Customer on a lease of a property of the same owner), or
   - a new person: name, email (required: the invitation goes there), phone. If the email already
     belongs to someone, that person is reused, never changed:
     - a User: only a Website User (no desk access), enabled, portal user of at most one Customer.
       That Customer is reused, or a new one is made and linked.
     - else an enabled, non-internal Customer with that email, whose portal users are all Website
       Users.
     - anything else is refused with "Ask your property manager".
   - never the owner of the property itself.
5. Customer (Individual, Selling Settings group and territory, `sky_immo_role` Tenant). ERPNext makes
   the primary Contact from `email_id` and `mobile_no` (`Customer.create_primary_contact`).
6. Lease: property, company and currency from the property, one line with the rent item, deposit,
   notice period, `sky_immo_created_by`. Our `validate_lease` rules and PropMS's own validation run.
7. Schedule: PropMS `make_lease_invoice_schedule(lease)`. It swallows its own errors
   (`app_error_log`), so the result is checked: no row means the request fails and rolls back.
8. User with the Tenant role, Portal User row, invitation email: `invitation.get_or_create_user`,
   `link_portal_user`, `send_invitation`. A user who already exists gets the Tenant role if missing
   and no new invitation. Frappe sends the email after the commit, so a failed request sends none.
9. A comment on the lease says who created it in Sky Immo.

Records are written as Administrator (`user_context.as_administrator`) after these checks, the way
"Mark as paid" does: landlords hold no DocPerm on Customer, Contact, Lease or User, and
`make_lease_invoice_schedule` reads with `frappe.get_list`. Giving them DocPerms instead would open
`/api/resource/Lease` to every field of every lease; the endpoints write only allowlisted fields.

`update_lease` rules: the lease belongs to a property of the owner user, its status is not ended
(Expired, Closed, Terminated) or hidden. End date >= start date, >= today, and >= the start of the
last invoiced period. Start date only while no schedule row is invoiced, and not in the past. Rent
changes the one line whose item is a rent item; refused if the lease has none or several. Then the
schedule is rebuilt.

### App (frontend)

- My properties / Property: "Add a tenant" on an available unit, when the server says so
  (`canAddTenant`, `canManageLeases` in the answers).
- `NewLeaseSheet.vue`: one form. Existing tenant or new person; dates, frequency, rent, deposit,
  notice period prefilled from the property.
- Property (current lease) and Lease screens: "Edit lease" (`EditLeaseSheet.vue`) and "Cancel lease"
  (when nothing is invoiced).
- English strings, French in `locale/fr.po`.

## Not touched

- PropMS: no change. Its functions are only called (`make_lease_invoice_schedule`,
  `get_overlap_blocking_statuses`, `is_lease_period_overlapping`).
- Landlords: no creation of properties, landlords or other landlords' data. Invoices, payments and
  accounting stay as they are.
- `access.get_scope` keeps being the only scope computation.
- Tenant screens: unchanged (a tenant already sees every lease they are on).

## Tests (`skyeng_immo/tests/test_landlord_leases.py`)

- Setting off: refused. Another landlord's unit: refused, nothing written. A tenant: refused.
- Happy path: Customer, Contact, Lease, schedule rows, user with the Tenant role only (no Landlord,
  staff or ERPNext Customer role), portal link, invitation email.
- Every call counts toward the hourly limit, refused ones included. Leases are 10 years at most. The
  end date never cuts a period billed by an invoice or a sales order. "Add a tenant" is hidden while
  the unit's next lease has not started.
- Existing tenant of the landlord reused; a tenant of another landlord reused by email, and each
  landlord sees only their own lease and invoices of that tenant.
- Email of a desk user: refused. Overlapping upcoming lease: refused. Past start: refused.
- Update: allowlisted fields only, other landlord refused, schedule rebuilt. Cancel refused once invoiced.
- Only staff invite and give the Landlord role. Sign-up being off is Frappe's default, not tested here.

## Docs to update in the same PR

`CLAUDE.md`, `README.md` (short), `doc/EP-01-landlord-tenant-app.md`, `doc/ADR Sky Immo.md`,
`doc/app-usage-flows-immo.md` (onboarding 1.1, landlord section 4).
