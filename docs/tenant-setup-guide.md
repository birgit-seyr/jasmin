# Setting up a tenant's base data

What to fill in, and in what order, when configuring a tenant from scratch — a
fresh production tenant, or a local one after `make dev-reset`.

Each step builds on entities created in the ones before it, so working
top-to-bottom means you always have something to link to. Jumping ahead leaves
you with empty dropdowns.

Paths below are relative to the tenant's own host — locally that's
`http://test.localhost:3000`, in production the tenant's subdomain.

## 0. The tenant itself

**`/configuration/app`**

The *Operating mode* card at the top decides whether the tenant runs
subscriptions at all. A tenant whose share demand arrives every week as a CSV
from another system, rather than from members and subscriptions kept in Jasmin,
turns on *Upload weekly share amounts*. That hides the Members and Subscriptions
sections and, under Configuration, the whole *Shares / Members* group — member
and subscription settings, payments, data protection, consents and the member
email templates — since they would act on nothing. Decide this first: it
changes which of the steps below apply.

Then fill in:

- **`/configuration/general`** — the tenant's name, address and contact details,
  its language and the start of its fiscal year.
- **`/configuration/email`** — the tenant's mail server (section 7). No
  invitation, invoice or offer goes out without it, and no login can be created.
- **`/configuration/commissioning`** — the packing lists' settings, the layout
  and the default tax rates. How shares are packed isn't set here but per size
  in step 1.

## 1. Share types and their sizes

**`/configuration/share-type-variations`** (Configuration → *Share type
variations*)

Define every share type the CSA offers (e.g. harvest share, bread share) along
with its size variations (e.g. S / M / L). For each size, *Packing* says
whether the share reaches the station pre-packed or members put it together
there loose; which packing lists the farm gets follows from that.

These are the products members subscribe to, and everything downstream —
forecasts, planning, packing, invoicing — is built on top of them, so they come
first.

## 2. Delivery days

**`/configuration/time-management`**

Set up the weekly days on which shares are handed out. They define the rhythm of
the season and are referenced by stations, tours, and the harvest/packing lists,
so they need to exist before any of those.

## 3. The master lists — produce and pickup points

- **Share articles** — the actual goods that make up a share (vegetables, bread,
  …): **`/commissioning/list-harvest-share-articles`**
- **Delivery stations** — the physical points where members collect their
  shares: **`/commissioning/list-delivery-stations`**

## 4. Assign delivery days to each station

**`/commissioning/list-delivery-stations`** → open a station's modal

A station only operates on certain delivery days; linking the two tells the
system which station is active on which day. This is what the harvest/packing
and station-overview screens scope by.

## 5. Assign the stations to tours

**`/commissioning/delivery-tours`**

Group the stations into the routes a driver actually takes. Tours drive the
per-tour breakdowns shown in the packing list and the station overview, so they
come last, once every station exists and has its delivery days.

---

Once these five are in place the operational screens (forecast, harvesting list,
packing list, station overview) have everything they need, and members can be
imported or invited. For an onboarding of more than 1000 members, do step 6
first.

A tenant that uploads its weekly share amounts has no members to import; it maps
the upstream codes instead.

### Weekly upload: map the upstream codes

**`/commissioning/import-shares`** → *External code mappings* (the link in the
page's info box)

Each row of the weekly CSV names its delivery station, delivery day and share
type variation by the other system's codes. Map every one of them to the
station, delivery day and variation created above before the first upload: a
single code without a mapping makes the whole file unusable, and the page lists
each row that failed and why. An `office`, `management` or `admin` login can open
the import and its mappings (section 8); the crew can't.

## 6. Before a large import: raise the weekly limits

Each tenant can create at most 1000 members, invite 1000 users and confirm 1000
subscriptions in any 7 days. The limits stop a compromised office account from
flooding the tenant, but a bigger onboarding runs into them:

- A member import reserves one slot per row up front and refuses the whole file
  if its rows don't fit into what is left of the week. Splitting the file
  doesn't help: every part draws on the same weekly limit.
- Inviting a member to their account and confirming a subscription count one
  each.

Only the platform operator can raise the limits: they are part of the tenant's
platform record, out of the office's reach on purpose. Before the import, open
the tenant's page in the platform admin and, under **Rate limits**, enter weekly
limits with headroom over the number of members for *Member creation*, *User
creation* and *Subscription confirmation*. A blank field keeps the default, and
saving asks you to confirm your identity again.

A single upload takes at most 5000 rows, so split a bigger file once the limits
are raised.

When the onboarding is done, clear those fields again so the protective defaults
apply. If the tenant had raised limits before, restore those instead.

## 7. Email from the tenant's own domain

Jasmin sends the tenant's mail — invitations, password resets, invoices, offers
— through the tenant's own mail server, set up under Configuration → Email. A
successful test email there only proves that the server accepts Jasmin's login.
Whether Gmail, Outlook and the rest trust the mail depends on three DNS records
for the sending domain, the part after the @ in the sender address. Without
them, invitations and password resets land in spam.

The records go in at the domain's DNS host (Strato, IONOS, Cloudflare, …) — not
in a mailbox and not in Jasmin. They don't change how the existing mailboxes
work.

- **SPF**, a TXT record on the domain listing the servers that may send for it.
  The value comes from the mail provider's help pages, for example
  `v=spf1 include:_spf.google.com ~all` for Google Workspace or
  `v=spf1 include:spf.protection.outlook.com -all` for Microsoft 365; Strato,
  IONOS and mailbox.org publish theirs the same way. A domain may have only one
  SPF record: if there is one already, add the provider's `include:` to it
  instead of creating a second. If the tenant already sends mail from the domain
  through the same provider, it is probably right already.
- **DKIM**, the public key the provider signs each message with, as a CNAME or
  TXT record whose name ends in `._domainkey`. Every provider generates its own;
  its admin pages show exactly what to enter.
- **DMARC**, a TXT record named `_dmarc` that tells receivers what to do with
  mail failing SPF and DKIM, and where to send their reports. Tighten it in
  steps, each once the reports show all legitimate mail passing:
  1. `v=DMARC1; p=none; rua=mailto:dmarc@<domain>` — only reports;
  2. `v=DMARC1; p=quarantine; rua=mailto:dmarc@<domain>` — failing mail goes
     to spam;
  3. `v=DMARC1; p=reject; rua=mailto:dmarc@<domain>` — failing mail is refused.

To check the result, send a mail from the domain to a checker such as
mail-tester.com, or look the domain up on mxtoolbox.com. In Gmail, "Show
original" on a received mail lists SPF, DKIM and DMARC as PASS or FAIL.

While there, set **Max emails per hour** under Configuration → Email to the
provider's limit. Jasmin sends nothing past it in any hour — those emails show
as not sent in the email log — so a large offer or reminder run can't get the
account blocked.

## 8. Who gets a login

Not everyone who works a delivery needs an account. An employee record links to
a login only optionally, so the harvest and packing crew can be scheduled and
appear on the weekly plan without one. Create a login only for someone who
personally opens a screen.

Each login carries a list of roles, out of these seven:

| Role | What it is for |
| ---- | -------------- |
| `admin` | Configuration, and the only role that manages logins |
| `office` | The commissioning desk — imports, orders, invoices, planning |
| `management` | The board. Everything the office can do, changing and deleting included (erasing a person's data too), plus the economics pages |
| `staff` | The crew: picking, packing, harvest documentation. No cultivation pages |
| `gardener` | The same as `staff`, plus the cultivation pages, which it edits |
| `member` | Granted automatically when a member record is linked to the login; never assigned by hand |
| `customer` | Binds a login to a reseller; valid only alongside `member` |

There is no read-only role. Someone who only needs to look, an auditor for
example, gets an export or a look at the office's screen, not a login:
`management` can change and delete everything the office can.

A tenant that takes its share demand from an external feed needs at least one
login with the office's rights (`office`, `management` or `admin`): the import,
its code mappings and the applied demand are closed to the crew, for reading as
well as writing, so the crew can't run the weekly upload.

Creating a login sends an invitation email, so the tenant's mail server
(section 7) has to be set up first — until it is, the invite button is
disabled.

### When someone leaves

Set their account status to inactive under **`/configuration/users`**. There is
no delete. Their access ends with their next request; only links to files that
Jasmin has already handed them, such as an invoice PDF, keep working, for at most
24 hours.

Someone who hasn't accepted their invitation yet can't be deactivated, but their
invitation can be cancelled: the emailed link stops working, and resending the
invitation undoes the cancellation. The last active admin can be neither demoted
nor deactivated; a tenant left without an administrator needs the platform
operator to recover it.
