# SkyEng Immo

Landlord and tenant app on top of ERPNext and PropMS (Frappe v16).

Staff keep managing landlords, properties, leases, tenants and payments in the desk. This app gives
landlords and tenants their own interface on the same site:

- **Landlord**: their properties and units, tenants, invoices, and approval of maintenance requests.
  When Sky Immo Settings allow it, they also register a tenant on a free unit and edit, end or
  cancel the leases of their properties. Landlords themselves are only enrolled by staff.
- **Tenant**: their units, leases, invoices and receipts, and maintenance requests.

It works in two modes: Sky owns the instance (mode A), or a customer owns it (mode B). The mode of
a site is set in **Sky Immo Settings** (System Manager and Property Manager only).

## Sky-immo app

Served at `/sky-immo` on the same site (Vue 3 + frappe-ui, in `frontend/`). It is built by
`bench build` and can be added to a phone's home screen. Roles `Landlord` and `Tenant` have no Desk
access. Interface in English and French.

### Android app (APK)

An APK that opens the PWA in Chrome (Trusted Web Activity, built with Bubblewrap) shows an address bar until the
site confirms the app is its own, in `/.well-known/assetlinks.json`. The site serves that file once its config
names the app and the SHA-256 fingerprint of its signing key:

```json
"android_apps": [{"package_name": "com.example.immo", "sha256_cert_fingerprints": ["AA:BB:..."]}]
```

The fingerprint is public. The signing key and its passwords are not: never commit them.

## Documentation

- [`doc/app-usage-flows-immo.md`](doc/app-usage-flows-immo.md): roles, onboarding, invoicing,
  maintenance and per-role flows.
- `doc/screens-immo-mode-a.mermaid` / `.pdf` and `doc/screens-immo-mode-b.mermaid` / `.pdf`: the
  screens to build.

## Requirements

Frappe, ERPNext and PropMS on `version-16`. PropMS is not modified by this app.

### Tested versions

CI runs against these exact commits, pinned in `.github/workflows/ci.yml`. Check out the same
commits on a local bench to reproduce a CI run.

| App | Branch | Version | Commit | Date |
| --- | --- | --- | --- | --- |
| [frappe](https://github.com/frappe/frappe) | `version-16` | 16.60.2 | `2df0425571ebbaed878eabc3edc5b7e7c3327ae0` | 2026-11-18 |
| [erpnext](https://github.com/frappe/erpnext) | `version-16` | 16.60.0 | `886ab6ae187244e7f1b852393384ab6019d56264` | 2026-11-17 |
| [propms](https://github.com/Aakvatech-Limited/PropMS) | `version-16` | 16.50.3 | `5091ece4f9320e3dc03ee0867dd89f3b14e33a6e` | 2026-12-01 |
| [payments](https://github.com/frappe/payments) | `version-16` | 0.0.1 | `cca07d9f9392e2ea0e521c5975151db9e4b6c321` | 2026-05-26 |

The app takes no payment and `payments` is not in `required_apps`. The test suite needs it because
ERPNext's Payment Gateway Account links to its Payment Gateway, and Frappe's test record generator
follows every link.

Since 2026-11-14, PropMS makes `Property.status` and `Lease.lease_status` links to Property Status
and Lease Status, and creates those records only in two patches, which a fresh install skips. This
app runs both patches again on install and migrate (`install.seed_propms_statuses`); they only add
missing records. An existing site upgrading past that date stops in PropMS's `before_migrate` while a
Property Setter overrides one of those two fields: delete it in the desk, then migrate again.

Bump all pins together after a green run on a fresh local site.
