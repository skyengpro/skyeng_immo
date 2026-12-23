# Property app usage flows

This document describes how each role uses the app in the two operating modes defined in EP-01. The screens to build are shown separately, in `screens-immo-mode-a.mermaid` and `screens-immo-mode-b.mermaid`.

The property manager records each payment received outside the app (cash, bank transfer, MoMo) in the desk. Online payment goes through `local_payments`, for landlords who have a gateway (rent payment ADR): the tenant pays from the app with "Pay", or from the link a landlord's payment request emails.

## Roles and access

| Role                              | Mode A: Sky owns an instance          | Mode B: A customer owns an instance                                                         |
| --------------------------------- | ------------------------------------- | ------------------------------------------------------------------------------------------- |
| System Manager / Property Manager | Sky staff. Desk only.                 | The customer's staff. Desk and app.                                                         |
| Landlord                          | Every landlord on the site. App only. | A third-party owner whose properties the customer manages. App only. This role is optional. |
| Tenant                            | App only.                             | App only.                                                                                   |

In both modes, one app serves every role. The role of the signed-in person decides the home screen and the properties shown:

- the property manager sees every property on the site;
- the landlord sees the properties they own (`unit_owner`), with their units;
- the tenant sees the units on their leases. A tenant can occupy more than one unit.

A person who is both landlord and tenant gets both spaces and switches between them from the account menu.

After sign-in, a landlord or a tenant opens the app. The property manager opens the app in mode B and the desk in mode A. In mode A, `/sky-immo` sends the property manager to the desk.

Management happens in the desk: landlords, properties, leases, tenants, accounts and payments. The app's actions are about maintenance (the tenant creates a request and marks it completed, the landlord approves or rejects it) and rent (the landlord requests payment of a due invoice, or marks it as paid).

## 1. Onboarding

### 1.1 Mode A: Sky onboards a landlord

Landlords have no instance of their own. Sky staff register them on the Sky site, under Sky's single company.

```mermaid
sequenceDiagram
    autonumber
    actor S as Sky staff (desk)
    participant D as Sky site
    actor B as Landlord
    actor L as Tenant

    S->>D: Creates the landlord (Customer)
    S->>D: Creates their properties in the tree (building, then units), with the landlord as owner
    S->>D: Creates each lease, with its tenant, units, rent and schedule
    S->>D: Invites the landlord and each tenant from their Customer (section 1.3)
    D-->>B: Invitation email
    D-->>L: Invitation email
    B->>D: Opens the link and sets a password
    D-->>B: The app opens on their properties
    L->>D: Opens the link and sets a password
    D-->>L: The app opens on their units
    Note over S,L: A second landlord follows the same path on the same site. Neither sees the other's properties.
```

Onboarding starts as a manual checklist for Sky staff. Only Sky staff enroll a landlord: there is no public sign-up, and nothing in the app gives the Landlord role. Once enrolled, a landlord may register their own tenants (section 4.1) when Sky Immo Settings allow it.

### 1.2 Mode B: the customer sets up its instance

The customer gets its own site. Its staff enter its properties. If the customer also manages properties for third-party owners, it can give them landlord access.

```mermaid
sequenceDiagram
    autonumber
    actor G as Customer staff (desk)
    participant D as Customer site
    actor B as Third-party landlord
    actor L as Tenant

    G->>D: Creates its properties in the tree, with the customer's company as owner
    opt Properties managed for a third-party owner
        G->>D: Creates the third-party landlord (Customer) and links their properties
        G->>D: Invites the third-party landlord (section 1.3)
        D-->>B: Invitation email
    end
    G->>D: Creates each lease, with its tenant, units, rent and schedule
    G->>D: Invites each tenant (section 1.3)
    D-->>L: Invitation email
    L->>D: Opens the link and sets a password
    D-->>L: The app opens on their units
```

The owner is always set on every property, even when it is the customer's own company. Visibility rules therefore stay the same in both modes.

### 1.3 Invitation

Staff invite a person from the desk: they open the Customer and click **Invite to Sky-immo**.

- **Who can invite:** System Manager and Property Manager. A Property Manager also needs a role that can read Customer, such as Sales User, because PropMS gives them no access to it.
- **What the Customer needs:** an email address on the primary contact and an outgoing email account. When no Sky Immo role is selected, they also need at least one property owned (a unit without an owner takes the owner of its nearest parent) or one active lease.
- **Role:** the optional **Sky Immo role** field on the Customer can be set to Landlord or Tenant before inviting. That selected role is assigned even if the property or lease is created later. When it is blank, the app keeps the normal rule: Landlord if the Customer owns a property and Tenant if the Customer has an active lease.
- **What happens:** the user is created, or reused if the email already has one, and added to the Customer's Portal Users. They receive a Sky Immo invitation email with a link to choose a password in the app, and the app opens after sign-in.
- **What does not happen:** the ERPNext Customer role is not given, so the ERPNext portal stays closed to them. A disabled user is refused until staff enable them. A staff member keeps their desk access and their default app.
- **Inviting again:** sends a new link and changes nothing else.

## 2. Invoicing and payment (both modes)

PropMS generates invoices from each lease's schedule. The property manager records payments received. When the landlord has a gateway, the tenant pays a due invoice online from the app. When Sky Immo Settings allow it, the landlord can also mark a due invoice as paid from the app.

```mermaid
sequenceDiagram
    autonumber
    participant D as Site
    actor G as Property manager (desk)
    actor L as Tenant
    actor B as Landlord

    D->>D: On the schedule date, generates the invoice and submits it
    D-->>L: Reminder email once the due date is five days away or less
    opt The landlord requests payment in the app (at most once a day per invoice)
        B->>D: Request payment on a due invoice
        alt The landlord has a gateway
            D-->>L: Email with the invoice number, amount, due date and a link to pay online
            Note over L,D: Paid through the link, the payment request is settled by local_payments and ERPNext books the payment.
        else No gateway
            D-->>L: Reminder email with the invoice number, amount and due date, no link
        end
    end
    alt The tenant pays online (the landlord has a gateway)
        L->>D: Pay on a due invoice in the app
        D-->>L: Opens the local_payments payment page, for the whole amount left to pay
        L->>D: Approves the MTN MoMo or Orange Money request on their phone
        alt The aggregator confirms the payment
            D->>D: local_payments settles the payment request, ERPNext books the payment
            D-->>L: Receipt by email
            D-->>B: Payment notice by email
            Note over L,B: In the app, the invoice shows as paid online.
        else Refused or expired
            Note over L,D: The invoice stays due. The tenant tries again from the same page or from "Pay".
        end
    else The tenant pays the property manager
        L->>G: Pays outside the app (cash, transfer, MoMo)
        G->>D: Records the payment against the invoice
        D-->>L: Receipt by email
        D-->>B: Payment notice by email
        Note over L,B: In the app, the invoice shows as paid and the receipt can be downloaded.
    else The tenant pays the landlord directly
        L->>B: Pays in cash or by MoMo transfer
        B->>D: Marks the invoice as paid in the app, with the date and an optional reference
        D-->>L: Receipt by email
        Note over B,D: No payment notice to the landlord. The property manager cancels a mistaken payment in the desk.
    else No payment by the due date
        Note over D,B: The invoice stays unpaid. It appears in overdue invoices on the landlord's home and in the tenant's balance due.
    end
```

The reminder goes once per unpaid invoice, from an hourly check, as soon as its due date is at most five days away. This includes an invoice due the day it is issued, the default when the customer has no payment terms. The day it was sent is shown on the invoice in the desk (Rent reminder sent on). It goes to the tenant of the lease (its `lease_customer`), never to a third party who pays the invoice: to their app accounts, or to the Customer's own email when they have none.

In the app, each paid invoice offers its receipt (the Payment Entry) for download, as long as the payment settles only invoices the person may see. The receipt email goes to the tenant of the lease (its `lease_customer`), who is taken to be the payer: a third party paying the rent is not handled yet. When one payment settles invoices of several tenants, each gets a receipt about their own invoices, without the PDF.

"Pay" shows to the tenant on a due invoice of one of their own leases, when local_payments is installed and the invoice's landlord has a usable gateway: listed in the gateways of Sky Immo Settings, with an existing Payment Gateway Account, an enabled local_payments gateway, and the mode "Payment through a gateway" set. It opens the payment page directly, and no email is sent. The Payment Request is the one "Request payment" uses: an open request with the same gateway account and amount is reused, any other is cancelled and replaced. The tenant gets a message, and no new attempt starts, while an online payment on the invoice is in progress, unresolved or not yet booked, or while staff handle a payment request of the invoice in the desk. Once the aggregator confirms, local_payments settles the request and ERPNext books one Payment Entry with the mode "Payment through a gateway" on the company's direct-collection account; the receipt and the landlord's notice follow, and both screens show the invoice as paid online. A refused or expired payment leaves the invoice due. After paying, the payment page does not lead back to Sky Immo: the tenant reopens the app.

In mode B, a landlord exists only for properties managed for a third party. For the customer's own properties, the payment notice goes to the property manager.

"Mark as paid" shows on a due invoice when "Allow landlords to mark invoices as paid" is checked in Sky Immo Settings, to a portal user of the property's owner, the same rule as maintenance decisions. In mode B, the property manager confirms on the customer's own properties as a portal user of its Customer. The app records one Payment Entry for the whole amount left to pay, with the mode "Payment outside the app", on the company's direct-collection account, and keeps who confirmed it (Confirmed in Sky Immo by). The date defaults to today, and can be neither in the future nor before the invoice date. The request is refused while an online payment on the invoice is in progress or not yet booked (with local_payments); otherwise its open payment requests are cancelled first, so an old payment link stops working. Invoices and receipts show how they were paid, on both the landlord and the tenant screens.

"Request payment" shows on a due invoice to the same users as "Mark as paid", whatever the settings: a portal user of the property's owner, so in mode B the property manager on the customer's own properties. The email goes to the tenants of the lease (its `lease_customer`: their app accounts, else the Customer's own email), never to a third party who pays the invoice. The request is refused when the lease has no tenant with an email address, and when one was already sent that day; the day of the last request is shown on the invoice, in the app and in the desk (Payment last requested on).

With a gateway (local_payments installed and the landlord listed in the gateways of Sky Immo Settings), the app creates a Payment Request for the whole amount left to pay, with the landlord's Payment Gateway Account and the mode "Payment through a gateway", and ERPNext sends no email of its own. An open request with the same gateway account and amount is reused; one with another amount or gateway, or a failed one, is cancelled and replaced, which closes its link. The request is refused while an online payment on the invoice is in progress or not yet booked, while staff handle a payment request of the invoice in the desk (a draft, or Initiated, Partially Paid, Payment Ordered), and when the gateway cannot be used (account deleted, gateway disabled, no online mode of payment): the landlord is told to contact the property manager, and no reminder goes in its place. Without local_payments, every request is a plain reminder.

## 3. Maintenance request: Issue in ERPNext (both modes)

A request goes through four statuses. The tenant opens it, the landlord decides, and the tenant closes it once the work is done.

| Status            | Set by                | Meaning                            |
| ----------------- | --------------------- | ---------------------------------- |
| Awaiting approval | Tenant, on creation   | The landlord has not decided yet   |
| In progress       | Landlord, on approval | The work is accepted and under way |
| Rejected          | Landlord              | The work will not be done          |
| Completed         | Tenant                | The work is done                   |

```mermaid
sequenceDiagram
    autonumber
    actor L as Tenant
    participant A as App
    participant D as Site
    actor B as Landlord

    L->>A: Creates a request on one of their units, with a photo
    A->>D: Records it as "Awaiting approval"
    D-->>B: The request appears on the landlord's home and in their maintenance list
    B->>A: Opens the request: unit, tenant, description, photo
    alt The landlord approves
        B->>A: Approves, with an optional message for the tenant
        A->>D: Status "In progress"
        D-->>L: The tenant sees "In progress" and the landlord's message
        Note over L,B: The work is organised outside the app.
        L->>A: Marks the request as completed once the work is done
        A->>D: Status "Completed"
        D-->>B: The landlord sees "Completed"
    else The landlord rejects
        B->>A: Rejects, with an optional message for the tenant
        A->>D: Status "Rejected"
        D-->>L: The tenant sees "Rejected" and the landlord's message
    end
    Note over D: Staff see every request in the desk, whatever its status.
```

With the decision, the landlord can leave the tenant a message of up to 250 characters. It is kept on the request (`sky_immo_decision_note`, with `sky_immo_decided_by` and `sky_immo_decided_on`) and shown on both sides: "Your answer" for the landlord, "Answers from the landlord" for the tenant. The tenant does not see the landlord's name. The request is not a conversation: there is one answer, given with the decision.

Only a user linked to the owner of the property decides: a portal user of the Customer set as `unit_owner` on the property or on its nearest parent. In mode B, the customer's own properties have the customer's own Customer as owner, so a property manager decides on them by being a portal user of that Customer.

## 4. Landlord (both modes)

The landlord consults their properties and tenants, decides on maintenance requests, and on a due invoice requests payment or marks it as paid (section 2). When Sky Immo Settings allow it, they also register tenants and manage the leases of their properties (section 4.1).

```mermaid
sequenceDiagram
    autonumber
    actor B as Landlord
    participant A as App
    participant D as Site

    B->>A: Signs in
    A->>D: Asks for visible properties
    D-->>A: Landlord role: their properties and units
    A-->>B: Home: properties, tenants, collected this month, total unpaid, occupancy, overdue invoices, maintenance awaiting approval and in progress
    B->>A: Opens "My properties"
    A-->>B: Tree by building. For each unit: status, tenant, rent
    B->>A: Opens a property
    A-->>B: Current lease, tenants and move-in date, deposit, schedule, invoices, past leases, maintenance on this property
    B->>A: Opens "Tenants"
    A-->>B: Every tenant, current or former, with the unit they occupy or occupied
    B->>A: Opens a tenant
    A-->>B: Lease terms, payments (dates and amounts), invoices still due
    B->>A: Downloads an invoice
    A-->>B: Invoice PDF
    B->>A: Opens "Maintenance"
    A-->>B: Requests on their properties, by status. Approval as in section 3
    Note over B,D: From the home screen, an overdue invoice opens the tenant concerned, and a pending request opens that request.
```

### 4.1 The landlord registers a tenant and manages the lease

Only when "Allow landlords to register tenants and manage leases" is on in Sky Immo Settings (off by default), and only for a portal user of the property's owner, the rule of maintenance decisions. In mode B, the property manager does it on the customer's own properties as a portal user of its Customer.

```mermaid
sequenceDiagram
    autonumber
    actor B as Landlord
    participant A as App
    participant D as Site
    actor L as Tenant

    B->>A: "Add a tenant" on a free unit (My properties or Property)
    A-->>B: One form: rent and deposit from the property, frequency, dates, notice period
    alt New person
        B->>A: Name, email, optional phone
    else One of their tenants
        B->>A: Picks a tenant of their own properties
    end
    B->>A: Create the lease
    A->>D: Checks: setting on, owner, unit free over the period, start not in the past
    D->>D: Customer (or the person already known by that email), Lease, PropMS rent schedule
    D->>D: Tenant account and portal link (Tenant role only)
    D-->>L: Invitation email (a new account only)
    Note over D: Invoices come from PropMS's daily job, as for every lease.
    opt Later
        B->>A: Edits the end date, rent, frequency, deposit or notice period
        A->>D: The uninvoiced part of the schedule is rebuilt by PropMS
        B->>A: Cancels a lease that was never invoiced
        A->>D: Status Not Materialized, schedule removed, the unit is free again
    end
```

- A person given by email who already exists is reused as they are (their name and details are not changed): an app account, or a Customer with that email. An email of a desk account, of an internal Customer or of the owner itself is refused. A tenant may so have leases with several landlords: each landlord sees only their own lease and its invoices.
- A lease lasts 10 years at most. Each landlord account may try 30 times and create 10 leases per hour.
- The start date can change, and the frequency too, only while nothing is invoiced. The end date never goes before today or into a period already invoiced. A lease with invoices is ended through its end date; cancelling it stays with staff.
- Each lease created or changed in the app keeps who did it (Created in Sky Immo by, and a comment on the lease).
- Never from the app: properties, landlords, the property, tenant or company of a lease, invoices.

## 5. Property manager in the app (mode B)

In mode B, the customer's staff can open the app to check their properties away from the office. They see the same screens as the landlord, over every property on the site.

```mermaid
sequenceDiagram
    autonumber
    actor G as Customer property manager
    participant A as App
    participant D as Customer site

    G->>A: Signs in with their desk account
    A->>D: Asks for visible properties
    D-->>A: Property Manager role: every property on the site
    A-->>G: Home: totals across all properties, including maintenance
    G->>A: Opens "My properties", "Tenants" or "Maintenance"
    A-->>G: Same lists as for the landlord. Properties and tenants of the customer's own Customer apart from those of third-party landlords, grouped by landlord
    G->>A: Approves or rejects a request on one of the customer's own properties (as a portal user of the customer's Customer)
    A->>D: Status updated
    G->>A: Requests payment of a due invoice, or marks it as paid, on the customer's own properties (same rule, section 2)
    Note over G,D: Anything else is changed in the desk, with the same account.
```

In mode A, Sky staff work in the desk and do not need the app.

## 6. Tenant (both modes)

The tenant consults their units, leases and invoices, pays a due invoice online when its landlord has a gateway, and reports problems in their home.

```mermaid
sequenceDiagram
    autonumber
    actor L as Tenant
    participant A as App
    participant D as Site

    L->>A: Signs in
    A->>D: Asks for their leases
    D-->>A: Tenant role: their units and leases
    A-->>L: Home: units occupied, balance due, next due date, latest maintenance request
    L->>A: Opens "My properties"
    A-->>L: Every unit they occupy: building, unit, what it is (type, bedrooms, area), rent, lease end
    L->>A: Opens a unit
    A-->>L: Unit details (type, rooms, area, parking, furnished, smoking, amenities, description), lease dates, rent and frequency, deposit, schedule with the status of each line
    L->>A: Opens "Invoices and receipts"
    A-->>L: Invoices to pay and paid, across all their units
    opt A due invoice whose landlord has a gateway
        L->>A: Opens the invoice and clicks "Pay"
        A-->>L: The local_payments payment page, as in section 2
    end
    L->>A: Downloads an invoice or a receipt
    A-->>L: PDF
    L->>A: Opens "Maintenance"
    A-->>L: Their requests and their status. New request and completion as in section 3
```

## 7. What differs between modes

| Point                       | Mode A                                  | Mode B                                                                              |
| --------------------------- | --------------------------------------- | ----------------------------------------------------------------------------------- |
| Who runs the desk           | Sky staff                               | The customer's staff                                                                |
| ERPNext company             | A single one, Sky's, for every landlord | The customer's                                                                      |
| Landlords                   | Every owner on the site                 | Third-party owners only, if any                                                     |
| Property manager in the app | No                                      | Yes, over every property, grouped by landlord                                       |
| Who approves maintenance    | The landlord                            | The user linked to the owner: the third-party landlord, or for the customer's own properties a property manager who is a portal user of the customer's Customer |
| Landlord and tenant screens | Identical                               | Identical                                                                           |
| Landing page of the property manager | The desk                       | The app                                                                             |
