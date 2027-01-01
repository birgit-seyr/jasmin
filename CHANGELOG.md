# Changelog

What changes for whoever runs jasmin: what to do around a deploy, and what
users will notice. One section per release tag (`vYYYY.MM.DD`, cut with `make
release`); work not yet released collects under `Unreleased`. Internal
refactors, tests and tooling stay in the commit log.

## Unreleased

### Before or after deploying

- Where jasmin runs inside a host application, `HOST-CHANGES.md` lists what the
  host has to do.
- The migrations drop 18 database columns that no release since v2027.01.01 uses.
  A server on an older build deploys v2027.01.01 first. After this deploy, a
  rollback to a build older than v2027.01.01 is no longer possible, and
  `scripts/rollback.sh` doesn't refuse it.
- A farm's own version of an email now counts only for the language it was written
  in. A farm that adapted only the English version so far sent it to German
  recipients too, where no language was known for them; they now get jasmin's German
  text. This lists each farm's language and the emails it has adapted, with their
  language:

      docker compose exec -T backend python manage.py shell -c "from apps.shared.tenants.sweep import for_each_tenant; from apps.notifications.models import EmailTemplate as T; for_each_tenant(lambda t: print(t.schema_name, t.tenant_language, list(T.objects.filter(is_customized=True).values_list('slug', 'language'))))"

  Where the farm's own language is missing, tell the farm to adapt that version as
  well.
- Where a farm washes or cleans goods out of a long-term storage, its office counts the
  long-term and short-term stock of these articles once after the deploy. Packing
  planned before the deploy stays booked as it was until it is planned again.

### Share planning

- Washed or cleaned goods are now packed from the short-term storage first, where
  washing and cleaning put them. Until now the packing was booked from the storage
  with the least stock: with 100 kg unwashed, of which 60 were washed and packed,
  40 kg were taken from the unwashed stock, so next week's washing list asked for
  20 kg instead of 60. Only for farms with a long-term and a short-term harvest
  storage.
- Long-term planning with a total amount: a total that can't be split over the sizes
  now says so and empties the amounts per share, instead of leaving those of the
  split before. Such a row can only be saved once at least one amount per share is
  entered.
- A new article added from the long-term planning of vegetables or fruit no longer
  starts with "purchased" ticked. Please check articles added there earlier: one the
  farm grows itself may still be marked as purchased. The pages for additional shares
  such as bread or honey keep the tick.
- Around New Year, long-term planning and the stock log open on the year the current
  week belongs to: on 1 January 2027 that is 2026, whose week 53 is still running.

### Harvest and purchases

- The harvest documentation now expects the same amount as the harvest list: the plan
  less the free stock, plus the correction, in full packaging units if the farm rounds
  up. "Save as expected" books that amount. Until now it booked the whole plan, so
  goods already used from storage stayed in the stock and next week's list asked for
  too little. Entries saved that way stay as they are; a stock count corrects the
  balance.
- The purchase documentation now expects the amount of the purchase list: the plan
  less the stock, in full packaging units, plus the correction. Amounts the list adds
  for the next week are not included.
- Where the stock covers the whole plan, both pages expect 0. Please save this 0 too:
  without an entry, the planned amount counts as harvested or bought. A harvest
  recorded as 0 now shows as done on the phone.
- "Save as expected" on the purchase documentation now tells the office when the same
  article was already bought elsewhere that week, naming the article and the
  supplier. Both purchases stay booked.

### Orders, delivery notes and invoices

- Offer proposals no longer count this week's harvest twice: Monday's stock for
  resellers is taken without what the week itself has harvested or packed by then.
  Please check open proposals created after this week's harvest had begun.
- When an order's note can't be saved and the office has already opened another order
  or left the page, the message says it was the order note and asks to enter it
  again. A late answer no longer affects the note of the order opened meanwhile.
- The lists of delivery notes and invoices mark a finalized delivery note whose PDF
  was never stored with "PDF missing". A click on its download or PDF button creates
  it.
- When jasmin runs inside a host application and many invoices are marked as paid at
  once, the remaining payment receipts are no longer dropped after ten seconds: the
  page sends them one after another, shows the progress and names those of them that
  could not be sent. Keep the page open until it is done.
- The result of sending payment reminders names an order that was deleted in the
  meantime as not sent. Until now it was left out: of five ticked, four were
  reported.
- On a phone or tablet, a customer's unsaved order amounts stay in view: the box with
  "Discard" and "Save" is fixed to the bottom of the screen. Closing or reloading the
  tab with unsaved amounts asks first. Logging out or opening another page of jasmin
  still doesn't ask.

### Subscriptions

- Members and visitors can no longer subscribe at an inactive delivery station, and
  the station picker leaves it out. The office can still enter and confirm such a
  subscription, and sees a warning.
- Visitors and members read a delivery station's company or short name, no longer the
  first and last name of a private host. The registration offers only station days that
  haven't ended, at active stations.
- Moving a delivery and all following ones to another station now also moves the
  unconfirmed renewal, if the new station runs and has room in the new term. Otherwise,
  and for a confirmed renewal, a message says that the renewal stays at its station.
- A renewal draft is marked "duplicate?" when the member already has another
  subscription of the same share type from the day after the old term. The confirmation
  says so too; both can still run side by side.
- Rejecting a renewal now counts as "no renewal", like deleting it: the previous
  subscription says so in the "Cancel by" column and can be renewed again with "Renew
  selected". Until now a subscription whose renewal had been rejected could never be
  renewed. Renewals rejected before this release can be renewed again too; their
  "Cancel by" column doesn't say "no renewal".
- The dialog for cancelling a subscription also names a confirmed renewal that is
  already cancelled to a later date, and ends it in the same step if the box stays
  ticked. Until now it went on delivering until that date without a word.
- "Renew selected" now says when the chosen end date lies before a subscription's new
  start, instead of only "invalid".
- The office's dialog for a new subscription starts with a regular subscription each
  time. Until now it opened still set to "trial" after a trial subscription had been
  created or the dialog cancelled.
- The dialog for importing existing subscriptions links the configuration pages only
  for admins. Other office users read where an admin sets the data up.
- A collection date before the billing month can no longer be picked for a collection
  run, and a refused one names the earliest day. Until now only a general conflict was
  shown.

### Members

- The payment plan on a member's page shows a clock instead of a check mark on a past
  payment that is still planned or only partly paid, and a red mark on one that
  failed. Its "next payment" mark is on the same date as the one above it: a date that
  is already paid or has nothing to pay is skipped.
- After a member has left, the details of a subscription show the day it really ended,
  and the deliveries card no longer lists deliveries of a subscription that has ended.
- The dialog for the SEPA mandate checks the IBAN's length and check digits at the
  field, so a typing mistake shows before saving. A Maltese IBAN typed with spaces is
  accepted.
- The preview before approving a deletion also lists the reasons of declined
  subscriptions, cooperative shares and loans, notes on cooperative shares and notes
  on deliveries. They were always erased; only the preview left them out.
- A member's data export also lists the value of their cooperative shares, when they
  were cancelled and when they are or were paid back, and the payment cycle and
  delivery station of each subscription.
- The reason the office enters when it cancels a membership is no longer part of what
  a member's own login can read from the member record. It stays in the data export.
- Confirming a member's cooperative shares together with the member, and cancelling
  them when the member leaves, is now recorded in the change log for each share.
- An unexpected error while shortening one subscription's notice no longer undoes the
  member's whole exit; the subscription is reported as still running instead.
- After a failed load, a member's own shares, consents and pickup station, and the
  email lists of the subscriptions, no longer read as "0", "none" or endless loading.
  They say so and offer to try again.
- A change under "My data" shows on the member's or customer's own page at once. A form
  or consent text already open stays when a later refresh fails.

### Signing in

- The forms for choosing a new password ask for 12 characters, as the server does.
  Until now they accepted 10, or 8 in the platform's dialogs, and the server then
  refused the password.
- The sign-up code is valid for 15 minutes from when it was sent and allows five
  tries. Until now each wrong try started the 15 minutes again, and tries sent at the
  same moment counted as one.
- A password the platform operator sets for a farm's admin or user is saved without
  spaces at its ends, as the login ignores them. Until now such a login never worked.
  Whoever still has one sets a new password through "Forgot password".

### Staff

- An absence that couldn't be saved is taken back on the page. Until now its cross
  could stay when the connection dropped.

### Lists and pages

- A change saved while the list is still reloading, for example just after returning
  to the browser tab, no longer disappears until the next reload (delivery days, share
  sizes, market prices, resellers, share deliveries, weekly share planning). The label
  editor no longer creates a second template in that case.
- The statistics of members, subscriptions, purchases and share weights say when they
  can't be loaded and offer to try again, instead of looking empty.
- So do the packing lists, the tour planning, long-term planning with a total amount (for
  its subscriber counts and target weights), the capacity overview of the waiting list,
  the invoice and delivery-note dialogs and several settings tables (delivery days,
  share types and sizes, delivery pauses, users, station days, surcharges, code
  mappings).
- Saving the settings from a tab opened before the update no longer asks for the
  password when no protected setting was changed.
- If the connection fails just as jasmin opens, it tries again after 2, 5 and 15
  seconds and when the tab is shown again. Until now the settings stayed at their
  defaults until the page was reloaded or the browser reported a new connection, and
  inside a host application the pages it hides were shown.

### Operations

- Recipients get an email in their language, or in the farm's where theirs isn't
  known, also when the farm has adapted only the other language's version.
- On the platform's tenant page a user's last role can no longer be removed without
  giving another one. Such a user could sign in but open nothing. If a tenant page
  shows "No roles" for somebody who still works there, give them their role again; the
  login of an erased person has none on purpose. To lock somebody out, deactivate the
  login on the farm's users page.
- A change of a protected setting (billing, collection day, tax rates, onboarding
  mode) is now written to the security log as a warning, as changes of the bank and
  mail server details are. Until now it stood in the app's log only.
- When jasmin runs inside a host application, the change log masks bank, contact and
  address data and notes in full. Until now it kept the second half of each value.
- `make release` pushes main and the tag together or not at all, and says how to
  finish when the push fails.

## v2027.01.01

### Before or after deploying

- Where jasmin runs inside a host application, `HOST-CHANGES.md` lists what the
  host has to do: read its sections from the release in use up to the new one.
- After the deploy, ask each farm's admin to open Configuration → Payments and check
  the bank details. Until now that page said "saved" without storing the IBAN, BIC,
  creditor ID, creditor name and remittance text, so a farm that entered them only
  there has to enter them once more.
- Don't change a farm's settings while the deploy runs. A change saved through the
  release before after the migration, also after a rollback, switches the suppliers'
  names on the station notices on. Where a farm had them off, switch them off again
  under Configuration → Commissioning, "Lists and printouts".
- This release deletes the IBAN and account holder stored on member records; a
  member's bank details are only those of the SEPA mandate. Before deploying, run
  the list one last time, as the command is gone afterwards:
  `docker compose exec -T backend python manage.py report_member_record_bank_details`.
  It covers the active farms; for a deactivated one add `--tenant <schema>`. If it
  names a member, have the office settle that member's mandate first.

  v2026.12.31 still accepts both fields through the API and the member import, and
  it serves until the deploy switches over. So after the deploy, count per farm
  what it wrote meanwhile; every line should show 0:

      docker compose exec -T backend python manage.py shell -c "from django.db import connection; from apps.shared.tenants.sweep import for_each_tenant; q = 'SELECT count(*) FROM commissioning_member WHERE iban IS NOT NULL OR account_owner IS NOT NULL'; for_each_tenant(lambda t: (lambda c: (c.execute(q), print(t.schema_name, c.fetchone()[0])))(connection.cursor()), include_inactive=True)"

  A member erased while v2026.12.31 ran counts too, with an empty value. If a farm
  shows more than 0, this clears the fields on all farms and prints how many
  records it changed:

      docker compose exec -T backend python manage.py shell -c "from django.db import connection; from apps.shared.tenants.sweep import for_each_tenant; q = 'UPDATE commissioning_member SET iban = NULL, account_owner = NULL WHERE iban IS NOT NULL OR account_owner IS NOT NULL'; for_each_tenant(lambda t: (lambda c: (c.execute(q), print(t.schema_name, c.rowcount)))(connection.cursor()), include_inactive=True)"

  After a rollback to v2026.12.31, run the list again before the next deploy, and
  the count after it: the migration doesn't run a second time.
- Migrations drop database columns and a table that no release since v2026.12.05
  uses. A server on an older build deploys one of the releases from v2026.12.05 to
  v2026.12.31 first; after this deploy, a rollback to a build older than
  v2026.12.05 is no longer possible. The deploy stops at the migration trial, with
  nothing changed, if a delivery station day still has a tour number below 1. Only
  one saved before the check of October 2026 can. This puts such days, ended ones
  included, on tour 1 and prints how many it changed per farm; then deploy again:

      docker compose exec -T backend python manage.py shell -c "from apps.shared.tenants.sweep import for_each_tenant; from apps.commissioning.models import DeliveryStationDay as D; for_each_tenant(lambda t: print(t.schema_name, D.objects.filter(tour_number__lt=1).update(tour_number=1)), include_inactive=True)"

- With `RCLONE_REMOTE` set, push the erasure ledger once after the deploy, and in
  any case before the next change of `BACKUP_ENCRYPTION_KEY`:
  `docker compose exec backup touch -c /backups/gdpr-deletion-ledger.jsonl`, then
  `docker compose exec backup /usr/local/bin/backup.sh ledger`. Without it the
  script refuses to replace the copy on the external storage after such a change,
  and says so. If the key was already changed and nobody has been erased since,
  the second command reports that it can't read that copy. Where this server is
  the one that pushed it, its own ledger holds every entry: run the
  `rclone moveto … .unreadable` command it prints, then the second one again.
- Leave `SENTRY_DSN` empty until this release runs. Before it, error reports could
  carry email and IP addresses. If it is already set, delete the reports and
  performance samples collected so far, or let them expire (GlitchTip keeps them
  for 90 days by default).
- Before deploying, check that "Paid on" is filled in for every cooperative share
  that has been paid. From this release on, a share without it is not planned for
  payback and no longer blocks the erasure of a member who has left. This lists,
  per farm, the number of confirmed entries and those without a payment date
  (member number, shares, exit date, payback date, repaid on):

      docker compose exec -T backend python manage.py shell -c "from apps.shared.tenants.sweep import for_each_tenant; from apps.commissioning.models import CoopShare as C; for_each_tenant(lambda t: print(t.schema_name, C.objects.filter(admin_confirmed=True, amount_of_coop_shares__gt=0).count(), list(C.objects.filter(admin_confirmed=True, amount_of_coop_shares__gt=0, paid_at__isnull=True).values_list('member__member_number', 'amount_of_coop_shares', 'cancelled_effective_at', 'payback_due_date', 'paid_back_date'))), include_inactive=True)"
- The login page can now set up two-factor sign-in, so it can be made mandatory
  for chosen roles. Nothing changes until `TWO_FACTOR_REQUIRED_ROLES` is set in
  `.env`; it counts for all farms of the server at once. To switch it on:
  1. Deploy this release with the setting still empty.
  2. Set up two-factor for your own login in the profile and keep the recovery
     codes.
  3. Have at least two admins per farm set it up: an admin can reset it for
     others, but not for themselves.
  4. Give everyone in the chosen roles a date to set it up by.
  5. Set `TWO_FACTOR_REQUIRED_ROLES=admin,management,office` in `.env`, then run
     `docker compose up -d backend huey`. A plain `restart` doesn't read `.env`.

  Whoever has no two-factor by then is signed out within 15 minutes and sets it
  up at the next sign-in. To go back, empty the line and run the same command.
- The record of processing activities under Configuration → Data protection has a
  new activity for the staff plan, and names the right limit for the data export:
  30 downloads an hour, not 2. A farm that has filed its download should download
  it again. The legal basis of the staff plan is left for the farm to confirm as
  the employer.
- The inventory of personal data in `docs/gdpr/` now lists loans, transferred
  cooperative shares, charges, offer PDFs and the record of sent offers and
  reminders, and the documents there cover logins without a member or reseller
  (below). If you keep a copy of your own, take the changes over.
- Errors that Django itself logs now go into the app's log. Until this release
  some were emailed to `EMAIL_ADMIN` with a list of the settings, the Redis
  password among them in clear text. If the mailbox holds such an email (its
  subject starts with `[Django] ERROR`), delete it, set a new `REDIS_PASSWORD` in
  `.env` once this release runs, and deploy again. The operator alerts, whose
  subject contains `[jasmin]`, still come by email.
- The tenant setup guide described the management role as read-only. It has all
  the rights of the office, erasing a person's data included, plus the economics
  pages. If someone got the role only to look at things, take it away under
  Configuration → Users.
- A farm that saved its own version of the email sent after an erasure keeps its
  text, paragraph numbers included. To get the new wording, edit that text or
  reset it to the default.
- The backend image now installs Poetry only from packages that have been on PyPI
  for at least three days, so a hijacked release has time to be withdrawn. This
  needs a recent `python:3.14-slim`, whose pip knows `--uploaded-prior-to` with a
  number of days. `deploy.sh` pulls it by itself; before you rebuild a development
  image, run `docker pull python:3.14-slim`. With an older one the build stops
  with an error about that option.
- Nine fields that had no effect are no longer in the API: a season's weeks without
  delivery, an article's second supplier and its units for offers, harvest, packing
  boxes and markets, the abbreviation of delivery and order days, and an order's own
  last ordering day. No page showed them. Their columns stay in the database until a
  later release, but the migration empties the second supplier, and a rollback
  doesn't bring that back.
- Until this release, cancelling a subscription left its renewal in place. After the
  deploy, this lists such renewals per farm (member number, subscription number,
  start, confirmed or not). Cancel a confirmed one under "Subscriptions" and delete an
  unconfirmed one, unless the member is meant to continue:

      docker compose exec -T backend python manage.py shell -c "from django.db.models import F; from django.utils import timezone; from apps.shared.tenants.sweep import for_each_tenant; from apps.commissioning.models import Subscription as S; for_each_tenant(lambda t: print(t.schema_name, list(S.objects.filter(previous_subscription__cancelled_at__isnull=False, previous_subscription__member=F('member'), cancelled_at__isnull=True, admin_rejected_at__isnull=True, valid_until__gte=timezone.localdate()).values_list('member__member_number', 'subscription_number', 'valid_from', 'admin_confirmed'))))"

- After the deploy, the office should check the open manual corrections on the harvest,
  washing and cleaning lists. One entered to make up for the old, too low figures (see
  "Share planning") would now ask for too much.
- Before billing a delivery note that looks overdue, check whether an invoice of that
  customer already holds its goods: one that lost its invoice before this release, when
  a line of the draft was replaced, still shows as not invoiced.

### Signing in

- Where a role requires two-factor sign-in, someone who hasn't set it up is led
  through it on the login page after entering the password: scan the QR code or
  copy the key, enter a first code, save the recovery codes, then sign in with the
  password and the next code. Until now the page only showed an error. The set-up
  has to be finished within 15 minutes; after that, or after a reload, it starts
  over. A tab opened before the deploy shows the error until it is reloaded.
- The page of an invitation link calls the link invalid only when it is. After a
  dropped connection, or during an update, it offers to try again.
- The email with the sign-up code greets without a name. Until now anyone could
  have the farm send a text of their own, a link for example, to a stranger's
  address by typing it as the first name. A farm that has its own version of this
  email should take `{{ first_name }}` out of it: it stays empty now, and the next
  save of the template asks for it.

### Subscriptions

- Deleting an unapproved renewal now counts as "no renewal": the nightly job
  doesn't create it again, and its place at the delivery station is free. The
  question before deleting says so, and the previous subscription shows "no
  renewal" in the "Cancel by" column. To renew it after all, select it and click
  "Renew selected". A renewal deleted before this release comes back once more.
- An expired waiting-list offer can be sent again: "Offer again" stands beside
  "Offer expired" while there is room. It holds the place for another seven days,
  sends a new link by email and keeps the member's place in the queue. Without
  room, the list says what is full. A declined offer can't be sent again.
- A spot from the waiting list is no longer offered for a subscription whose term
  is over, or whose station no longer delivers on that day for the whole term.
- Moving a delivery and all following ones to a station with another weekday now
  plans the charges after every delivery has moved. Until now a box that changed
  the billing period with the move could be charged twice or not at all.
- "Regenerate planned charges" no longer overwrites a cancellation, joker or other
  change saved while it runs: it plans one subscription at a time, from what is
  saved at that moment. If it stops with an error, the subscriptions before it are
  already planned anew, and it can be started again.
- On farms with a single active payment cycle, a new subscription can be saved after
  going back to the choice of shares, and when a second one is added without
  reloading the page. The public registration had the same fault.
- Cancelling a subscription now ends its renewal too. An unconfirmed renewal is
  deleted, also one the office has edited, and its place at the delivery station is
  free. A confirmed one is named in the dialog, with a box already ticked to cancel it
  in the same step: it then never starts, and its deliveries and planned charges are
  dropped. Charges already issued stay. Until now a confirmed renewal went on
  delivering and charging. To keep a member who pauses or changes size, confirm the
  renewal first, then cancel the current subscription and untick the box.
- Unconfirmed renewals of additional shares that are left without a base share are
  deleted in the same step.
- A renewal whose previous subscription is cancelled can no longer be confirmed. If
  the member is to continue, create a new subscription.
- "Renew selected" renews the other subscriptions when the chosen end date lies before
  one subscription's new start, and lists that one as not renewed. Until now it
  stopped there with an error.
- "On-off" can no longer be switched on or off for a share size that has deliveries,
  future ones included. The switch also changed past ones: boxes already delivered
  could drop out of the next bill, and skipped ones could be added to it. For a new
  rule, add a new row of the same size from the Monday it applies; that is possible
  once the subscriptions on the current row end before then. Keep the farm's on-off
  setting switched on until the new row exists.
- A share type can be given jokers once its on-off sizes have ended; only a current or
  future one still prevents it.
- The deliveries page can go back from one member to all of them.

### Members

- When a member leaves, only paid cooperative shares count as "to pay back", in
  the tiles above the members list, on the member's page and in the list of their
  shares. If the payment date is entered after the exit, the payback date appears
  then, counted from the exit date; if it is removed, the payback date goes too. A
  cancelled share nobody paid for no longer blocks an erasure from the exit date
  on.
- The office can correct a wrong exit date: in the members list, the pencil in the
  row of a cancelled member opens a small dialog. The cooperative shares cancelled
  with the membership take the new date, and their payback date moves with it;
  shares cancelled earlier keep theirs. It is refused once one of those shares is
  paid back, for a date before a share transfer of the member, and while a
  subscription runs past an earlier date. With "Correct anyway" ticked, such
  subscriptions end with the week of the new exit date instead, those already
  cancelled to a later date included. Boxes up to the end of the current week stay
  and are charged, except in onboarding mode, and charges already issued stay as
  they are. A subscription that has ended doesn't start again on a later date, and
  the member gets no email.
- The payback date on the page of a member who has left no longer counts
  cooperative shares they gave to someone else.
- The office and the management can now decide deletion requests, as only admins
  could before, and export or erase a member's or reseller's personal data.
  Approving, exporting and erasing still ask for the password. For a person whose
  login has the admin role, only an admin can export the data or decide the
  request, for one with the management role only the management or an admin; until
  then a request stays in the list.
  The office email about a waiting request names the three roles; a farm that has
  edited that template keeps its own wording.
- The email sent after an erasure explains in plain words why some records are
  kept, instead of citing paragraphs that didn't fit every recipient.
- The API ignores an IBAN or account holder sent for a member record, without an
  error, and its answers no longer carry `iban_masked`, `account_owner_masked`,
  `iban_stored` and `account_owner_stored`. Change a script that used them to the
  billing profiles. The member import refuses a row that carries either, with the
  reason; bank details come in through "Import existing SEPA mandates". Empty
  columns do no harm.
- The `member` section of a person's data export no longer has the fields `iban`
  and `account_owner`. The bank details of the SEPA mandate are in the section
  `billing_profile`, as before. The export's `format_version` is now 8.
- An admin can now export or erase the personal data of a login that belongs to no
  member or reseller, such as a former employee's or an invitation nobody
  accepted: under Configuration → Users, in the dialog for changing the roles.
  Both ask for the password, and the farm's last active admin can't be erased. The
  person's name, planned days and absences in the weekly staff plan are in neither
  the export nor the erasure.
- Asking for the deletion of one's data a second time no longer withdraws a
  request that already waits for the office; the button is off until the office
  has decided. A request the office files in its place keeps the date of the first
  one, from which the month for the answer counts.
- An invitation link that is still open when a person's data is erased no longer
  works. Until now it could activate the erased login again.
- A member whose app is set to another language than the cooperative share contract
  sees the contract in the language it is in force in and can subscribe cooperative
  shares. On farms without a contract, the dialog opens without an error message.
  It shows the total in the farm's number format.
- "My data" shows the text a member agreed to formatted, without HTML tags.
- An error in the dialogs for cooperative shares and the SEPA mandate, in the
  registration, the deletion confirmation and the label editor is shown once
  instead of twice. If ticking that a signed paper form has arrived fails, the
  message gives the server's reason.
- The members list, the waiting list and the deliveries list no longer show
  checkboxes in front of the rows; they had no function.

### Share planning

- Changing a row in the long-term planning now plans its weeks anew only from the
  week after next on, as deleting it already did. This week and next week stay as
  they are, amounts changed by hand included; only a week that is new to the row
  is still filled there. To change next week, change it in the weekly share
  planning. Share types without weekly planning, such as honey, have no such page;
  for them a change still counts from next week on, or from the current week if
  saved on a Monday, and so does deleting a row. Until now a deletion left next
  week planned.
- A finalized row in the weekly share planning stays finalized when its amounts are
  corrected, a size or station added to it included. Members keep seeing the
  article, with the corrected amount, and the packing lists keep the percentages
  from when it was finalized. Until now every correction opened the row again. A
  row that was only partly finalized, or was emptied and planned anew, is still
  open afterwards.
- The weekly share planning can only be edited once the page knows how finely the
  week is planned, and offers to try again if that fails. Until now a save in such a
  moment could replace amounts planned per station, tour or day by one amount.
- A delivery station that is switched on again gets the contents planned while it was
  off, from the current week on, and its shares count in the harvest, washing and
  packing lists and in stock straight away. A week it still holds a part of the plan
  for gets the rest, an article left out there on purpose included, so check its weeks
  afterwards; a week with amounts of its own stays as it is. For a station switched on
  before this release, switch it off and on once.
- If the sizes a composed share size is packed from can't be loaded, the dialog says
  so and offers to try again. Until now saving at that moment deleted the
  composition.
- Picking an article in the dialog for the backup fills in its usual unit, which can
  be changed. Amounts there can have three decimals.
- In the weekly share planning the button for the backup shows only on rows with at
  least one amount, where a backup can be saved. A backup entered earlier stays
  reachable, also on a row without an amount; in a past week it opens read-only.
- An article added from the weekly share planning can be picked there right away.
- On the harvest list with "Round up to full PU", the total and the crates needed now
  cover the rounded amounts of both the shares and the resellers: 2 and 2 crates make
  4, not 3.
- The harvest list no longer takes off goods in storage that another packing still
  needs. Example: 60 kg are harvested on Monday for Wednesday's boxes and 50 kg on
  Tuesday for Thursday's. Tuesday's list said 0 and now says 50. What is really left
  over is still taken off. "Still in stock" shows only the free amount there, so it
  can be lower than on the stock page. Lists of past weeks show the new figures too.
- What is left over and was not counted the evening before now covers the shares on
  the harvest list first and then the resellers' orders. Until now it covered the
  shares only: with 25 kg left over and 20 kg ordered, the order column said 20 while
  the total, the crates and the phone said 0; now all say 0. The total always adds up
  both columns, so goods counted for the shares alone no longer lower it for an order.
- The washing and cleaning lists do the same as long as the packing is booked from the
  washed or cleaned goods. Where less unwashed than washed stock is left in the
  long-term storage, part of it is still taken off.
- An amount that comes out at zero no longer shows as 0 on the harvest, washing and
  cleaning lists because of a rounding error; the harvest list's team view and its PDF
  leave such a row out.
- After another storage is made the short-term harvest storage, an additional harvest
  or purchase amount can be entered for an article that already had one in the old
  storage for the same harvest day or purchase week. Until now it was refused each
  time.
- Saving a plan, a harvest or purchase and a stock count of the same article at the
  same moment should no longer make one of them fail with a general error.
- A long-term plan for a single week no longer comes back as "only odd weeks" or "only
  even weeks". Until now, extending such a row to more weeks planned only every second
  one, so check rows that were extended that way.
- When two people add the same article to the long-term planning, the second one is told
  that it is already planned. Until now it said "saved", but the weeks both had planned
  kept the first amounts.
- The help text of the harvest forecast says what happens when a size is unticked:
  amounts already planned for it stay until they are cleared in the weekly planning.
- The totals above the harvest list and in its PDF, and the station overview of farms
  that upload their share amounts, show the sizes in the farm's own order, then as S, M,
  L. Until now they could read L, M, S.
- When jasmin runs inside a host application, opening its page twice while the share
  amounts are being transferred no longer ends in an error page for the second visit.
  Uploading the same import file twice at the same moment no longer fails either.

### Packing lists and station notices

- The packing lists for boxes and for loose shares name the planned backup article
  under the article it replaces, with its own amount, unit and size: on screen, on
  the phone and in the PDF. Where stations plan different amounts, the list says
  "varies". A share size without a backup amount shows none.
- The station notice names the planned backup as well, in a smaller line under its
  article, with the organic mark where the farm uses it. Members read this notice,
  so a backup planned with an amount is now visible to them.
- Whether the station notices name the supplier of bought-in articles is a setting of
  its own now: Configuration → Commissioning, "Lists and printouts". Until now the
  setting for the member pages decided for both, and where jasmin runs inside a host
  application nobody could change it. The new setting starts with the value of the old
  one, so the notices stay as they are.
- Amounts per share show a third decimal where there is one: 0.015 kg of herbs used
  to print as 0.02 kg, so the last boxes could go short.
- The packing lists, the pickup sheets of the stations, the list in the offer email
  and the stock comparison sort umlauts with their letter ("Äpfel" before "Zwiebeln")
  and sizes as S, M, L.
- The packing list for boxes, the pickup sheets and the box counts of stations and tours
  order the share types as the members' amounts sheet and the statistics do: by sort
  order, then the smallest size, then name. Where several share types have the same sort
  order, columns can stand in a different order than before; the sort order of the sizes
  sets it.

### Delivery tours

- Planning the tours no longer loses a move when stations are placed in quick
  succession, or when the office switches the delivery day while a save is still
  running.
- A station picked up by click or keyboard on one delivery day and put down on
  another no longer moves a different station there, and no longer leads to an empty
  plan being saved for the next day opened.

### Orders

- A note typed on a new order line is saved with it, and the planned harvest,
  washing and cleaning amounts show it. Until now it was lost, and only a second
  save kept it.
- An order started on the crates tab gets the harvest, washing, cleaning and
  commissioning days shown on the page. Until now it was saved without them, and
  goods added later were planned for harvest and packing on the delivery day.
- While an order holds only crates, its days can still be changed; they are saved
  with its first article. A day it lacks takes the delivery day's default, and
  without a default the page asks for it before the order can be edited further.
- Orders started with crates that already hold articles keep their empty days. To
  correct a coming one, delete its articles, leave the crates, and enter the
  articles again.
- Deleting the last crate line of an order that holds only crates deletes the order
  too, as deleting the last article line does. The same goes for the draft of a
  delivery note or invoice that holds only crates.
- An order without any line, or with only crates while "Empties are charged" is
  off, is refused when a delivery note or invoice is made from it. Until now it got
  an empty delivery note, which closed the order for good. Empty orders left from
  before stay in the list; adding a line and deleting it again removes one.
- An order that can no longer be changed shows a customer the exact amount, 1.5
  packaging units for example. Until now it was rounded while the price was not.
- An offer ordered by the office keeps its exact amount: 3 packaging units of
  0.125 kg are 0.375 kg. Until now it was rounded to 0.38 kg, which could change
  the price, add a crate deposit, or refuse the last packaging unit as out of
  stock. Lines already saved keep their amount until they are saved again.
- Creating offers now says how many were skipped because the offer was already there,
  not enough was available, or the article has no amount per PU set.
- The forecast shows one checkbox for a share that comes in a single size, headed
  "For shares", instead of "For all" beside that size. Until now a new row ticked
  only "For all" and left the size empty.
- Saving only a note on a forecast no longer fills in planning amounts again that the
  office had emptied.
- A forecast entered after an order now plans that order's harvest, washing and
  cleaning as well, and deleting the forecast takes them back. Until now the order
  had to be saved again.
- Changing the harvest, packing, washing or cleaning day of an order while adding a
  line now moves the planned amounts of its other lines too.
- The sum row on the orders page no longer adds up kilograms, pieces and bunches:
  amounts are summed for crates only, and the net sum stays in all three tables.
- On a new line of an order, delivery note or invoice, the price follows the article
  and the unit. Until now picking another article or unit kept the price of the one
  before until the amount was typed again.

### Delivery notes

- An article added to a delivery note gets its price for the order's date, and the
  delivery note's dialog shows the price of each line. Until now such a line had no
  price and was billed at 0.
- Two lines of the same article, size and unit at different prices can be edited on
  a delivery note or a draft invoice; only a new line that repeats a listed one is
  refused.
- The delivery note PDF shows a line's discount, in a column that is there only when
  a line has one. Delivery notes already stored stay as they are.
- A finalized delivery note whose PDF was never stored, for example because the
  connection dropped while finalizing, gets it when the office clicks its PDF button.
  The PDF opens, or is downloaded if the browser blocks the new tab by then. Customers
  still read that it is not available.
- After finalizing several delivery notes, their rows show as finalized at once
  instead of only when all PDFs are made.

### Invoices

- A new invoice names the delivery date, or for deliveries on several days the
  period from the first to the last, in the PDF and in the e-invoice. Until now the
  PDF named none, and the e-invoice gave the invoice date. Invoices already
  finalized stay as they are.
- The payment QR code on new invoices follows the format banking apps expect.
  Until now a line was missing, so an app could not read it. Scan the code of the
  first invoice after the deploy with a banking app. Invoices sent before keep
  their code; the bank details printed beside it are right.
- An invoice has the payment QR code only while the farm's currency is the euro, as
  such a code can't ask for another one. Until now it asked for euros on invoices in
  CHF or USD too. Those still show the IBAN, the amount and the invoice number. The
  sample invoice in the configuration shows the same.
- The e-invoice no longer states Austria for a customer whose country is missing:
  it takes the farm's country. The reseller list has a column for a customer's
  country. A farm that has no country under Configuration → General should enter
  it before its next invoice, as the e-invoice now leaves it out instead of
  naming Austria, and a strict validator refuses it then.
- A payment reminder lists an invoice over several deliveries once, not once for
  each of its orders.
- An invoice with an article line that has no price can no longer be finalized; the
  message names the article. Enter the price, or 0, on the draft invoice first.
  Drafts made before this release are refused too.
- The email for a cancellation now says that it is one: it names the cancellation,
  the canceled invoice and the amount, and that no payment is due. Until now it used
  the invoice's text with the bank details. It has a template of its own; a farm that
  has edited the invoice email can adapt that one separately.
- The second line of a customer's invoice address (c/o, department) is printed on
  new invoices and included in the e-invoice.
- A credit line with a negative price no longer makes the e-invoice invalid: it
  states the price as positive and the amount as negative, with the same total.
- Sending or downloading several invoices at once takes an invoice over several
  orders once, not once for each ticked order.
- Invoices and cancellations need different number prefixes, and with yearly
  numbering a prefix may have at most five characters. The settings now say so when
  one is changed; until now a prefix that was too long failed later, when the
  document was made. Prefixes already stored can stay.
- Replacing an article or a crate type on a draft invoice, by deleting the line and
  adding the right one, no longer makes its delivery note count as not invoiced.
  Until now such a delivery note could be billed a second time.
- A delivery note now stays with a draft invoice as long as the draft has lines, also
  when all its own were taken off. Where only crate lines would be left for a delivery
  note of articles, or the other way round, deleting its last line is refused: add the
  right line first. Finalized without its own lines, the invoice names the delivery
  note for good, and the goods can only be billed by hand. To leave a delivery note
  out, delete the draft and create it again without it.
- In the days around New Year, the invoices page opens on the year this week's
  orders are filed under, as the orders page does. On 1 January 2027, in week 53 of
  2026, it opened on 2027 and did not show that week's invoices.
- An invoice whose VAT amounts arrive incomplete gets no PDF, and an error says so.
  Until now the PDF would have shown no VAT.

### Articles and crates

- Staff and gardener logins can still add articles for shares, other articles and
  crates, but no longer change, deactivate or delete them; the office, management and
  admin roles do that. Until now a packer could deactivate an article, and it
  disappeared from the lists.

### Suppliers

- Only the office, management and admin roles can publish an offer or take it
  back. Until now the server also accepted this from staff and gardener logins,
  although no page offered it to them.

- On farms with organic documentation, the office can download the organic
  suppliers as a PDF for the organic inspection: contact details, control number,
  and the most recent certificate with its number and validity. A search narrows
  the PDF as it does the list.

### Purchases

- On farms with organic documentation, the office can download the organic
  purchases of a chosen period as a PDF for the organic inspection, sorted by
  article and supplier: the supplier's control number, and per week the amount
  and the number of the certificate valid in that week. A purchase without one is
  marked in red. Goods in conversion are included and labeled.
- The help texts of the harvest and purchase documentation now say that saving as
  expected books the expected amount including the manual correction, as it does.
- The purchase list fills in "Amount per PU" for planned purchases from the article's
  own purchase setting, so the order amount shows without typing it each week. An
  amount the office typed on a row stays. For an article without that setting, the PDF
  prints the amount to order in kilograms, pieces or bunches instead of a dash.
- The purchase list shows a manual correction below zero. Until now its cell stayed
  empty although the total was lower.
- "Set as expected" for harvests and purchases no longer overwrites another amount that
  someone entered in the meantime: it names the article, sets nothing and loads the
  list again.
- An additional purchase for a supplier that was deleted in the meantime is refused with
  a message. Until now it was saved without a supplier.
- For scripts using the API: changing only the amount of an additional harvest or
  purchase keeps its amount per PU and its crate; sending them as null still clears them.

### Operations

- A copy of the erasure ledger fetched from the external storage by hand but not
  decrypted no longer lets an emptier ledger replace the one there. The backup
  container fetches and decrypts the ledger itself; the header of
  `backups/restore.sh` says how. The script replaces a copy it can't decrypt only
  when this server pushed it, which it now records at each push.
- The background worker (huey) can only read `backups/` now. Before, it could
  delete backups, or replace files there that run with full rights, such as
  `restore.sh`. The backup container deletes the expired backups on the server
  itself in its nightly run, by the same rule: all for 30 days, then one a week
  for a year. A failure turns its monitor in Uptime Kuma to "down". With a compose
  file of your own, change huey's mount to `./backups:/backups:ro`. After a
  rollback, expired backups stay until the next deploy.
- New and optional: `sudo ./scripts/setup_login_notice.sh`, run once on the server,
  sends a push message through ntfy for each SSH or console login, normally one per
  user and address in twelve hours. It never delays or refuses a login. The
  script's header says how to remove it.
- Error reports to GlitchTip or Sentry (`SENTRY_DSN`) no longer carry IPv6
  addresses, cache keys, which can hold an email or IP address, or the address of
  a monitor in Uptime Kuma. Performance samples are off.
- The restore drill names the farms and tables that are in the live database but
  not in the backup. A farm created after the backup is the harmless case.
- `run_periodic_tasks_now` refuses a task name it doesn't know, and ends with an
  error when a task failed. Until now it reported success in both cases.
- `rotate_field_encryption --schema` stops with an error when no farm has the given
  name, before it re-encrypts anything. Until now it ended as if it had worked.
- A login with only the staff role no longer receives the farm's bank details, the
  internal email address for orders and the addresses of the HR system in the
  background, as a gardener's already didn't. No page shows less.
- Gardeners, and resellers on their order page, can choose weeks of past years, back to
  the year the farm was set up in jasmin. Until now their selection began with the
  current year.
- On farms that import their share amounts, the market prices page no longer offers a
  member list, as jasmin keeps no members there.
- When an action fails without a reason from the server, thirteen more places, "My
  data" among them, say so in the app's language instead of an English technical text.
- When a data list, a price dialog or the dialog with a member's cooperative shares
  can't be loaded, it says so and offers to try again. Until now it looked empty, and a
  member's cooperative shares read 0, below the minimum.
- The export of all articles and crates with their prices can no longer be downloaded
  without its crates or its articles after one of them failed to load. All price
  exports say when loading failed and offer to try again.
- Configuration → Payments stores the farm's IBAN, BIC, creditor ID, creditor name and
  remittance text. Each is saved when its field is left, and all but the remittance
  text ask for the password. Invoices then show the bank account, and the SEPA file
  can be created.
- The configuration pages save only what was changed on them. Until now a page left
  open put back a setting that a colleague had changed in the meantime.
- When a price of an article or an offer is refused, the message names the column, such
  as "From 1 PU", instead of a technical name.
- The super-admin operations checklist has a new yearly item, "Yearly operator
  review": provider accounts and renewals, the emergency sheet, the checklist for
  a lost server, the contracts with the providers and the Bunny settings. The
  first reminder comes a year after this deploy, so go through it once now.
- When a list can't be loaded, the page says so and offers to try again, instead of
  looking empty. This covers the harvest, purchase, loose packing, washing and
  cleaning lists, the pickup lists and station notices, and the lists of members,
  subscriptions, the waiting list, deliveries, SEPA mandates, reseller payments,
  market prices and delivery station fees. It also covers deletion requests, charges,
  debit runs, jokers, share amounts, share imports, the stock log, the email log and a
  member's sent emails, absences, Saturday shifts, the weekly staff plan, email
  templates and consents.
- A member's page no longer says "no active subscriptions", "no deliveries", "no payment
  due" or "no mandate" while it is still loading or after loading failed. It says so,
  and the cards offer to try again. The dialog for a new subscription asks for a SEPA
  mandate only once it knows there is none, and can be saved only once that is known.
  The dialog for confirming a subscription no longer shows the mandate as missing while
  it is still loading.
- Test emails from the email settings and the email templates are limited to five a
  minute per person, as intended, both places counted together. The limit never took
  effect until now.
- The API address `/api/commissioning/share_contents/` is gone. No page used it, and it
  could change planned amounts of closed weeks. A script of your own plans through
  `/api/commissioning/harvest_share_planning/`.
- When jasmin runs inside a host application, delivery notes, invoices, offers, pictures
  and logos can be opened there once the host has done its steps in `HOST-CHANGES.md`.
  Until now these links led to an error page.
- When jasmin runs inside a host application, reloading after an update or an error
  reloads the whole page instead of ending in "page not found". The error page no longer
  shows a sign-in button of its own there.
- The PDFs of the harvest list, of the purchase list and for all stations can only
  be downloaded once everything on them has loaded. Until now a part that failed to
  load was left out without a word: a station, a delivery day, or the following
  week on a purchase list that names both weeks. A station whose own data did load
  can still be printed on its own.
- In the dialogs for adding or editing a row, the cursor stays in the field you have
  already gone to. Until now it could jump back to the first one just after the
  dialog opened, and what was typed landed there.
- When the email settings can't be loaded, the page says so and offers to try
  again. Until now it showed an empty form that could overwrite the stored mail
  server.
- When emails of a farm fail or are held back by its hourly limit, the operator now
  gets one email the next morning at 06:35, with the numbers per farm and the kind
  of error, without addresses. A farm without a mail server of its own, or in
  onboarding mode, triggers none. An email that failed because the mail server's
  name couldn't be found now shows as failed in the email log; until now it was
  missing there.
- More failures are logged as errors and so show up in GlitchTip: a write the
  database refuses because a required value is missing or breaks a CHECK rule, and
  an uploaded invoice that can't be turned into an e-invoice PDF, of which the
  plain PDF is still stored. The answers to the browser are unchanged.
- If a receipt can't be queued while an invoice is marked as paid, the payment is
  saved without an error message; the failure is in the log.
- Every deploy now installs the security fixes the distributions have published by
  that day, also when the base images haven't changed. Until now such a build could
  reuse the packages of an earlier deploy. The first build of a day takes a little
  longer and needs the Debian and Alpine mirrors; if one is down,
  `SYSTEM_PACKAGES_DATE=<day of the last deploy> ./scripts/deploy.sh` reuses that
  day's packages (the day as `YYYY-MM-DD`, in UTC). That works only while the base
  images and the backend's Python packages are the same as on that day and the
  build cache of that deploy is still there; otherwise the deploy has to wait for
  the mirror.
- A deploy now removes Docker build cache unused for 7 days, not 30, so many deploys
  in one month no longer fill the disk. The first build after a longer pause takes
  longer.
- The gateway notices a recreated backend or frontend container by itself, within
  about ten seconds. After `docker compose up -d backend` it no longer needs
  `docker compose restart gateway`; the deploy still restarts it, to load its
  configuration.
- The weekly CI run opens an issue, assigned to the repository's owner, when an
  image that runs as published (Postgres, Redis, nginx, certbot, Uptime Kuma,
  GlitchTip) has fixable HIGH or CRITICAL vulnerabilities, or when the scan failed.
  Only a changed result adds a comment, and a run that finds nothing closes the
  issue. The CI workflow can also be started by hand.
- A deploy no longer stops at a hidden question when Bunny has changed its server
  addresses since the last one.
- In tables, Cmd+A, Cmd+C, Cmd+V, Cmd+X and Cmd+Z work in number fields on a Mac,
  and an amount pasted with a thousands separator, "1.234,56", is accepted. An empty
  required field says so in the app's language.
- The server refuses three changes the pages never offered: another weekday for a
  delivery day in use, another rhythm for a payment cycle in use, and deleting a
  billing profile, which would take the SEPA mandate with it.

### Appearance

- Green text is a little darker and the small print in a table's sum rows takes the
  color of the sum, so both are readable on colored rows. Screen readers now name the
  harvest list's checkbox for rounding up to full packaging units.
- Every device now shows the app in the same font, Inter, which comes with jasmin.
  Until now the pages used the font of the device's own system.
- The sections of the configuration menu can be opened and closed, as in the other
  menus. The current page's section opens by itself.
- A share type and its size are written the same way everywhere, with a space:
  "Gemüse M" in tables, selections, charts, payment plans, import previews, packing
  lists and their PDFs. Descriptions of charges already planned keep the old form. A
  browser tab still open from before the deploy shows a full, half or single size by
  its code (FULL, HALF, ONE_SIZE) in some of these labels until it is reloaded.

### Prices

- The crate price export for a date now holds the price each crate has on that date.
  Until now it listed every price a crate ever had.

### Staff

- The weekly plan shows an employee's planned hours beside the weekly hours
  without green or red: a shift counts eight hours, so most part-time hours could
  never match.

## v2026.12.31

### Before or after deploying

- Uptime Kuma moves to version 2.5.13; the deploy pulls it. An instance that already
  watches something converts its data on the first start, which can take a
  while: back up its volume first, as going back to version 1 needs it, and
  don't restart it before its log says "Listening on" for the server.
- A migration clears the rejection reasons and cooperative-share notes of
  members already erased, and the second copy of the address in the email log
  of registration codes. It can't be reversed.
- The first night after the deploy also clears the organic control number of
  resellers already erased, and deletes those organic certificates of theirs that
  no longer prove a purchase, and clears the notes on their orders, delivery
  notes and invoices and on the planned amounts of their order lines, the
  copies of an order line's note on the other planned, additional, harvested
  and purchased amounts of its day and in the stock log, and the notes on
  purchases from them (below). None of it can be reversed.
- A migration clears the notes of past planned harvests whose order line was
  deleted: they lead back to no customer. The amounts stay. It can't be
  reversed.
- The first night after the deploy erases the applicants rejected more than six
  months ago, and the trial members whose trial ended more than six months ago
  without them joining (below). It can't be reversed. Whoever should stay
  needs something open before the deploy: a rejected applicant a re-opened
  application, a trial member a place on the waiting list, a request for
  cooperative shares or a fresh invitation.
- The cleanups of the email log, finished background jobs, abandoned share
  imports and offer PDFs now cover deactivated tenants too. Their first runs
  after the deploy delete what is past its retention period there. It can't be
  reversed.
- The first night after the deploy deletes the failed sign-ins older than 7
  days in every tenant, deactivated ones included (below). It can't be
  reversed.
- The first night after the deploy also deletes the following in every tenant,
  deactivated ones included (below). None of it can be reversed.
  - The IP addresses on deletion requests that were rejected, replaced by a newer
    one or never confirmed more than 90 days ago, and the whole request when that
    was more than three years ago.
  - The personal data of inactive suppliers the farm last bought from more than
    ten full calendar years ago: in 2015 or earlier while it is 2026, in 2016 or
    earlier in 2027. Set a supplier that should stay to active before the deploy.
  - The SEPA files of billing runs and the PDF and XML files of invoices and
    delivery notes from those same years, those of an unpaid invoice included.
    Whoever still needs one, for a tax audit for instance, downloads it before
    the deploy.
- Backups are deleted once they are a year old, on the server and on the external
  storage; until now the server kept one a month for good and the external storage
  every one. Only the newest dump and the newest media archive on the server stay
  at any age. Copy a backup elsewhere
  before the deploy if it is older than that and should stay, and ask your tax
  adviser first if you counted on the monthly ones as your ten-year archive: the
  records themselves stay in the live database. The off-host user of
  `RCLONE_REMOTE` needs the right to delete: while a delete is refused, the
  backup monitor turns "down" every night with "off-host push or cleanup
  failed", and `docker compose logs backup` says which of the two it was.
- A migration cleans the formatted texts already stored: pickup instructions of
  station days, share size descriptions, and each farm's privacy policy and
  legal-notice text. Whatever the editor can't write goes: embedded styles,
  forms, images, positioning. It can't be reversed except from a backup; texts
  written in the editor, this one or the earlier one, look as they did.
  Consent documents are not touched: their text stays as members agreed to it.
  Deploy at a quiet moment: the migrations of this release run while the old one
  still serves, and miss a text saved or an erasure approved in those minutes.
  Save such a text once more afterwards, and approve no erasure until the
  deploy is through: one approved in between leaves the member's rejection
  reasons and the notes on their cooperative shares and deliveries behind, and
  nothing clears them later.
- The worker can check every morning at 06:40 that the platform's mail account,
  which carries every operator alert, still accepts its login. In Uptime Kuma
  add a push monitor `smtp` (interval 93600 seconds), put its URL into `.env` as
  `KUMA_PUSH_SMTP_URL` and run `docker compose up -d huey`; while it is empty,
  nothing is checked. Give Kuma a second notification channel that doesn't use
  this mail account, or the alert about it is lost with it. The weekly health
  digest comes every Monday at 07:00: when it is missing, other alert mails may
  not arrive either.
- The gateway's content security policy allows images only from the farm's own
  host and the map's tile servers (`*.tile.openstreetmap.org`), on the
  super-admin host only from the host itself. A fork that shows images from
  another host adds it to `img-src` in `nginx/security_headers.conf`. After the
  deploy, load a station's map once on a tenant host and check that the tiles
  appear. After a rollback to the release before this one, a station photo
  given as a link to another site doesn't show.
- The gateway answers `/.well-known/security.txt` on the apex and the tenant
  hosts with the address for security reports, valid for 360 days from its last
  start. A fork that runs changed code puts its own contact into
  `nginx/render_config.sh`.
- Whoever runs a deployment of their own: the default privacy text and the
  record of processing activities name the hosted platform's providers. The
  README lists where to put yours ("Running your own deployment").
- The backend talks to Postgres through psycopg 3 instead of psycopg2; the
  deploy builds it into the image. A fork's own code that imports `psycopg2`
  moves to `psycopg`, and a fork with its own backend Dockerfile installs with
  `poetry install --without dev --with production`.
- `./scripts/update.sh` lists incoming changes to the deploy, the server setup
  and the CI workflows, and deploys them only after a "y". The update that brings
  this release still runs the old script; the question comes from the next one on.
- The backend and the worker no longer print the Redis password when they
  start. Until this release it went into the server's journal at every start:
  set a new `REDIS_PASSWORD` in `.env` once this release runs, and deploy again.
- The backend writes no access log any more. Every request is in the gateway's
  log (`docker compose logs gateway`), with its duration and the client's
  address. That log now writes `<token>` in place of the token of a mailed link
  (invitation, password reset, waiting-list offer, deletion confirmation) and
  `<email>` for an address searched in the email log, and the frontend
  container no longer logs page requests. Lines written before this release
  still hold usable links until the journal drops them; nginx's error log keeps
  the full request line of a request that failed. Each line now ends in `rid=`,
  the request id the backend writes on its own log lines, and `xff=`, the
  `X-Forwarded-For` header as it arrived: adjust a tool that reads the end of
  the line. Downloads of stored files (invoice PDFs, SEPA files, pictures) are
  logged too, without their link's token; until now only refused ones were.
- The gateway answers only `/health/` and `/health/ready/` as health probes. A
  monitor that calls another path below `/health/` has to move to one of the
  two.
- A login with the management role gets everything the office has from this
  release on (below): members and their bank details, payments, invoices,
  statistics. Before deploying, check under Configuration → Users who holds the
  role, and take it from whoever shouldn't.
- The frontend runs on React Router 8. A fork's own pages that use only `Routes`,
  `Link` and the hooks stay as they are; one with a data router (loaders,
  actions) checks React Router's changelog for version 8 first.
- Applicants who registered before this release have their subscription choice
  only as a "[Subscription intent]" line in the member's note (below). Enter
  those subscriptions by hand as before; nothing converts them.
- A server set up with `scripts/bootstrap-server.sh` from this release on
  reboots by itself at 23:35, the server's own time, in a night a security
  upgrade needs it (a new kernel, glibc or openssl); the containers come back
  on their own after a minute or two. A server already running gets the same
  with one command, as root:
  `printf 'Unattended-Upgrade::Automatic-Reboot "true";\nUnattended-Upgrade::Automatic-Reboot-Time "23:35";\n' > /etc/apt/apt.conf.d/52jasmin-auto-reboot`.
  With the server's clock on UTC that is before the nightly jobs (02:15 to
  07:00 in `TIME_ZONE`) and the backup (02:00 UTC). Pick another time if the
  server's clock isn't UTC or `BACKUP_SCHEDULE` moved the backup, and the
  reboot would fall among them. When the backup container comes back after
  such a reboot it writes one extra dump and media archive, since the last
  ones are then more than 20 hours old.
- A server set up with `scripts/bootstrap-server.sh` from this release on also
  gets Docker's own updates by itself (engine, containerd, runc, compose), new
  major versions included; until now they had to be installed by hand. All
  automatic upgrades are installed at 23:05, the server's own time, instead of
  between 06:00 and 07:00, because an upgrade of the Docker engine restarts
  every container: a minute or two of outage in such a night. Don't deploy or
  restore between 23:00 and 23:40. If Docker doesn't come back after an
  upgrade, only a check from another machine reports it. A server already
  running gets the same in a quiet hour, by hand the first time, as that can be
  a jump over many versions. Note the versions first (`docker version`), then
  as root:

      apt-get update && apt-get install --only-upgrade docker-ce docker-ce-cli docker-ce-rootless-extras containerd.io docker-buildx-plugin docker-compose-plugin

  Once `docker compose ps` shows everything healthy, still as root:

      printf 'Unattended-Upgrade::Origins-Pattern { "origin=Docker"; };\n' > /etc/apt/apt.conf.d/53jasmin-docker-updates
      mkdir -p /etc/systemd/system/apt-daily-upgrade.timer.d
      printf '[Timer]\nOnCalendar=\nOnCalendar=23:05\nRandomizedDelaySec=0\n' > /etc/systemd/system/apt-daily-upgrade.timer.d/90-jasmin.conf
      systemctl daemon-reload && systemctl restart apt-daily-upgrade.timer

  The restart of the timer can start an upgrade run at once, hence the quiet
  hour. Pick another time if the server's clock isn't UTC or `BACKUP_SCHEDULE`
  moved the backup. To hold a Docker version back, or after going back to an
  earlier one: `apt-mark hold docker-ce docker-ce-cli containerd.io docker-compose-plugin`;
  without it the next night installs the newer version again.
- `docker-compose.yml` defaults `TIME_ZONE` to `Europe/Berlin`, as the settings
  do; it used to default to UTC. A server whose `.env` sets `TIME_ZONE` is not
  affected. One that doesn't moves to Berlin time with this deploy: the nightly
  jobs run at the hours their schedules name, one or two hours earlier than
  before, and "today" changes at midnight there instead of at 01:00 or 02:00.
  To stay on UTC, set `TIME_ZONE=UTC` in `.env` before deploying.
- `scripts/deploy.sh` builds the new images under the release's own tag and
  moves the tag the services run only after the migration trial and the
  pre-deploy snapshot have passed, the trial now first. When either fails,
  nothing has changed: a container restarted afterwards still comes up on the
  release that was running. A bare `docker compose build` moves that tag at
  once, so deploy with the script. The migrations then run on the live database
  while the release before still serves, so the API is down only while the
  containers are replaced. A migration that fails there stops the deploy with
  that release still running; deploy again once the cause is gone.
- `deploy.sh` stops when `.env` holds a secret shorter than 32 characters, and
  names the variables only. Rotate each the documented way, never by
  overwriting a key that data or backups were sealed with;
  `ALLOW_SHORT_SECRETS=1 ./scripts/deploy.sh` (or `update.sh`) deploys before
  the rotation is done, with a warning. It also warns when `.env` is readable
  by more than its owner (`chmod 600 .env`) and goes on; its warning about a
  `$` in a value no longer prints the line. A `CHANGE_ME` placeholder stops the
  deploy in lower case too.
- GlitchTip gets a Redis of its own (`glitchtip-redis`, on a network without
  the database) and no longer the app's Redis password. An instance already
  running GlitchTip loses the events queued at that moment, once. What
  GlitchTip kept in database 2 of the app's Redis stays there; once GlitchTip
  runs on its own, remove it with
  `docker compose exec redis sh -c 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli -n 2 flushdb'`
  (the app uses database 0 only).
- Uptime Kuma leaves the app's network for `monitoring-net`, which the deploy
  creates. It no longer reaches `backend`, `frontend`, `gateway`, `postgres` or
  `redis` by name: a monitor on such an address turns "down", so point it at
  the public URL, `https://<domain>/health/ready/`, before the deploy. The push
  URLs (`http://uptime-kuma:3001/…`) and a monitor on
  `http://glitchtip-web:8000/_health/` stay as they are. Before the deploy,
  check that a container on another Docker network reaches the public address:
  `docker run --rm nginx:1.31-alpine wget -qO- https://<domain>/health/ready/`
  prints the readiness answer. If it times out, Kuma would report the hosts
  that point straight at this server as down. A service of your own that
  reports to Kuma joins `monitoring-net`; one that also listens on a port
  should not, as Kuma could then reach it.
- The frontend container runs with only the Linux capabilities nginx needs. A
  fork that starts more in it, or mounts files into it that root doesn't own
  and others can't read, may have to extend `cap_add` in `docker-compose.yml`.
- The backup writes a dump or media archive as `<name>.partial` and gives it
  its name once it is verified, so a file cut short by a crash no longer counts
  as a backup. A `.partial` a killed run left is removed by the next night's
  run.
- With `RCLONE_REMOTE` set, the erasure ledger takes in the off-host copy's
  entries before it replaces that copy, a host without a ledger starts from
  the off-host one, and a restore takes them in before it replays the ledger.
  While the remote can't be read, no ledger is written on a host without one
  and none is pushed; the backup log says so and the backup monitor turns red.
  A rebuilt server therefore needs `rclone.conf` in place before the backup
  container starts, or it reports that error until then. The error names the
  commands for both cases: starting a ledger from the database alone while the
  remote can't be reached, and moving a copy whose key is lost aside, which no
  run replaces by itself. After a change of `BACKUP_ENCRYPTION_KEY` the copy
  this host pushed last is replaced as before.
- The command that unpacks a media archive (step 3 in the header of
  `backups/restore.sh`) runs tar as the service's own user. The one documented
  before, with `--user root`, could not write into the media volume.
- The app's own super-admin allowlist (`SUPER_ADMIN_ALLOWED_IPS`) refuses every
  address when the list is set and no entry in it is valid. Until now such a
  list switched the check off and left the gateway's allowlist alone.
- A farm's mail no longer logs in with the platform's own mail account
  (`EMAIL_HOST_USER` / `EMAIL_HOST_PASSWORD`), which carries the operator
  alerts. Until now a farm whose email settings named the platform's
  `EMAIL_HOST` and `EMAIL_PORT` and stored no username and no password sent
  with that login, under any sender address it entered. Such a farm now sends
  without a login: the mail server refuses its mail, its test email fails, and
  nothing goes out until it enters a mail account of its own. Before deploying,
  list the tenants that have a host and no stored login, and look for the
  platform's `EMAIL_HOST` among them:

      docker compose exec -T backend python manage.py shell -c "from apps.shared.tenants.models import TenantEmailConfig as C; print(list(C.objects.filter(smtp_username__isnull=True, smtp_password__isnull=True).exclude(smtp_host__isnull=True).exclude(smtp_host='').values_list('tenant__schema_name', 'smtp_host')))"
- After deploying, list the members whose record still holds bank details that
  differ from their SEPA mandate, or who have no mandate at all (below: bank
  details are now only those of the mandate):

      docker compose exec -T backend python manage.py report_member_record_bank_details

  It prints member numbers with masked IBANs and changes nothing. Where a member
  entered the other account to move their debit, the office records a new
  mandate for it from the members list.
- A migration allows only one additional purchase without a supplier per
  article, unit, size, storage and week. It stops where two such rows already
  exist, which only two requests at the same moment could have made; the
  deploy's migration trial then fails before anything changes and names the
  doubled row. Delete the surplus one in that tenant's shell
  (`AdditionalTheoreticalPurchase.objects.get(pk=…).delete()`), not in SQL, so
  that its planned stock movement goes with it, then run
  `reconcile_current_stock --fix` for the tenant and deploy again.
- `scripts/restore_drill.sh` unpacks the media archive the way a real restore
  does, in the app's image as its own user, into a docker volume it removes
  again. It therefore needs the huey container (running or stopped) and room
  in docker's storage for one unpacked copy of the media, no longer under
  `$TMPDIR`. Without that container the log reports the erasure replay and the
  media archive as skipped, which means unverified. The ops checklist's drill
  item says so after the deploy.
- `scripts/restore_drill.sh` also checks that the app's keys open the restored
  data: it decrypts every encrypted value with `FIELD_ENCRYPTION_KEY` and
  verifies every finalized invoice's hash with `INVOICE_HASH_KEY`, and fails
  when one doesn't fit. By default it takes the running app's keys. After
  deploying, run it once with the copies from the password manager, the ones a
  rebuilt server would depend on:

      ( read -rsp 'BACKUP_ENCRYPTION_KEY: ' BACKUP_ENCRYPTION_KEY; echo
        read -rsp 'FIELD_ENCRYPTION_KEY: ' OFFSERVER_FIELD_ENCRYPTION_KEY; echo
        read -rsp 'INVOICE_HASH_KEY: ' OFFSERVER_INVOICE_HASH_KEY; echo
        export BACKUP_ENCRYPTION_KEY OFFSERVER_FIELD_ENCRYPTION_KEY OFFSERVER_INVOICE_HASH_KEY
        ./scripts/restore_drill.sh )

  The log says for each key where it came from. A backup from before a rotation
  of the field key needs the retired key too, and an invoice hash key that was
  ever rotated needs its fallbacks ("Keys" in the script's header), so a drill
  can now fail for that reason.
- After a rotation of `FIELD_ENCRYPTION_KEY`, keep the old key in the password
  manager: backups from before the rotation hold values only it decrypts. The
  restore procedure in the header of `backups/restore.sh` has a new step 5
  that checks the keys before the app starts and says what to do with such a
  backup.
- The readiness probe at the end of `scripts/deploy.sh` and
  `scripts/rollback.sh` verifies the certificate. With an expired certificate,
  or one for another name, the script reports "HTTP 000" and exits 1, where it
  reported ready before. Let's Encrypt sends no expiry emails any more: give
  the HTTPS monitors in Uptime Kuma their certificate-expiry notification.
- After `backups/restore.sh` has swapped a restored database in, backend and
  huey refuse to start on it until the erasure replay it prints has run for
  real (a `--dry-run` doesn't count), and `scripts/deploy.sh` and
  `scripts/rollback.sh` stop with that message. Run the replay before `docker
  compose up -d backend huey`, as the restore procedure says; a `docker
  compose up -d` given earlier waits without an answer, and `docker compose
  logs backend` says why. A restore without a ledger
  (`ALLOW_MISSING_GDPR_LEDGER=1`) is not held back. The mark is a comment on
  the database; step 4 in the header of `restore.sh` has the command that
  removes it by hand. The printed replay reads the ledger from its file
  (`--ledger /backups/gdpr-deletion-ledger.jsonl`), no longer through a pipe: a
  real run that gets nothing on stdin now stops and leaves the database
  closed, since a failed `cat` looks the same as an empty ledger.
- The backup container takes no database dump when it starts while the
  database holds no tenant, as on a new or rebuilt server before its restore:
  that dump went off-host under a newer name than every real one. The nightly
  run and the pre-deploy snapshot are unchanged and dump whatever the database
  holds: restore a rebuilt server before its first nightly run, or leave
  `RCLONE_REMOTE` empty until then. A new instance gets its first dump with the
  next nightly run, or at once with `docker compose exec backup
  /usr/local/bin/backup.sh now`. A start that can't read the tenants, because
  the database isn't answering yet, takes no dump and sends no heartbeat to the
  backup monitor; the nightly run reports.
- The backend and the worker also write their log lines to one file per day on
  the logs volume, and the nightly backup run keeps an encrypted copy of each
  finished day in `backups/logs/` and, with `RCLONE_REMOTE` set, under `logs/`
  on the remote, until the day is a year old. The journal, which a flood at the
  gateway can push the same lines out of and which is lost with the server,
  stays as it is.
  - With a remote, its credentials have to be allowed to list and delete below
    `logs/` too, not only beside the dumps and media archives (above). Of the
    files there, only ones named `app_*.log.gz.gpg` are deleted, once their day
    is a year old.
  - The morning after the deploy, `docker compose exec backup ls /backups/logs`
    shows the first copy, and `docker compose run --rm --entrypoint rclone
    backup lsf <remote>/logs` the same on the remote.
  - The backup monitor in Uptime Kuma also turns "down" with "app log copy
    failed": a copy or a push failed, a day's file reached its limit of 200 MB,
    or the app wrote no file. `docker compose logs backup` says which.
  - The days are UTC. The command that reads one is in the "App log copy"
    section of `backups/backup.sh`.
  - After a rollback to the release before this one, the last day's file waits
    on the logs volume in plain text until the next deploy.
- The server's journald settings name their rate limit. The values are
  journald's defaults, so nothing changes; until the file has them, every
  deploy prints a warning. On a server already running, once as root:

      printf '[Journal]\nStorage=persistent\nSystemMaxUse=4G\nMaxRetentionSec=1year\nRateLimitIntervalSec=30s\nRateLimitBurst=10000\n' > /etc/systemd/journald.conf.d/90-jasmin.conf && systemctl restart systemd-journald
- `scripts/rollback.sh` no longer stops when a container of the earlier
  release fails to start. It still recreates the gateway and probes readiness,
  then says that the switch did not finish, what to look at and which command
  finishes it, and exits 1.
- `DJANGO_SUPERUSER_PASSWORD` is needed only until the first super-admin
  exists. The deploy's closing notes and the backend's start log say so while
  it is still set, and the start log names the super-admin it still signs in.
  Sign in, change that password, then empty the line in `.env`.
- `scripts/bootstrap-server.sh` writes its SSH hardening as
  `00-jasmin-hardening.conf`, so no other drop-in is read before it, and stops
  with an error unless sshd itself reports password and root login as off. On
  a server set up earlier, run `sudo sshd -T | grep -Ei
  'passwordauthentication|permitrootlogin'`; if either line doesn't end in
  `no`, re-run the script as root (it replaces the old `99-…` file).
- With the origin gate on (`BUNNY_ORIGIN_SECRET`), `nginx/bunny_edges` is
  mounted writable into the gateway, which fetches Bunny's edge list itself
  every 12 hours (below). After the deploy, run `docker compose exec gateway sh
  /etc/nginx/refresh_bunny_edges.sh` once: it prints one line with the number
  of edges when the gateway reaches Bunny's API, and an error when it doesn't.
- The breach runbook (`docs/gdpr/breach-runbook.md`) now has the operator's
  24-hour notice to each affected farm with its text, the commands that
  contain an incident, one ordered list of every credential with what to revoke
  at the provider first, and a section for a provider's own breach. Print the
  new version for the offline incident file, with the list of each farm's
  data-protection contact. After a leak of the secret key,
  `rotate_django_secret` says to leave the fallback empty, and
  `rotate_email_creds` says to change the password at the mail provider first.
- A farm with a privacy text of its own adds the paragraph on the map tiles
  (below: the delivery-station map); the built-in text has it.
- A mail configuration stored with neither STARTTLS nor SSL keeps sending
  unencrypted, password included; the API only refuses new ones (below). List
  such tenants, and have each pick its port again on the email settings page,
  which switches it to STARTTLS (587) or SSL (465):

      docker compose exec -T backend python manage.py shell -c "from apps.shared.tenants.models import TenantEmailConfig as C; print(list(C.objects.filter(smtp_use_tls=False, smtp_use_ssl=False).exclude(smtp_host__isnull=True).exclude(smtp_host='').values_list('tenant__schema_name', 'smtp_host', 'smtp_port')))"
- Postgres starts with room for more table locks
  (`max_locks_per_transaction=256`) and logs less about failed statements
  (below), so the deploy restarts it once. The sites answer with errors for some
  seconds longer than usual, and a background job running at that moment (a bulk
  mail, a planner run) is cut off: deploy at a quiet time. With the default, the
  nightly dump and the dump before a deploy would have failed at about 45 farms
  (an estimate). On a server already on Postgres 18 whose dump fails with "out
  of shared memory", check out the new compose file, run `docker compose up -d
  --no-deps --wait postgres`, then `./scripts/deploy.sh`; never do this while
  `deploy.sh` says the data still has to be copied to Postgres 18.
- The nightly invoice check also reports a finalized invoice whose hash is
  missing. There should be none. Count them per farm before deploying, because
  each one is mailed to the operator every night from then on:

      docker compose exec -T backend python manage.py shell -c "from django.db.models import Q; from apps.shared.tenants.sweep import for_each_tenant; from apps.commissioning.models import InvoiceReseller as I; for_each_tenant(lambda t: print(t.schema_name, I.objects.filter(is_finalized=True).filter(Q(document_hash__isnull=True) | Q(document_hash='')).count()), include_inactive=True)"
- `scripts/deploy.sh` and `scripts/rollback.sh` name the data volume an earlier
  Postgres upgrade left behind, on every run until it is removed. It is a full
  copy of the database that still holds everyone erased since. Once Postgres 18
  is confirmed: `docker volume rm jasmin-platform_postgres_data`.
- `backups/restore.sh` ends with a list of what the restore undid for each
  farm, to pass on before the app starts again, and its header has it as a step
  of its own: direct debits the bank already has would be collected again by
  the next billing run, invoice and delivery-note numbers given out since the
  backup are given out again, and payments marked since are open. It names the
  exported billing runs and the finalized invoices and delivery notes concerned,
  by farm, read from the replaced database; copy the list before closing the
  terminal. It also prints the command that lists the files written since the
  backup, for when that database is gone.
- The super-admin allowlist works with IPv4 addresses only: a visitor over IPv6
  reaches the gateway under Docker's own address (172.x.0.1). Never allow that
  address. Publish no AAAA record for a host that points at this server: the
  apex, the super-admin host and, without a CDN in front, the tenants' hosts.
  `dig +short AAAA <host>` should print nothing.
- Over TLS 1.2 the gateway accepts only ECDHE with AES-GCM or ChaCha20. Every
  browser the app supports has them; a very old monitoring client may not. Open
  one tenant host after the deploy: with a CDN in front, that checks its
  connection to the server.
- The ops checklist's instructions for the Redis password, the field encryption
  key and the Postgres upgrade are corrected. A Redis rotation recreates only
  `redis`, `backend` and `huey`, then restarts the gateway. The old text told
  whoever runs GlitchTip to add two of its services to the command; one of them
  doesn't exist, so the command stopped there.
- Friendly Captcha, off unless `FRIENDLY_CAPTCHA_ENABLED` is set, uses its EU
  servers in Germany, in the browser and for the backend's check. Nothing to do
  while it is off. `FRIENDLY_CAPTCHA_VERIFY_URL` is no longer read; delete it
  from `.env` if it is there. The EU servers need a Friendly Captcha plan that
  includes them (Advanced or Enterprise) and have to be enabled for the
  application in its dashboard. Whoever has the captcha on already does both
  before deploying, and leaves the global endpoint enabled until the deploy is
  through: without the EU one, every login, registration and password reset is
  refused after the deploy; without the global one, before it. A login page left
  open over the deploy may need a reload. Turn the captcha off before rolling
  back to an earlier release, whose widget the gateway's policy then blocks.

### Behaviour changes

- A delivery station's photo link shows in the member's station dialog as a
  link, "Open photo", no longer as the picture itself: until now each member's
  browser loaded it from the linked site as soon as the dialog opened. Uploaded
  photos show as before; upload one where members should see the picture at once.
- The subscription an applicant picks while registering becomes a subscription
  to confirm, like one a member orders: it shows among the subscriptions
  awaiting confirmation, holds its place at the station, and the applicant sees
  it on their page. Until now the choice was a line of ids in the member's
  note for the office to type in. When the size or the station is full by the
  time the registration is sent, the subscription joins the waiting list and
  the closing page says so; without a waiting list the registration is refused
  with that message and the applicant picks another. Rejecting the applicant
  rejects the subscription and frees its place.
- A confirmed subscription that hasn't started can be withdrawn: the cancel
  dialog also takes the Sunday before its first week. The subscription then
  never runs, with no delivery and nothing to pay, and keeps its dates in the
  list beside the cancellation date. Until now the earliest end was the first
  week's Sunday, so a renewal a member took back before it began still
  delivered and charged one week.
- An invoice's payment terms count from the day it is finalized, or from its
  date when that is still ahead. Until now they always counted from the
  invoice's date, the delivery day, so an invoice finalized three weeks late
  with 14 days' terms went out overdue and could be reminded at once. An early
  payment discount runs from the same day. A finalized invoice and its
  e-invoice state both as dates ("payable by 18.01.2027", "on payment by
  11.01.2027: 2% early-payment discount"); a draft still states the days.
  Invoices already finalized keep their due date, and their PDF stays as it
  was stored.
- The management role (a cooperative's board) includes the office: it opens and
  edits every page the office does, the cultivation pages too, and keeps the
  economics pages to itself. Until now it could read the crew's pages without
  edit buttons. The users, the configuration and erasure requests stay with the
  admin.
- Erasing a member also clears why an application of theirs was declined, and
  the notes on their cooperative shares.
- The personal data of rejected applicants, and of trial members who never
  join, is erased six months after the rejection or the end of the trial, and
  after ten years if they were charged for anything, paid for a cooperative share
  or had a regular subscription. A trial member without a subscription counts
  from their admission, and nobody earlier than six months after they or their
  last subscription were entered. Undecided applications, applicants invited again, trial members on
  the waiting list or with cooperative shares requested, and lenders stay, and
  nobody is erased this way in onboarding mode.
- A cooperative share that was requested but never confirmed or paid no longer
  blocks erasing a person once it, or their application, was rejected or
  cancelled; the erasure deletes it. One whose money was paid back doesn't block
  either.
- At a farm that has never collected a charge through jasmin, a planned charge
  stops blocking an erasure six months after its period began.
- "Canceled" in the member statistics counts memberships only, no longer trials
  and applications.
- Members no longer see the office's note on a delivery pause, and resellers no
  longer the office's note about them.
- A member's login reads less of a delivery station from the API: its name,
  address, map position, info, picture and whether it is self-service, and for
  the stations the member collects from also the access code, the contact's name
  and phone and the messenger link. The host's e-mail addresses, phone numbers
  and VAT ID and the fees the farm pays the station stay with the staff.
- A reseller's login no longer receives the office's note on an order or an
  invoice, nor the name of the staff member who created an invoice or a delivery
  note. A member who also packs or gardens no longer gets the office's notes on
  their own payment details.
- The public list of share sizes no longer says how a size is packed, what its
  articles add up to or how long its subscriptions run, and the API no longer
  returns the link token of a waiting-list offer.
- A forced membership exit also ends a subscription that was already cancelled
  to a later date, on the exit's date. Cancelling a base share ends an additional
  share that was under notice to a later date with it.
- A membership can no longer end before a subscription that is under notice
  has ended: the member's own cancellation, the office's without "Cancel
  anyway" and a transfer of all cooperative shares are refused with the date
  the subscription runs until, which is the earliest exit date. An exit in the
  subscription's last week or later goes through, and the office's "Cancel
  anyway" still ends the subscription with the membership.
- A reseller customer can no longer change the company name, first and last
  name, address, ZIP code and city in "My data" once they are in use, for
  example in an order, as the office can't either: the fields are greyed out
  there, and the API answers 409 `reseller.field_locked`. Until now a customer
  could, and every delivery note of theirs then showed the new name and address.
- A week of the staff plan that is over can no longer be changed: its grid is
  read-only for the office too, nothing is copied into it, and its Saturday
  shift keeps its crosses. It can still be copied from. Until now, an edit of
  a past week deleted the entries in rows a category had lost since.
- Formatted texts keep only what the editor writes (headings, bold, italic,
  underline, strike, lists, colours, links): pickup instructions, share size
  descriptions, consent documents, the privacy policy and the legal-notice text
  are cleaned when saved, and the pages that show them to members drop
  everything else too, images included. Until now the API stored any HTML, and
  a text sent to it directly could cover a member's page with an invisible link
  or load an image from another site.
- A station's info text shows in the member's station dialog as typed, with its
  line breaks; until now it was read as HTML, which swallowed line breaks and
  characters like "<".
- Lists written with the earlier editor show their bullets as bullets on the
  member pages, not as numbers.
- Finalizing and deleting invoices and delivery notes, and finalizing offers,
  ask first: a small question on the button says how many documents it covers
  and what can't be changed afterwards. Of the buttons for selected invoices
  and delivery notes, "delete" is now the red one and "finalize" the plain one,
  as in the rows.
- Shortening the week range of a long-term plan row clears the planning of the
  weeks it drops, except this week and the next. Until now those weeks kept
  their amounts, planned harvest and stock movements.
- A new forecast no longer takes its amount per share from a long-term plan row
  of another unit or size.
- The harvesting list shows a forecast's bed number and note when the forecast
  has no plot.
- In the weekly staff plan, a deactivated employee gets no new shifts: copying
  a week leaves their cells out, and a save refuses a new cell for them. The
  shifts a week already holds stay until someone removes them.
- A change in the weekly staff plan is refused when someone else changed that
  week in the meantime, a Saturday shift included: the page says so and loads
  the week again. Until now the later save deleted the other change unseen. A
  tab left open through the deploy keeps saving the old way until it reloads.
- The API refuses a JSON request over 5 MB with status 413, where it used to
  accept 50 MB and parse it in memory. No page sends that much; file uploads
  keep their 50 MB.
- Erasing a member also clears the office's notes on their deliveries. A
  migration clears them for the members erased before.
- A member whose confirmed loan isn't paid back yet can't be erased, on request
  or by the nightly sweep: the farm repays it to their name and account. The
  erasure dialogs name the loan as the reason.
- Erasing a reseller also removes their organic control number, and their organic
  certificates once ten years have passed since the end of the year the farm
  last bought from them. A reseller's data export now holds both, with their
  payment terms.
- Erasing a reseller also clears the notes on their orders and invoices and on
  the lines of their orders, delivery notes and invoices, finalized ones
  included, the notes on purchases from them, and the copies of an order line's
  note on the harvesting, purchase, washing and cleaning lists, on documented
  harvests and purchases and in the stock log; the approval dialog lists them.
  Copies are found by the exact text on the same article, unit, size and day,
  so the same words written there by the office go too. An invoice's
  correction reason stays: it is part of the sealed invoice. A note written
  on an erased reseller's document afterwards is cleared the following night.
- An order line's note stays with its line. Saving a row of the harvesting or
  purchase list or of the documentation pages no longer copies it onto the
  other planned amounts, the harvest or purchase, the stock log or the CSV
  export; the pages still show it. A note changed after the harvest day shows
  on that day's list too, and a line deleted after its day leaves its planned
  amount without a note, also one the office wrote there.
- A reseller who also hosts a delivery station keeps the contact data the
  station runs on when they are erased: name, address, phone numbers, email
  addresses, VAT ID and bank details. The email address for orders goes. The
  erasure dialogs say so before and after, and the person gets a confirmation
  mail of its own that names what stays, "Löschung abgeschlossen,
  Kontaktdaten bleiben" under the email templates. A farm that wrote its own
  text for the usual confirmation mail may want to adapt this one too. Until
  now the mail said everything was removed, and the address for orders stayed
  too.
- A farm's last active admin can't be erased: approving the request answers
  that one active admin has to remain, and the request stays open until another
  admin exists. Until now the erasure deactivated the login and left the farm
  without an admin.
- The mail that confirms an erasure no longer leaves the erased person's
  address in the email log or, when it can't be sent, in the server log.
- That mail now says that the records kept by law (invoices, delivery notes,
  direct debit files) may still contain the person's name, address or bank
  details. Until now it said they held nothing that identifies them. A farm that
  wrote its own text for this mail checks it for the same sentence.
- A consent the office records for a member is stored without an IP address
  and browser. Until now it carried the office's own, as if they were the
  member's; who recorded it is in the change log.
- The data export (Art. 15) holds more of what is stored about a person: a
  reseller's delivery notes, the purchases recorded from them as a supplier,
  the weeks an offer and the days a payment reminder was mailed to them; a
  login's support tickets, with the whole thread of those it opened and its own
  messages in a colleague's; for a member the dates of a withdrawn consent, the
  membership paper, the end of a trial and a rejection; and for a deletion
  request how it was made and the person's IP addresses. Its `format_version`
  is 7.
- The ZIP downloads of delivery notes and invoices say when a document couldn't be
  loaded, instead of calling it not finalized or packing an unreadable file.
- Members see this week's amounts as on the station notice: 500 g instead of 0.5 kg.
- An amount entered on the harvest, purchase or waste page is kept when "set as
  expected" is used right after it.
- Clicking "+" in a table while a row is being edited saves that row and shows
  its new values.
- A double click on "Save" in a table no longer creates the record twice.
- Order lines set back to 0 are left out of the pick list and of new delivery
  notes, and an order of nothing but zeros gets no delivery note.
- The payments page has its buttons for selected invoices for past weeks too.
- The reseller pick list shows kilograms with two decimals, and packaging units
  too where the second one counts (1.25 instead of 1.3). Articles ordered from
  an offer are sorted among the others.
- The CSV import reads files separated by semicolons, as a German Excel saves
  them, with their dates (31.12.2026) and decimal commas.
- A member who accepts a waiting-list offer keeps their station place for the
  full reservation time from that moment, so the office has time to confirm.
  An open offer holds the place at least as long as it can be accepted.
- In the lists under "Daten", a row saved a moment ago is in the CSV export, and
  one set to inactive disappears while inactive rows are hidden.
- The share import page opens faster: an import's report loads when it is opened.
- The cancellation window says that the member gets an email about it.
- The subscription list shows a cancellation deadline for a term shorter than
  the notice period too: its first day, when it renews.
- The renewal email shows a company's name, and no "None" for a missing first
  name.
- Opening the preview of a share import while it is being applied can no longer
  mark it as not applied.
- The weekly cleanup of abandoned share imports deletes their files too.
- An operator email that can't be sent is logged as an error. The subjects of
  all of them start with "[jasmin]"; adjust mail filters on "[Jasmin]",
  "[Jasmin ops]" or "[jasmin support]".
- An article forecast in two units gets one offer over both amounts, in its
  default unit for offers. Without that unit, or without a weight to convert
  with, it gets one offer per unit; stock and what the shares need count once.
- The available amount on the planning page's packing days no longer includes
  what else is packed that day: orders, other delivery days and share types.
- When planning by week, "still free" and the purchase costs follow the amounts
  while they are being typed.
- Erasing a login clears its name and email address in the farm's support
  tickets.
- A resolved or closed support ticket is deleted 180 days after the last message
  or change of status in it, any other ticket a year after it, the first time in
  the night after the deploy.
- A farm's reply in a support ticket mails the operator, as a new ticket does,
  without its text, and reopens a resolved or closed one. The super-admin list
  shows more than the first 50 tickets, page by page.
- The lists anyone can read without a login (share types and sizes, station days,
  delivery pauses, payment cycles, consent documents) answer at most 300 requests
  a minute per address. Signed-in users aren't counted. The super-admin's token
  refresh has the limit the farms' one has, 120 a minute.
- Uploading an invoice's or delivery note's PDF again deletes the file it
  replaces, and a SEPA export that fails leaves no file on the server. Files
  left behind before this release stay there.
- A deletion request that was rejected, replaced by a newer one or never
  confirmed is deleted after three years, and its IP addresses after 90 days.
  Until now it was kept forever. Executed requests stay, as the proof of the
  erasure.
- An inactive supplier's personal data, with its contact and its login, is
  anonymised ten years after the end of the calendar year of the last purchase
  from it, as a customer's already is. The purchases stay, without their notes.
  An active supplier is kept, and so is one that is an active customer or
  donation recipient without ever having ordered, or one without any purchase. A
  purchase planned within the ten years keeps a supplier or customer too.
- The SEPA file of a billing run and the PDF and XML files of invoices and
  delivery notes are deleted ten years after the end of the calendar year, for
  everyone. The billing runs, invoices and delivery notes themselves stay. The
  invoice list marks such an invoice "PDF missing"; a PDF created again there is
  deleted the next night, and is mailed out if the invoice never was. The files
  of people already erased follow the same rule, so they stay up to a year longer
  than before.
- `deploy.sh` stops when the database isn't running although its data exists,
  instead of deploying without a backup.
- Saving a reseller or supplier no longer switches its deactivated delivery
  station back on.
- The long-term average "kg/share" is per share when planning by day, week or
  tour too, no longer multiplied by the number of stations.
- A manual correction with a minus on the harvest, washing, cleaning or purchase
  list lowers the planned stock too, not only the list. One entered before this
  release does so once it is saved again.
- The user administration says why it refuses something: the email address is
  taken, the last active admin, an open invitation, or roles that don't go
  together.
- Members no longer receive staff login addresses, or the office's reason for a
  rejection or cancellation, with their own subscriptions.
- The approval window of a subscription counts its deliveries by the share
  type's cycle, so about 26 for a fortnightly share, not 52. Delivery pauses,
  weeks already past and the weeks of an opt-in share are taken off once it is
  confirmed.
- The purchase list no longer asks for a packaging unit too many because of a
  rounding error, and shows its amounts in the farm's number format. The
  harvest list shows 1.25 packaging units as 1.25, not 1.3.
- Offers can't be sent or printed while one added after finalizing isn't
  finalized itself.
- In the weekly staff plan, an edit made right after coming back to a week no
  longer deletes the ones before it.
- "Trial members" in the member statistics leaves out those who cancelled.
- `deploy.sh` stops before anything changes when the disk has no room for the
  copy it tries the migrations on (`ALLOW_LOW_DISK=1` goes on), and keeps the
  release that ran last, so failed builds no longer push it out of reach of
  `rollback.sh`.
- An invitation that expires or is cancelled while its set-password page is open
  gets the page's "invalid or expired" message instead of "Validation failed".
  Other refusals tied to one field show their reason too.
- The approval window of a trial subscription says that the member gets an
  email that it starts.
- The long-term average "kg/share" per tour counts a delivery station on the
  tour it is on in the planned week, also when its tour changed or is about to.
- Joker tags, the rows of cancelled members and subscriptions, and the colored
  buttons of the super-admin pages are easier to read in light mode.
- The end date proposed for a trial subscription follows the size picked in the
  row: a fortnightly size gets as many deliveries as a weekly one.
- A member added and then confirmed on the members page shows as confirmed at
  once.
- A station's free places are up to date right after a delivery is moved or
  deleted, or a waiting-list offer is sent.
- A member's data export lists their deliveries: week, station, size, jokers and
  the note.
- The audit log no longer keeps the text of notes and reasons on members,
  cooperative shares and their transfers, subscriptions, deliveries, bank details
  and withdrawn consents. Entries written before stay as they are.
- A line can no longer slip into an invoice or delivery note while it is being
  finalized: it is refused, as on a finalized one. One emptied at that moment is
  no longer finalized without lines.
- The operator gets an email when the files of old documents, or an erased
  supplier's organic certificates, can't be deleted at the end of their retention
  period, and an alert that couldn't be sent is tried again the next time instead
  of a day later.
- The record of processing activities (Configuration → GDPR) lists four more
  activities: reseller customers, suppliers, delivery-station hosts and support
  requests. It now says that the content delivery network handles requests in
  clear, names the processors where it said "no third-country transfers", and
  gives the audit log's and the failed sign-ins' real retention and the new
  periods for files, deletion requests, suppliers and support tickets. A farm
  that keeps its own copy of the record should bring it in line
  (`docs/gdpr/processing-activities.md`).
- Failed sign-ins (address, IP address, browser) are deleted after 7 days.
  Before, they stayed until the farm's next failed sign-in.
- The "active subscriptions" tile and the chart of the subscription dashboard
  count a cancelled subscription until its last day, and the chart keeps it in
  the months it ran.
- A member's page shows a subscription that ends with their exit only until the
  exit date, and no longer lists a rejected or never-confirmed request among
  the past subscriptions.
- Sending a member's invitation again mails the address the member has now:
  a login that was never active takes it over, so correcting a typo on the
  member is enough. A login that was active once keeps its address. The window
  shows name and address without letting them be changed, as they come from the
  member.
- A rejected applicant no longer counts under "to confirm", and the
  cooperative shares they asked for no longer count as pending or unpaid. Shares
  they already paid for stay in the total and the paid figures.
- A member's bank details are those of the SEPA mandate, and nothing else is
  shown or edited any more. The members list loses its IBAN and account holder
  columns, and its bank button opens the member's SEPA mandate, where the office
  records the signed form. "My data" no longer asks a member for IBAN and
  account holder; it links to the SEPA mandate on the member's own page instead.
  Until now both places edited a second copy on the member record that no
  direct debit reads, so a member who entered a new IBAN there was still debited
  from the old account. An imported SEPA mandate no longer fills that copy
  either. The copies already stored stay where they are (see the command under
  "Before or after deploying").
- Configuration → Users has a "Membership" column for the logins that belong to
  a member: approved, approval pending or rejected, in the members list's own
  words. A login can be active while its member still awaits approval, and that
  member then only reaches the page saying the application is being reviewed.
  "Approval pending" links to the members list filtered to those members
  (no link on a farm with imported share amounts, which has no members list).
- The members list keeps its "needs attention" filter in the address: a link
  can open the list on one, and a reload or the back button returns to it. A
  filter whose last member was dealt with shows the whole list again instead of
  an empty one.
- A waiting-list entry whose requested start has passed gets the offer button
  as soon as there is room from the current week on.
- A finalized invoice whose PDF was never stored (the tab was closed, or the
  connection dropped, right after finalizing) can get it from its download
  button: the office is asked first, because storing the PDF sends the invoice
  to the reseller and to accounting if it hadn't gone out. The invoices and
  payments pages mark such an invoice "PDF missing" beside its number, and a
  payment reminder leaves it out ("PDF missing" in the send's results) until
  the PDF is stored.
- With billing per delivery, a charge already issued for a period that starts
  after a cancellation's new end is logged as an error ("EXACT
  over-collection … settle by hand"), as the other over-collections are, so it
  reaches the error tracker. The charge itself stays as issued.
- A test send from the email template editor goes only to the sender's own
  address or the farm's contact address, like the SMTP test send. Any other
  recipient is refused.
- A share import file over 10 MB is refused. Of a file with many faulty rows
  the first 500 are listed; the count still names all of them.
- Deleting an applicant whose login was never active deletes the login too, so
  the address can register or be invited again, and the link in their
  invitation mail stops working. A login that was in use is deactivated as
  before, now with its open invitations cancelled.
- Resetting a super-admin's password from the shell (`createsuperadmin
  --update-if-exists`) ends that account's sessions at once, in every browser.
  A super-admin's logout ends the whole sign-in, also from a tab whose session
  another tab had renewed in the meantime. The lock after failed super-admin
  sign-ins counts look-alike spellings of an address as one; a lock or a count
  of failures in force at the deploy starts over once.
- A consent document whose validity starts in the future is shown only to the
  office until that day. Before, anyone could read it without signing in.
- The gateway limits the token refresh on its own, at 120 a minute per
  address, instead of sharing the login's 10 a minute. Several people behind
  one address (an office, a market stall) reloading within a minute no longer
  get "too many requests", on the login either.
- The API's rate limits and the login lockout count an IPv6 visitor by their
  line (the first 64 bits of the address), so changing the rest of the address
  no longer opens a fresh allowance. The failed sign-ins the lockout stores
  carry that shortened address; the security log keeps the full one. The
  gateway's own limits still count each full address.
- A login with only the staff or gardener role gets status 403 from the API
  for billing profiles, charges, subscriptions and a member's deliveries,
  where it got an empty list. None of their pages calls these; a member who
  also packs or gardens still reads their own.
- A form-encoded or multipart PUT that leaves out a field protected by the
  password prompt (a billing profile's "active", a member's bank details) now
  asks for the password. The app itself sends JSON and is not affected.
- When a member's page or a customer's order page can't be loaded, it says so
  and offers "Try again", instead of "member not found" or "no offers this
  week".
- The waiting-list offer page says "this link is no longer valid" only when it
  is. A failed load shows an error with "Try again", an accepted offer stays
  "accepted" after coming back to the tab, and the price is in the farm's
  number format.
- The tiles above the members list follow a confirmation, rejection,
  cancellation, new or deleted member and a change of cooperative shares at
  once. After cancelling their own membership, a member sees their shares and
  subscriptions as cancelled without reloading. A subscription added on the
  subscriptions page counts in "needs attention" at once.
- On the members list, a count of 0 cooperative shares is red only for a
  confirmed member who hasn't left.
- A copy into the staff plan that copied nothing says so, instead of reporting
  success: the source week has no plan from Monday to Friday, or everyone
  planned in it is absent or deactivated.
- A Saturday shift the server refused is unticked again, also when reloading
  fails too. On the Saturday-shift sheet, a Saturday that falls into the next
  calendar year is printed with its year.
- Screen readers announce which side of the office/team and day-grouping
  switches is active.
- A new long-term plan row also fills the weeks in which a forecast had already
  created the article's contents without an amount. Until now those weeks
  stayed at 0 until the row was saved again; for rows created before this
  release that save is still needed.
- A delivery station that joins an already planned week through the long-term
  plan gets its contents linked to the week's forecast, so its amount is part
  of the planned harvest. Until now the planned harvest was short by that
  station's amount until the forecast or the planning row was saved again; for
  stations added before this release that save is still needed.
- A forecast's article, unit, size and week are fixed once it is created: an
  update sent to the API with other values leaves them as they are. Until now
  such a request moved the forecast and left the old week's contents linked to
  it. The forecast page never sent such a change.
- Finalizing or deleting a summary invoice with all its orders selected reports
  every order as done, no longer all but the first as skipped.
- The reason for a skipped row of a bulk action (mark as paid or unpaid,
  finalize or delete delivery notes and invoices, summary invoice, copy
  forecasts to the next week, stock count) comes in the user's language, no
  longer as the server's English text.
- When a payment reminder or a document email fails on an unexpected error, the
  progress window says that the email was not sent, instead of showing the
  technical error text; the server log has the details.
- The API's generic bulk finalize refuses a single line of an order, delivery
  note or invoice that is still a draft (`finalize.line_of_draft`): a line is
  finalized with its document. No page sends such a request.
- Sending an invitation again to a member whose login was active before shows
  the address it really goes to, the login's, in the window and in the
  confirmation. Only one confirmation appears.
- Creating or changing a delivery station through the API with a list filter in
  the address (such as `?is_active=false`) no longer saves the station and
  then answers 404 or 400. The filters apply to the list only.
- `GET /api/commissioning/shares/get_days/` answers 400 when `year` or
  `delivery_week` is missing, instead of an empty list. The page always sends
  both.
- Thirteen commissioning pages (forecast, both planning pages, share days, the
  documentation pages, stock, offers, orders, delivery notes, invoices) show
  "Loading failed" with a "Try again" button when their data can't be loaded.
  Until now a failed load looked like an empty week.
- The orders page shows an empty table while another reseller, day or week
  loads, and no longer the rows of the selection before, which could be edited
  and saved under the new one.
- A member's "Sent emails" window lists the emails logged for that member, its
  login and its subscriptions, whatever address they went to, so the ones from
  before a corrected address are there too. It also lists emails to the login's
  address, and no longer the emails of another member who shares the inbox.
- The window that approves a member says beforehand when no approval email will
  let the member in: the member has no login yet, or its login is deactivated
  and stays so.
- In the members list a member rejected without a reason sorts with the
  rejected ones, not among those awaiting approval.
- Confirming a cooperative share that is already confirmed or cancelled is
  refused (409 `coop_share.not_pending`). Until now a second confirm, from a tab
  left open, moved the date the share counts from.
- Share planning shows one alphabetical list. An article that is there only
  because stock is left stands where its name belongs, no longer below the
  planned ones, and stays there once it gets an amount.
- A member can have at most five shares waiting for the office's confirmation,
  counted over all their open requests, the waiting list included; the
  registration form takes at most five as well. Until now a request for thirty
  instead of three held thirty places at the station until the office rejected
  it or the hold ran out, after 14 days by default. Subscriptions the office
  enters or imports, and renewals, are not limited and don't count. Requests
  already made stay as they are and count towards the five, and so do
  unconfirmed drafts imported before this release, which don't say who
  uploaded them; the office can still enter a subscription for such a member.
- An existing member can be linked to a login that already exists. When a
  member's invitation is refused because the address belongs to a login without
  a member (someone hired after joining, or a customer), the window now offers
  to link that login. It keeps its password and roles, the member keeps their
  admission, and no email goes out. A staff or customer login is linked only by
  an admin, who confirms with their password. A rejected application has to be
  re-opened first. The offer needs a farm that can send invitations: it
  doesn't come during onboarding or without a mail server of its own.
- The office can add a second member with an email address whose login already
  belongs to another member, such as a couple sharing one inbox. The member is
  saved without a login, as the CSV import already did, and a message says so.
  While the other member's login is deactivated or still waits for approval,
  the address is refused as before.
  Until now this was refused, which also stopped the office from entering the
  same member twice; such a duplicate now has to be deleted by hand.
- When jasmin runs inside a host application, ending a share type also ends its
  sizes that are still open or end later, on the same Sunday. Until now the
  host's sync stopped at a share type that was removed or no longer delivered
  there, and nothing was synced any more. A size that starts only after that
  Sunday still refuses the end. Without a host nothing changes: the
  sizes have to be ended before their share type.
- When jasmin runs inside a host application, closing a pickup location, moving
  it to another weekday or ending a size no longer stops the sync over amounts
  already imported for later weeks. They count as an estimate until the host
  sends those weeks again, which its next visit does even where its file hasn't
  changed.
- Lists sorted by article name (planning, forecast, harvest and purchase lists,
  packing lists) ignore case and accents: "Äpfel" stands with "Apfel", no
  longer after "Zwiebeln".
- A new line on the purchase list needs a supplier: the one the list is
  narrowed to, or the one picked in the line. Lines already there without a
  supplier stay and can still be changed.
- Two requests that add an additional purchase without a supplier for the same
  article and week at the same moment make one row. Until now they made two,
  and the week's purchase list then answered an error.
- Applying a weekly share import while someone applies the next week's can no
  longer overwrite that week's imported amounts with an estimate.
- The short confirmations and error messages at the top of the page (toasts)
  follow the dark theme and the farm's colours, as does the summary window
  after a bulk action; until now they stayed light.
- The delivery-station map loads only after a click on "Load map", because its
  tiles come from the OpenStreetMap Foundation's servers, which see the
  visitor's IP address. The built-in privacy text and the processing record
  name that recipient.
- The share-deliveries page opens on the current week and loads only the
  selected week; "all weeks" still shows the whole year. The orange joker mark
  counts a subscription's jokers over its whole term and at every delivery
  station, as the member's own limit does, whichever week is shown. Before, it
  counted only the rows on the page, so a term across the turn of the year
  started at zero in the new year's view.
- On a farm without a lead time, a member's own subscription request and a
  registration can no longer start before the coming Monday; the office can
  still enter an earlier start. A login can send 20 subscription or
  cooperative-share requests within an hour; further ones are refused.
- A request the API's rate limit refuses says "Too many requests — please wait
  a moment and try again" in the user's language.
- The office's list of pending deletion requests shows each request's due
  date, one month after it was made, and marks an overdue one. The operator
  gets an email, at most once a day per farm, while a request has waited three
  weeks or longer for the office's decision.
- Loading the member list as office staff, or the reseller list as office or
  crew staff, writes one `pii.read` line to the GDPR log, as opening a single
  record already did.
- When an admin changes a farm's IBAN, its SEPA creditor data or its mail
  server (host, user name or password), the platform operator gets an email
  at `EMAIL_ADMIN` and the security log keeps the change: bank values masked,
  the mail server's old and new host, never a password or a user name.
- The operator's alert on failed sign-ins also reports a login that is guessed
  from several addresses (10 failures within an hour) and guessing spread
  thinly over many addresses and logins (50 within an hour), which the
  per-address count missed.
- `createsuperadmin --list` shows every super-admin account with its state and
  last sign-in, and `createsuperadmin --deactivate --email <email>` closes
  one. Creating, resetting or deactivating an account from the shell writes a
  log line and sends the operator an email; the mail names no account. The
  last sign-in is recorded from this release on: an account shows "never"
  until it next signs in with its password, however often it was used before.
- After a restore, replaying the erasures no longer erases a staff or member
  login that the retention sweep had kept when it erased the reseller linked
  to it; the login is released from the reseller and stays as it is.
- The gateway drops a connection that hasn't sent its request header within 10
  seconds or pauses a body for 15, runs one nginx worker per CPU, and accepts
  request bodies over 1 MB only under `/api/` (50 MB there, as before).
- With the origin gate on, the gateway fetches Bunny's edge list itself every
  12 hours, so visitors routed through a newly added edge keep their own
  address for the rate limits and the consent records without waiting for the
  next deploy.
- A frontend file that was only half copied onto the assets volume (a full
  disk, a kill during a deploy) is replaced at the next start of the frontend
  container. Until now it was served broken until a later release changed it.
- The API refuses to switch a farm's mail configuration to neither STARTTLS nor
  SSL, or to create one that way (400 `email_config.encryption_required`). The
  settings page never sent that; a deployment that allows private mail hosts
  (`SMTP_ALLOW_PRIVATE_HOSTS`) is exempt.
- A member who also holds the staff or gardener role reads their own member
  record without the office's internal fields (the note, the approval trail),
  like every other member.
- After each sign-in to a login with the office, management or admin role, its
  holder gets an email with the time and the IP address, and what to do if it
  wasn't them. Staying signed in sends none. It goes out through the farm's own
  mail server, so a farm that has set up none sends no such email. A login
  several people share sends one to the shared address each time. Its text can
  be changed under the email templates ("Sign-in to the account").
- The platform operator gets an email at `EMAIL_ADMIN` on every super-admin
  sign-in, when a super-admin account is locked after too many wrong passwords,
  and when the super-admin pages create a tenant, a tenant admin or a tenant
  user, or change a login's roles. The emails name the tenant, never a person or
  an account; the auth log has those.
- Two operator emails no longer carry personal data. The one about a locked
  login names the farm only; the security log's `account.locked` line has the
  login and the address, and now the farm too (`tenant=`). The one about a new
  support ticket gives the farm, the ticket's id and its priority, no longer its
  subject or who wrote it. Adjust a mail filter that looks at the old subject.
- The operator's nightly email about changed invoices also lists a finalized
  invoice whose hash was emptied. Until now the check passed over it.
- The server's logs no longer keep the row a database error quotes (names,
  addresses, notes): the backend and the worker leave it out of their lines and
  tracebacks, and Postgres logs a failed statement as its error line only,
  without the row and the statement. A single value the database refuses as
  malformed can still appear in that line. Lines written before this release
  keep the rows until the journal drops them.
- The auth log names the address and the farm of each password prompt
  answered for a protected action (the address only on the super-admin host),
  and the GDPR log names who exported the member register.
- When jasmin runs inside a host application, the arrow behind a delivery
  station's name is gone. It opened the station's dialog, where the office could
  change delivery days the host writes over on its next visit.

## v2026.12.23.2

### Before or after deploying

- The frontend runs on React 19. A fork with pages of its own imports from
  `react-router` instead of `react-router-dom`, which is no longer installed.

## v2026.12.23

### Behaviour changes

- The harvest page has the "finalize" button for the long-term storage too. The
  buttons there act only on the harvests on screen, no longer on ones ticked
  before switching to another day or storage.
- The payments page names the reseller of each invoice.
- The invoices grouped by week keep the days around New Year in one week.
- An earlier share import opens from the keyboard too, by its file name.
- Next week's amounts on the purchase list and the names of members with a
  subscription are readable in dark mode.
- The office can enter "paid on" for a cooperative share at any time, not only
  in onboarding mode. Please fill it in for the shares already paid: a later
  release will plan a payback at a member's exit only for shares that have it.
  The two entries of a share transfer keep the transfer's date.
- A member who cancelled keeps their delivery station, its door code and its
  contact until the cancellation takes effect.
- Renewing a subscription holds a place at its delivery station right away. When
  the station is full, the renewal is still created, and the office is told: in
  the result of "renew" and in the email about renewals to check.
- A stock count of 10,000,000 or more is refused with a clear message.
- The super-admin pages give a login the "member" role only when it has a member
  record, and don't take it away while it has one, as on the office's user page.

## v2026.12.22

### Before or after deploying

- **This release is deployed in these steps, in this order**, from the repo
  root on the server. It moves the database to Postgres 18 and the super-admin
  allowlist to a new path; the entries below say why. The site is down from
  step 6 until step 7 has started the new release: while the database is
  copied, and then while `deploy.sh` takes its snapshot, tries the migrations
  on a copy and runs them. Pick a quiet hour.
  1. While the old release still runs, check that every encrypted value
     decrypts with the keys in `FIELD_ENCRYPTION_KEY`. The check only reads,
     and prints no values:

     ```
     git fetch
     git show origin/main:scripts/check_encrypted_values.py | docker compose exec -T backend python manage.py shell
     ```

     Go on when its last line starts with "OK". The encryption entry below
     says what to do otherwise.
  2. Save your allowlist and put the tracked file back, so the update can
     delete it: `cp nginx/super_admin_allowed_ips.conf ~/allowlist.live`, then
     `git checkout -- nginx/super_admin_allowed_ips.conf`.
  3. Check on GitHub that the commit's E2E run passed: the `update.sh` on the
     server still asks only about CI. Then `./scripts/update.sh`. It
     fast-forwards; then `deploy.sh` stops before it builds anything: "The
     data is still in jasmin-platform_postgres_data and not yet copied". Only
     the checkout has changed so far. Don't restart the gateway or the
     server before step 7: the running gateway doesn't have the new allowlist
     path yet.
  4. `cp ~/allowlist.live nginx/super_admin_allowlist/super_admin_allowed_ips.conf`,
     then `./scripts/validate_gateway_config.sh`. Don't run the
     `--force-recreate gateway` it suggests; step 7 recreates the gateway.
  5. Build and download the images while the site still runs, so step 7
     finds most of the work done:

     ```
     VITE_BUILD_ID="$(git rev-parse --short HEAD)" docker compose build --pull
     docker compose pull postgres redis gateway certbot uptime-kuma
     ```

  6. `./scripts/upgrade_postgres.sh`. The site is down from here.
  7. `./scripts/deploy.sh`, right after it.
  8. Sign in, open a page with data and one with an IBAN, and sign in once
     with 2FA. The super-admin host answers from an allowed IP and refuses
     any other.
  9. Once all is well, `docker volume rm jasmin-platform_postgres_data`: the
     old database holds personal data that later erasures no longer reach.

  Between steps 3 and 6, run no other `docker compose up`: it would start
  Postgres 18 on its new, empty volume under the live site.
  `deploy.sh` and `rollback.sh` refuse to run until step 6 is done, and
  `upgrade_postgres.sh` says how to get back to 15 if it happens anyway.
- Postgres now keeps query statistics (`pg_stat_statements`): how often each
  query ran and how long it took, with its values taken out. Nothing to do:
  the new data volume of the Postgres 18 upgrade creates the statistics view
  in the `postgres` database by itself. The header of
  `postgres/pg_stat_statements.sh` has the query that lists the 20 slowest
  queries.
- Error reports in GlitchTip name the release they come from
  (`<UTC time>-<git hash>`, as `./scripts/rollback.sh` lists them), so you can
  see which deploy brought an error and whether a rollback cleared it. Nothing
  to do: `deploy.sh` builds the name into the backend image. Images built
  before this release report none. The backend and huey containers now restart
  on every deploy, also when the backend didn't change.
- The library that encrypts IBANs, account holders, 2FA secrets and the stored
  SMTP and HR passwords is updated, and it no longer passes over a value it
  can't decrypt: such a value now fails the page that reads it. That matters
  after a key rotation or a restore. The check in step 1 names the fields with
  such values:
  - "unreadable": the value is under a key no longer in
    `FIELD_ENCRYPTION_KEY`. Put that key back in `.env`, after the current
    one, run `docker compose up -d backend huey` so the containers see it
    (before step 3), and check again. Don't run `rotate_field_encryption`
    before: the old release would encrypt the unreadable value a second time.
  - "plain text", from before encryption: `docker compose exec backend python
    manage.py rotate_field_encryption`, run while the old release is still up,
    encrypts it.
  - "encrypted twice": an earlier rotation did what the first point warns of.
    Don't deploy before it is repaired by hand.

  The backend now refuses to start when `FIELD_ENCRYPTION_KEY` holds a value
  that isn't a Fernet key.
- `./scripts/update.sh` now also waits for the newest E2E run of the commit to
  pass, not only CI; one that is still running, failed or missing stops it.
  `--skip-ci-check` skips both.
- A daily task mails the operator once the running release is more than 14
  days old, at most once a week, as a reminder to deploy and pick up the
  security fixes of newer images.
- The backup container's nightly runs and GDPR-ledger refreshes now write to
  its own output, so `docker compose logs backup` and the journal show them;
  `/var/log/backup.log` inside the container is no longer written. A nightly
  run whose GDPR-ledger export or encryption fails now sends a "down"
  heartbeat to the backup monitor, as a failed off-host push does.
- The containers run with `no-new-privileges`, and backend and huey without
  any Linux capabilities. The app can no longer write its own source code, and
  curl is gone from the backend image; a healthcheck or script of your own that
  calls curl inside the backend container needs another way.
- On a deploy or restart, huey lets the tasks it is running finish, for up to
  110 seconds, instead of breaking them off; an interrupted task was lost. The
  huey restart can take that long.
- The two-factor tables the previous release emptied are dropped. A rollback to
  a release from before that one finds no 2FA devices, as it already did.
- The HSTS header no longer asks to be preloaded into browsers (`preload`); a
  year of HSTS including subdomains stays.
- Media links signed the old way, from before the July change, no longer open.
  They had expired a day after they were made anyway, unless
  `MEDIA_URL_SIGNATURE_MAX_AGE` was raised.
- The super-admin IP allowlist moves to
  `nginx/super_admin_allowlist/super_admin_allowed_ips.conf`, and the gateway
  mounts its directory, so `docker compose exec gateway nginx -s reload` picks
  up any edit of it without a restart. Your server edits the old file, which
  this update deletes, so the list is saved first and copied to the new path
  afterwards (steps 2 and 4 above). The tracked file at the new path allows no
  one: without your list the super-admin host refuses every address, while the
  tenants' sites keep running. Later updates through `./scripts/update.sh`
  tolerate your edit at the new path, as they did at the old one.
- `./scripts/deploy.sh` and `./scripts/rollback.sh` refuse to run while
  `backups/restore.sh` is restoring, since they would recreate the container
  the restore runs in. `restore.sh` now checks the disk before it unpacks the
  dump and asks for the live database's size plus twice the unpacked dump; a
  disk that passed before may now need `-e ALLOW_LOW_DISK=1` or more room.
- `./scripts/deploy.sh` and `./scripts/rollback.sh` run one at a time: a
  second one, also from another login, stops with a message (the lock is
  `.deploy.lock` in the repo root). A deploy that fails while it starts the new
  containers now names the release that ran before and the
  `./scripts/rollback.sh <release>` that switches back to it.
- **The database moves from Postgres 15 to 18**, which can't open 15's data
  directory; hence steps 3 to 7 above. `./scripts/upgrade_postgres.sh` takes
  an encrypted snapshot, stops whichever of backend, huey, GlitchTip and the
  backup service run, copies every database, role and password into Postgres
  18 on a new volume (`jasmin-platform_postgres_data_18`), compares every
  table's row count between the two, marks the new volume as holding the copy
  and switches the postgres service over. A failure before the switch removes
  the new volume and starts again the services it stopped, on Postgres 15; one
  that doesn't start is named. It refuses while a restore runs, and when the
  disk lacks room for about twice the databases (`ALLOW_LOW_DISK=1` goes
  ahead). Until step 9, the old volume is the way back, with whatever was
  written since lost: the six steps are in the header of
  `scripts/upgrade_postgres.sh` (the allowlist, the checkout, `docker compose
  up -d postgres`, removing the Postgres 18 volume, `./scripts/rollback.sh`
  to the release before, and recreating the gateway). The 18 volume has to go
  because its copy ages from then on; while it exists beside a running
  Postgres 15, `deploy.sh` and `upgrade_postgres.sh` refuse to run.
  A rollback to a release from before this one runs a backup image whose
  `pg_dump` can't read Postgres 18, so the nightly backups fail while it runs.
  The dev stack upgrades the same way:
  `COMPOSE_FILE=docker-compose.dev.yml COMPOSE_ENV_FILES=.env.dev
  ./scripts/upgrade_postgres.sh`, then `make dev-up`.
- The nightly GDPR sweep now also anonymises resellers (see below). In the
  first night after the deploy it erases every reseller whose last order,
  delivery note and invoice lie in 2015 or earlier, which an import may have
  brought in, unless it still supplies the farm (an active seller or supplier,
  or bought from since 2016). A reseller still needed otherwise should get a
  newer document before then.

### Behaviour changes

- Ticking invoices in the week and month views keeps the ticks, across all
  weeks or months shown, so the bulk actions work there.
- An offer just added no longer stays in the table after switching to another
  offer group, where editing it moved it to that group. The share article list
  starts afresh the same way when its filter changes.
- The offer proposals count a share size made up of other sizes as the boxes
  it is packed as. Its demand was left out, so too much was offered to
  resellers.
- Moving a member to another station "for all following weeks" also makes it
  the subscription's station, so the renewed subscription goes there too. A
  renewal created before the move keeps the station it has.
- The CSV export of the data lists (share articles, extra articles, crates,
  PLUs, delivery stations, resellers) is the office's only, and the supplier
  list has one too.
- Erasing a member from now on also clears the reason they typed when
  withdrawing a consent; the date of the withdrawal stays as proof.
- Six more events send an email, each with a template in German and English
  that a farm can change under its email templates:
  - to an applicant, when their application has arrived;
  - to a member, when the office cancels their subscription (naming the
    additional shares that end with it), when a SEPA mandate is signed, set up
    or replaced (with its reference and a masked IBAN), when the office
    confirms further cooperative shares, and when it enters the date
    cooperative shares are paid back;
  - to a reseller, when an invoice is marked as paid: one email per invoice,
    none if the payment is undone before it goes out.

  While onboarding mode is on, the emails to members are held back.
- Moving a member to another delivery station "for all following weeks" also
  reaches the weeks after the delivery day was replaced by a new one; until
  now those deliveries stayed at the old station without a message.
- The farm's own IBAN is stored without spaces and in upper case, and the SEPA
  export writes it that way, so one typed in lower case no longer makes every
  export fail.
- The price button and the price export on the crate and extra-article lists
  are the office's only, as on the share-article list. Other roles could open
  the prices there read-only.
- `recompute_virtual_size_shares --tenant <schema>` with a schema that doesn't
  exist now stops with an error, as the other commands with `--tenant` already
  did, instead of doing nothing.
- A trial subscription is refused, through the API and the subscription import,
  on a share size not open to trials. The pages already offered only the open
  ones.
- Copying a forecast to the next week links the share sizes valid in that
  week: a size that ended before it is replaced by its successor, and an
  expired or virtual size is no longer linked.
- An emptied crate line on an invoice shows the crate's own tax rate, as on
  a delivery note, instead of the farm's default rate.
- The e-invoice of a cancellation states the cancelled invoice's lines with
  their own signs, so returned empties stay a deduction, and it names no due
  date: its payment terms say no payment is due.
- An invoice's due date is set when it is finalized, from its date and the
  reseller's payment terms, and the PDF, the e-invoice, the email and the
  reminders all take that stored date. A cancellation or correction has none.
  Payment terms of 0 days mean due on the invoice date; the PDF and the
  e-invoice took them for 14 days.
- A cancelled invoice no longer shows among the unpaid ones on the payments
  page.
- A subscription without a price per delivery can't be confirmed or offered a
  waiting-list spot any more; the office is asked to enter the price first.
- The share import refuses a week that is already read-only, both the upload
  and applying an earlier batch; the page warns and disables both buttons.
  Inside a host application the sync is not affected.
- A summary invoice keeps lines of different varieties, or with different
  descriptions, apart instead of adding them up into one line.
- The share article list asks for the weight per bunch and the pieces per
  bunch, per vegetable size like the weight per piece. The share planning
  takes the weight per bunch for a new bunch row, the share weights in the
  statistics count bunches with it, and the offer proposals convert between
  kg, pieces and bunches with both. Until they are entered, a bunch counts as
  0 kg there, as before.
- A share article or crate can be deleted exactly while its name and unit can
  still change: while nothing uses it. Its prices, and an article's default
  amounts per share size, are deleted with it. Until now an article or crate
  with only a price couldn't be deleted at all.
- Offer proposals convert between kg and pieces with either the weight per
  piece or the pieces per kg, whichever the article has.
- Delivery stations, resellers and suppliers show a delete button only where
  the delete goes through: one used only by share contents, or a supplier
  named only on an article, now shows none instead of an error. While one
  can't be deleted, the server also refuses a changed name or address, not
  only the page; inside a host application the stations stay open to the
  sync's renames. The supplier list now locks the address, ZIP code and city
  of a supplier in use, as the reseller list does.
- Crate prices follow the article prices: while the crate is in use, a price
  that has begun can't be deleted (a future one still can), and a price that
  has ended can't be changed.
- The default amounts per share size hold one amount per article and size,
  always in the article's own unit. The forecast and the share planning use
  it only for a row in that unit and vegetable size M; a row in another unit
  or size starts without one. The deploy gives an amount without a unit the
  article's, and deletes amounts kept in another unit and any second amount
  for the same article and size. Changing an article's unit clears its
  default amounts, which were meant in the old unit.
- A plot's name can't change any more once forecasts use it, in the list and
  on the server, so the forecasts keep the plot they were made for.
- An article number only has to be unique among the active articles: the
  successor of a deactivated article can take over its number.
- The "All years" option of the year selector and the link column on the
  member, subscription and reseller lists follow the interface language.
- A reseller's personal data, with its contact and its login, is anonymised
  ten years after the end of the calendar year of its last order, delivery
  note or invoice, by the nightly GDPR sweep that already does this for former
  members. A reseller without any of them is kept, and so is one that still
  supplies the farm: an active seller or supplier, or one bought from within
  the period. A login that also belongs to a member or to staff stays, released
  from the reseller. An invoice still owed holds the erasure back, and the
  operator gets a weekly email about it.
- A station day's capacity counts every confirmed subscription, also in a week
  its member took a joker or hasn't opted in. Opting in or giving a joker back
  can then never overfill the station day; a station day that is full now
  refuses a new subscription or move although some of its members are off that
  week.
- A row the long-term share planning creates now links the week's forecast,
  so the week gets its planned harvest, as when the row is planned week by
  week.
- The share planning refuses to create, change or delete a row in a week the
  page shows read-only, also when the request doesn't come from the page.
- The amount cells of the weekly and the long-term share planning take three
  decimals, and the weekly one shows kg amounts with three, so 75 g can be
  entered as 0,075 kg.
- In the share planning, the weight column is headed "kg/Stk. bzw. Bund", and
  the English columns read "Free this week" and "Stock on the packing day".
- The GDPR page's controller details (legal form, data-protection contact,
  DPO, supervisory authority) save each field once it is left, like every
  other setting; the "Save" button is gone, and nothing typed is lost by
  leaving the page.
- The cultivation planner runs one solver at a time per farm: starting a
  second run while one is queued or running is refused with a message, so
  long solves can't hold up every farm's emails and background jobs.
- On the reseller payments page, "Set to paid", "Set to unpaid" and the
  reminders go by the selected invoices alone: "Set to paid" is greyed out
  with only paid invoices selected, "Set to unpaid" with only open ones, and
  the reminders as soon as a paid one is among them.
- When the browser blocks the window for printing a consent document, a
  message says so and asks to allow pop-ups.
- Sending offers without an offer group shows the app's own notice instead of
  a browser alert.
- The SEPA remittance text's preview writes the period as DD.MM.YYYY, as the
  bank statement does.
- The super-admin pages write dates as DD.MM.YYYY (with HH:mm for times), the
  same on every page and in every browser.
- Copy: the English invoices page is titled "Invoices", the commissioning plot
  list is subtitled "Plots and beds for the harvest forecast", and the English
  seed and seedling lists say "suppliers"; the loans page shows the usual
  "coming soon" notice.
- In the share planning, the stock note ("counted", "calculated") is in the
  reader's language, followed by the count's own note.
- The share planning's summary rows (kg and price per share) follow a saved
  row at once, and while the share counts are still loading, "vergeben" and
  "noch frei" count with the saved totals instead of no shares.
- Failed and pending email-log entries are deleted after a year; before, they
  were kept for good. Sent ones still go after 90 days.
- In the share planning, a harvest or packing day after the delivery day,
  which lies in the week before, is no longer counted twice in "noch frei":
  the week's planned harvest there no longer counts as stock beside the
  forecast, an entered one counts against the forecast, and the week's own
  shares and orders packed then are subtracted once, in the week they belong
  to.
- An invoice and its storno each have one download button, "e-PDF" and
  "e-Storno-PDF", in place of a PDF and an e-PDF button. An invoice stored
  without its e-invoice data, or one whose e-PDF can't be built, opens its
  plain PDF instead. A new storno shows in the invoice list at once, without
  waiting for its PDF to be built.
- The payments page has a download button for the e-PDF beside each finalized
  invoice's number.
- When a send or another background job fails, its progress drawer gives the
  reason in the reader's language instead of the server's English text.
- The forecast shows no finalized column and no finalize button, as nothing
  uses a forecast's finalized flag.
- Narrow tables (such as the share days) no longer grow or shrink while the
  page loads.
- The interface runs on Ant Design 6, as version 5 is no longer maintained.
  Some controls look slightly different (checkboxes, selects, tags, alerts);
  what they do is unchanged. Placeholder text in fields and dropdowns is
  darker and easier to read.
- Where the share demand is imported (and always when jasmin runs inside a
  host application), the share planning shows no finalized column and no
  finalize buttons: no member page shows the planned contents there.
- The finalized check in the planning, forecast, harvest, stock and offer
  tables is bolder and in a darker green, so it is easier to find.
- On the orders page, the empties hints are grey notes instead of small bold
  headings and show only where the crates tab shows; the one above the offers
  says the empties are added and billed automatically.
- The hint on a new order with missing work days no longer sends the office to
  the configuration: it names the missing days, which are picked right above.
- The purchase documentation accepts only articles marked as purchased; any
  other article is refused with a message. A purchase already documented for
  an article that is no longer marked as purchased stays editable.
- In the share planning, "noch frei" also takes off what the week's reseller
  orders and the other share types packed in the week need from the same
  stock and forecast, for forecast rows and stock rows alike. Where the
  forecast is marked "ausreichend", "noch frei" says "ausreichend" too, and a
  forecast of 0 shows 0 instead of "ausreichend". The column has a tooltip
  that explains the figure.
- Two people deleting and saving the same stock count at once no longer get a
  server error, and a count finalized meanwhile can't be deleted.
- On a member's page, an opt-in or a changed delivery updates the next payment
  in the payments card at once, without a reload.
- The email template editor shows why the server refused a save, a reset or a
  test mail (such as the unknown placeholders it found), instead of a general
  error.
- An applicant whose membership is pending or was not accepted sees the page's
  English line only once the English texts have loaded, instead of the German
  one twice; a rejection reason is introduced as "Begründung" / "Reason",
  without the office's note that it is emailed.
- On the waiting-list offer page, "No thanks" asks before it takes the member
  off the waiting list. Answering an offer that was already answered or
  withdrawn shows the invalid-link page instead of "please try again".
- A member's own subscription request can't end later than the farm's term
  rule (end of season or one year) allows; the subscribe form already fills
  the end in that way.
- Finalizing an invoice on the orders page stores, and so emails, the invoice
  PDF before the delivery note's, as the invoices page does: a tab closed
  halfway no longer leaves a finalized invoice that was never stored or sent.
  After finalizing, the PDF buttons on the orders, invoices and delivery notes
  pages open the stored file right away.
- The customer order page shows a spinner while a day or week loads, instead
  of "no offers" or offers without the amounts already ordered. Switching the
  day or week with amounts typed but not saved asks first, and a save still
  running then no longer puts its amounts into the newly chosen day.
- The long-term share planning of a past year says that it is read-only, as
  the weekly planning pages do.
- A deletion request the server refuses to reject now says so in German too,
  not only in English.
- The variable chips of the email template editor and the placeholder chips of
  the SEPA remittance text can be reached with Tab and inserted with Enter or
  Space.
- The e-PDF download of a reseller invoice now hands out the e-invoice the
  server stored when the invoice was finalized: one PDF/A-3 that carries its
  XML once. Until now the browser attached the XML a second time, which
  e-invoice validators refuse; an e-PDF downloaded or sent before this release
  should be downloaded again and sent anew where a customer needs it. When the
  download fails, the message says why.
- Cooperative shares and member loans can only be read by office and admin
  logins; gardener, staff and management logins, which never had those pages,
  can no longer read them through the API either.
- Gardener and staff logins can edit the extra articles, as they already could
  the share articles. Storages are edited by the office only; the API now
  refuses a gardener's or staff login's change too, as the page already did.
- "CSV" on the data lists exports exactly the rows the list shows: inactive
  rows only while "hide inactive" is off, and narrowed by a search. Crates,
  delivery stations and resellers exported every row, inactive ones included,
  and share and extra articles ignored the search. Crates, offer groups, plots,
  PLUs, market product groups and scale VAT codes get a search field, and the
  PLU list gets a CSV export.
- The price figures of the subscription dashboard count only confirmed
  subscriptions that aren't trials.
- Errors on the crates of a delivery note or invoice (finalized document,
  unknown crate) show in German too, not only in English.
- In the share deliveries of a year with an ISO week 53, such as 2026, the
  delivery station picker of a week-53 delivery shows each station day's
  capacity and greys out the full ones, as in every other week.
- On the order page and the reseller invoice and delivery-note PDFs, a large
  line (above about 70,000 €) that comes to exactly half a cent now rounds up,
  as the stored total does, instead of showing a cent less.
- Text colours meet the contrast low-vision users need (4.5:1). Grey
  secondary text is darker in light mode and lighter in dark mode; plain links
  take the brand green, a little darker in light mode and lighter in dark
  mode; success text and the red of error messages, danger buttons and the
  logout entry are a little darker; purple tags and the active tab are lighter
  in dark mode.
- Screen readers name the account menu, the "created by" credit, the share
  type cards in the subscription form and the password strength meter by what
  they show.
- A week the year doesn't have, such as week 53 of 2027, is refused with an
  error wherever a week is saved — orders, crates, documentation, share
  planning, imports, the weekly staff plan and absences — instead of being
  moved into the first week of the next year.
- When one row of a bulk action (finalizing, creating delivery notes and
  invoices from orders, stock counts, a data import, applying a share import)
  fails unexpectedly, the row shows a general message such as "The row could
  not be saved." instead of the internal error text, which goes to the server
  log.
- Offer emails to resellers without a login carry the farm's order
  instructions with their editor formatting only (headings, bold, italic,
  underline, strikethrough, lists, colours, links); pasted images, forms and
  other markup are left out.
- A farm's own email templates go out without scripts, forms, embedded frames
  or objects, `javascript:` links or unsafe inline styles; their text, tables,
  links and formatting stay as written.
- Variables in a customised email template are saved as placeholders, so the
  email shows the member's value instead of the variable's label.
- Reseller invoices show no payment QR code while the farm's IBAN or name is
  missing or the total is zero or negative (a cancellation), instead of a code
  no banking app can pay from.
  When the QR code can't be made, the invoice PDF still opens, without it.
- The text editor (email templates, consent documents, the privacy policy,
  order instructions, delivery station details, share type descriptions) has a
  new toolbar with the same formatting as before. Colours come from 14 named
  swatches, and a link is set or removed in a small popover. Texts written
  before load as they were, bullet lists and blank lines included. In the
  reseller document texts, which have a line limit, each heading and list item
  now counts as a line of its own, as the PDF prints it; a text with a list
  that fitted before may need shortening before it can be saved again.
- Reseller PDFs show the text and background colours set in the editor.
- In the profile dialog, an edit of the name that was cancelled no longer
  comes back when "Edit" is pressed again; each edit starts from the saved
  name.
- The link in the account-deletion confirmation email works when its reader
  isn't signed in, instead of leading to the login page.
- The settings pages, "My data" and the charges page show the reason the
  server gives when a save is refused, instead of a general error.
- An app started without a connection shows an error and loads the farm as
  soon as the connection is back, instead of running on a placeholder farm.
- A settings change made just before leaving the page is still saved.
- The dates of a deletion request on "My data" follow the farm's date format.
- "My data" shows IBANs and account holders masked. The JSON export asks for
  the password again and holds the complete data.
- An offer's amount per PU can no longer be changed once it has orders.
- An extra washing or cleaning amount moves the stock from long-term to
  short-term storage instead of adding to it.
- The orders page, the market prices, the harvest, purchase and waste
  documentation and the long-term share planning show what was saved or
  switched to right away, without a reload.
- A user gets an email when two-factor sign-in is turned off on their account,
  by themselves or by the office. The template is editable like the others.
- A cancelled subscription keeps its place in its size's capacity until the
  cancellation takes effect, so a new subscription can no longer overbook the
  size meanwhile. Members under notice still see their opt-in deliveries and
  delivery pauses up to that date.
- On "My data", the birth date can no longer be edited once the office has
  confirmed the membership, as the server already required.
- A rejected subscription can no longer be edited or deleted, through the API
  either; it stays for the statistics.
- A super-admin sign-in ends when a refresh token that was replaced more than
  a minute earlier is sent again, as it does on the farms' hosts: a stolen
  copy of an old token then ends that sign-in, and only that one.
- A stock count saved at the same moment as a harvest, purchase or waste of
  the same item now takes it into account, instead of leaving the count off
  by that amount. A change to an order's crates made while its delivery note
  is being created waits for it, so the two can no longer differ.
- Changes to share types, sizes and their prices (capacity, validity, packing,
  prices per delivery and the rest) are kept in the audit log with who made
  them.
- On the subscriptions page, a subscription that a save puts on the waiting
  list leaves the list at once, and the free places shown for stations and
  sizes follow every save. The joker counts on the share deliveries page, the
  share-option filter and export of the share articles, and a delivery day
  closed by its successor show the saved state without a reload.
- A delivery note with nothing to bill (no article lines, and no crates or
  crates kept off documents) can no longer be invoiced, so it no longer gets an
  empty invoice with a number of its own, or several.

## v2026.12.17

### Behaviour changes

- An offer without a price can no longer be finalized. With several price
  tiers, the first one needs a price, as smaller orders are charged at it.
  When several offers are finalized at once, those without it stay drafts and
  a message gives the reason. Offers already finalized stay as they are.
- A purchased article can have a supplier, set in the list of articles for
  shares. Picking the article in the share planning, the long-term planning,
  the purchase order list or the purchase documentation then suggests that
  supplier, who can be changed there. An article without one suggests none.
  Unticking "Purchased" clears the supplier, and a supplier set on an article
  can't be deleted.
- The purchase order list shows each row's supplier while no single supplier
  is picked, and a new row can be given one. A new row for an article, unit,
  size and supplier already on the list is refused; until now it replaced the
  manual correction there.
- The purchase and harvest documentation ask for the amount before they save a
  row; until now a blank one was saved as 0, and a row without a plan was gone
  after a reload. This also holds when only the note or the supplier of a
  planned row is changed. Rows already saved with 0 show again and can be
  corrected or deleted. On the phone, the harvesting list can't be confirmed
  with an empty amount either; a typed 0 still counts as nothing harvested.
- A harvest entered by hand in the harvest documentation is no longer refused
  as already documented on a day the planned harvest has moved away from; it
  takes the empty row the plan left there, which the list doesn't show. A new
  row for an article planned that day likewise fills the planned row.
- In the purchase documentation, a new row shows the article's organic status
  as soon as the article is picked, and an arrow after the status opens the
  supplier's organic certificates, for the office. The supplier's form offers
  them as soon as a control number is typed, before it is saved.
- The CSV template for the articles for shares no longer has the two crate
  columns, which the import ignored.
- While there is no current or upcoming size, the default quantities show a
  notice saying where sizes are added instead of a table without columns to
  fill in.
- A new command, `seed_demo_data`, fills the empty data lists of a test
  instance for a farm that wants to try jasmin: vegetable articles with
  invented prices, extra articles, crates, plots, suppliers and resellers
  without an email address. It refuses to run once an article, crate, plot or
  reseller exists, so it can't mix demo data into a farm in use. The README
  says how to set up a test instance, also when jasmin runs inside a host
  application.

## v2026.12.16

### Before or after deploying

- A new migration adds two columns to the share contents and fills them for
  the share planning finalized so far, with the articles' and delivery
  stations' percentages of the day it runs (see below).
- Another migration makes the name, unit and "purchased" flag unique among
  the active share articles, extra articles included, ignoring upper and lower
  case (see below). It stops the deploy, before anything changes, while two
  active articles share all three: deactivate one of them first, in the share
  article list, or in the extra article list where `has_extra` is true (an
  extra twins with another extra or with a piece-counted share article). To
  find them, run for each tenant schema
  `SELECT lower(name), default_movement_unit, is_purchased, bool_or(is_extra) AS has_extra, count(*) FROM "<schema>".commissioning_sharearticle WHERE is_active GROUP BY 1, 2, 3 HAVING count(*) > 1;`
- A third migration makes the names of the crates, the storages and the
  commissioning plots unique among the active ones of each list, ignoring
  upper and lower case (see below). It stops the deploy, before anything
  changes, while two active ones of a list share a name: deactivate or rename
  one of them first. To find them, run for each tenant schema
  `SELECT 'crate', lower(name), count(*) FROM "<schema>".commissioning_crate WHERE is_active GROUP BY 2 HAVING count(*) > 1 UNION ALL SELECT 'storage', lower(name), count(*) FROM "<schema>".commissioning_storage WHERE is_active GROUP BY 2 HAVING count(*) > 1 UNION ALL SELECT 'plot', lower(name), count(*) FROM "<schema>".commissioning_plot WHERE is_active GROUP BY 2 HAVING count(*) > 1;`
- `scripts/update.sh` now reads GitHub's answer about CI with jq. Install it
  on the server once: `sudo apt-get install jq`. The update that brings this
  change still runs the old script; the next one stops, naming that command,
  while jq is missing. `scripts/bootstrap-server.sh` installs it on a new
  server.
- `scripts/init-env.sh` is gone. It had been disabled, since a new `.env`
  would mint new keys that no encrypted backup or PII column could be read
  with. A replacement server restores the saved `.env`, and a new deployment
  starts from `.env.example`.
- The Content Security Policy of the tenant and admin hosts is now enforced
  instead of only reported (`nginx/security_headers.conf`,
  `nginx/security_headers_admin.conf`): browsers refuse what it doesn't
  allow, such as scripts, frames or API calls from other origins. If your
  installation added any, for example in a farm's own privacy policy or in
  a changed frontend, add their origins to the policy before deploying, or
  look for `csp.violation` lines in the backend log, which are still written.
  To go back to reporting only, rename the header to
  `Content-Security-Policy-Report-Only` in both files and restart the gateway.
- `scripts/deploy.sh` now starts Uptime Kuma with the core stack. Its admin UI
  is published on the host's loopback only (`127.0.0.1:3001`) and is reached
  through `ssh -L 3001:localhost:3001 <host>`. Create the admin account there,
  add a notification channel (email, say) as the default for new monitors —
  without one a monitor turns red and tells nobody — and add monitors: each
  tenant host, `https://<domain>/health/ready/` with certificate expiry, and
  two push monitors, "backup" (interval 25 h) and "huey" (interval 5 min, so
  that a deploy's huey restart doesn't raise a false alarm). Put their push
  URLs in `.env`, with the internal host name, as `KUMA_PUSH_BACKUP_URL` and
  `KUMA_PUSH_HUEY_URL`
  (`http://uptime-kuma:3001/api/push/<token>`), then
  `docker compose up -d huey backup`. The nightly backup then reports "up"
  once its dump is verified and every off-host copy went through, and "down"
  when a copy failed; huey reports every minute. Docker marks a wedged huey
  unhealthy but doesn't restart it, so the huey monitor is what raises the
  alarm. Kuma runs on the same server, so add one check from another machine
  on `/health/ready/` as well.
- GlitchTip's web UI is published on `127.0.0.1:8004` as well, and deploy
  starts it once its `glitchtip` database exists (the steps are in the
  GlitchTip comment in `docker-compose.yml`). Until then it stays stopped.
- A migration moves the two-factor secrets and recovery codes into encrypted
  columns and empties django-otp's plaintext tables; every authenticator and
  every unused recovery code keeps working. It empties them with `TRUNCATE`,
  so while `APP_DB_USER` is set, check before deploying that this role owns
  them in every tenant schema:
  `PGOPTIONS='-c search_path=pg_catalog' psql -c "SELECT schemaname, tablename, tableowner FROM pg_tables WHERE tablename LIKE 'otp\_%';"`
  Keep `FIELD_ENCRYPTION_KEY` backed up: without it, every user with
  two-factor sign-in needs an admin reset. `rotate_field_encryption` covers
  the new columns. Rolling back past this release switches two-factor sign-in
  off until it is deployed again: users sign in with the password alone, and
  roles in `TWO_FACTOR_REQUIRED_ROLES` are made to set up an authenticator,
  which the old release stores in clear. Deployed forward again, the
  authenticators from before the rollback work again, and those set up or
  reset while rolled back don't: such a setup or admin reset has to be done
  again. Then empty the old tables, so that no secret stays in clear, for
  each tenant schema:
  `PGOPTIONS='-c search_path=pg_catalog' psql -c 'TRUNCATE "<schema>".otp_static_statictoken, "<schema>".otp_static_staticdevice, "<schema>".otp_totp_totpdevice;'`
- `scripts/deploy.sh` now lists the databases a restore left behind
  (`<db>_pre_restore_<time>`, `<db>_restore`, `<db>_restored_<time>`) with
  their size. They hold personal data no erasure reaches: drop each
  once it is no longer needed. `backups/restore.sh` now refuses a second run
  while one is running, a dump made with `pg_dump --create` or `pg_dumpall`, a
  disk with less room free than the live database and the dump together
  (`-e ALLOW_LOW_DISK=1` overrides it), and a restored copy without tables.
  The ledger refresh right before the swap refuses it when it reaches less
  than the refresh at the start: a tenant whose deletion log could be read
  then and no longer can, or a refresh that fails after one that worked
  (`backup.sh ledger --strict`, which exits 3 when it merged all tenants but
  those it could not read, and names them). A backup image from before this
  release, such as the one a rollback starts, can't name them: the restore
  warns that it then can't tell. The `restore.sh` header now
  starts with rolling the release back when the restore undoes a deploy, and
  the swap back it prints keeps the restored copy under a name no later
  restore drops.
  The GDPR ledger export runs one at a time, and retries an encryption or
  off-host push that failed, even when the ledger hasn't changed since.
- A migration adds an empty name column to the share type sizes, with a
  database default, so nothing needs doing around the deploy (see below).
- Where a share size is composed of others, run
  `docker compose exec backend python manage.py recompute_virtual_size_shares`
  once after the deploy, at a quiet time and not while an import runs. It
  corrects harvest and stock from last week on, where such a size could be
  counted twice (see below).
- The connection to a farm's mail server is now built differently: after the
  deploy, send a test email from Configuration → Email.
- Six more migrations change no stored rows and need nothing around the
  deploy: they let a user be deleted who created or finalized something, widen
  four text columns, let a replaced import file be uploaded again, and add the
  table for the sent offer PDFs (see below).
- After the deploy, reload the offers page in every open browser tab before
  sending offers: a page loaded before it doesn't create the PDFs, and its
  sends are reported as failed.

### Behaviour changes

- Every offer email carries the offer as a PDF, in the layout of the PDF
  download: the reseller's own copy, without offers made for another reseller.
  The PDF is kept exactly as it was sent, also when prices change later, and
  the list of resellers under the offers links to it. It is deleted after six
  full calendar years. A reseller whose PDF is missing is reported as failed
  and gets no email, and so is one the group has no finalized offer with a
  price for. The shipped email texts mention the PDF; a text a farm changed
  under "Email templates" stays as it is.
- Every PDF is written in the farm's language, whatever language the person
  creating it uses: offers, delivery notes, invoices (with their e-invoice
  data), the printed lists and the labels, their file names included. PDFs
  stored before this update stay as they are. When the farm's language can't be
  loaded, for example on a lost connection, no delivery note or invoice is
  finalized, no invoice cancelled and no offer sent; a message asks to reload
  the page.
- Creating an invoice or a summary invoice on the invoices page from a delivery
  note that is still a draft finalizes the delivery note, and now stores its
  PDF too. Without it, the delivery note could not be sent by email. For a
  delivery note finalized that way before, finalizing its invoice on that page
  stores the missing PDF; a summary invoice does so for its deliveries in the
  year shown.
- Emails show names with an "&" correctly in the subject and in the plain-text
  part: "Müller & Söhne" instead of "Müller &amp; Söhne". Links in the
  plain-text part are no longer altered that way either.
- When invoices, delivery notes, offers or reminders are sent to several
  resellers at once, the result list gives the reason an email was not sent in
  the language of the person reading it, no longer always in English; only
  an unexpected technical error still comes in English.
- A size without a name shows as everywhere else in the app in the list of
  charges, a member's payment plan and the share weights CSV: "HALB", "GANZ" or
  "X" in German instead of "Half", "Full" or "Onesize", and "XL" instead of
  "Xl".
- The share planning's "sum € per share" row compares a size without a sum of
  article prices with its net price per delivery, worked out from the gross
  price and its tax rate, so the comparison stays net like the articles it
  sums.
- When jasmin runs inside a host application that syncs the share types, the
  sizes table shows the prices button again. The prices dialog there shows the
  host's price net of tax and lets the office set only the sum of article
  prices of the rows the host brought; the solidarity and trial prices, their
  switches and the dialog's introduction are left out.
- In a size's prices dialog the sum of article prices can be changed only on a
  current or future row; a row that ended before today keeps its sum.
- Each row of a share type's sizes can carry a name, such as "Familienkiste",
  set in a new column of the sizes dialog. Wherever the size is shown — office
  pages, member and public pages, printed lists, emails, CSV exports, the
  payments texts — the name stands in its place ("Gemüse - Familienkiste"
  instead of "Gemüse - S"). On screen a
  table's columns grow with the longest name they show, in the lists of
  subscriptions and deliveries up to a limit where a longer name wraps, and a
  table that gets too wide scrolls sideways. Printed lists fit a name to its column: in smaller
  type, broken between words, and inside a word only where it doesn't fit
  otherwise. A new row of a size starts with the name of the row it follows.
  The share weights CSV keeps one column per size and heads it with the name of
  the size's last row in the range. When jasmin runs inside a host application,
  the name comes with the synced sizes and can't be changed in jasmin, and the
  sizes dialog shows the name instead of the size code.
- The table of share types ends with the active sizes, one below the other, and
  a green edit button beside them opens the sizes dialog. There, a size's target
  weights open from a button of the same kind. Both replace the labelled
  buttons.
- A composite size can be made up of any other size of its share type, not only
  smaller ones. The sizes dialog shows what it is made of in its row ("made of
  2 × M + 1 × S"). A size that is part of a composite size can't be made
  composite itself, nor can a later row of it while the composite size runs, and
  a size that is composite in some of those weeks can't become a part; the
  planning dropped such a part without a word.
  Existing sizes nested like this keep working as before; take the part out of
  the outer size to have it planned.
- After an upload of weekly share amounts, the estimate copied into the
  following week no longer includes share types with no delivery in that week,
  such as a share every other week.
- With the weekly share amounts imported, a week whose import is empty because
  nothing is delivered then stays empty when the week before is imported
  again, instead of getting that week's amounts back as an estimate. Amounts
  wrongly estimated into such a week are removed with the next upload, or the
  next visit inside a host application, from last week on.
- A file for the weekly share amounts that a later one replaced can be uploaded
  and applied again, for example to undo a correction. A file whose header row
  lacks required columns is refused even without other rows, and the missing
  columns are named once for the file instead of on every row.
- A delivery station added to weeks already planned now gets their planned
  amounts. If its pickup day moved, it keeps its own amounts from the day it
  left; otherwise it gets those of the day's other stations where they all
  have the same, else the long-term plan. The same goes for a station day that
  starts earlier, ends later or is reopened. Amounts the station already has
  are never changed, and weeks before the current one stay as they are. Weeks
  already missing a station's amounts aren't filled in: save their planning
  once.
- A new validity period for a station day that is still running, for a new
  capacity say, no longer brings back articles the office had removed from the
  planning of its weeks.
- Composing a share size of others after its contents were planned no longer
  counts its shares twice in harvest and stock, and dissolving it counts them
  under the size itself again.
- Emails go out correctly when the sender name contains a dot, a comma or
  similar characters, such as "Hof e.V.".
- The farm's phone number may have up to 50 characters, a delivery station's
  short name 200, a share type's short name 128 and an external code of the
  share import 300.
- When jasmin runs inside a host application, the delivery days page explains
  how a pickup location's delivery day follows from its pickup times there.
- jasmin starts inside a host application that brings its own user accounts
  without changes to its code. Sensitive actions there don't ask for the
  password again; the user's role decides.
- Inside a host application, emails to resellers work: single invoices and
  delivery notes, the copy to accounting, the test email, and the bulk sends
  of offers, documents and payment reminders. They use the shipped texts. The
  offer email lists the finalized offers with amounts and prices instead of a
  link to the order page, and ends with the order instructions from the
  settings or, without any, asks for a reply; check that text, as it was
  written for the offer PDF. A bulk send shows its progress in a window that
  has to stay open: closing it stops after the emails under way, and what
  already went out is skipped the next time, a payment reminder only on the
  same day. The email templates, the email log and the hourly limit don't
  exist there and are no longer shown.
- Inside a host application, a person who imported share amounts, or who
  created, cancelled or finalized something in jasmin, can be deleted there.
  The records stay, also finalized documents; only the name of who did it
  becomes empty.
- Inside a host application, a change that was taken back no longer imports
  that week again on every visit, and a week that becomes empty several times
  no longer ends in a server error.
- Inside a host application, the validity dates of the synced share types and
  sizes are still shown but can't be edited any more, as the host sets them,
  and the reseller list shows no login status and offers no invitation.
- A Redis that stops answering without closing its connections no longer hangs
  the app: a cache call or Huey's queue read gives up after 5 seconds (2 to
  connect), so requests fail with an error and the readiness check reports the
  cache, instead of every request thread waiting until Redis comes back.
- Several pages and dialogs no longer flash default values for a moment while
  they open: the settings pages, the weekly staff plan, the order and day
  pickers and the language and theme on sign-in show the right values from the
  start. The rich-text editor keeps unsaved edits when the interface language
  changes while it is open, and the two-factor setup never shows the QR code of
  an earlier setup attempt.
- Erasing a person under the GDPR also removes their two-factor
  authenticator and recovery codes.
- An admin can reset another user's two-factor authentication on the users
  page ("Reset 2FA"), for someone who lost both the authenticator app and the
  recovery codes. It asks for the admin's password first (and the
  authenticator code too while `STEP_UP_REQUIRES_TOTP` is on), and it is not
  offered for the admin's own account. Each reset writes a
  `2fa.reset_by_admin` line with both users' ids to the backend log.
- Setting up two-factor authentication now sends the account's owner an email
  in their language, so a setup made by someone with a stolen password doesn't
  go unnoticed. It also goes out while onboarding mode is on, and an admin can
  adjust its text under "Email templates – General" ("Two-factor sign-in set
  up"). A tenant without its own SMTP server sends none.
- An active share article or extra article with the name, unit and
  "purchased" flag of another active one is refused, now regardless of upper
  or lower case, and also in the CSV import: the row is reported and the
  existing article stays as it was. The import only ever creates articles; it
  never overwrites one.
- An article in use keeps its name, unit and "purchased" flag; to change one,
  deactivate the article and create its successor under the same name.
  Reactivating the old one is refused while the successor is active.
- Two active crates, storages or commissioning plots can no longer share a
  name, ignoring upper and lower case; an inactive one's name can be taken
  again. Before, these lists refused a repeated name only in the same case,
  but also an inactive one's.
- A crate in use keeps its name, as delivery notes and invoices show it; to
  rename one, deactivate it and create a new crate.
- A number or other value that must be unique, such as an article number,
  is refused in the office's language when another record already has it, in
  the lists and in the CSV import; the import's list of failed rows names the
  column that value is in.
- The share article, extra article and crate lists lock those cells only
  while other records use the article or crate, the rule saving follows: one
  that has nothing but its prices can still be renamed there, and an article
  used only in the share planning shows its cells locked instead of refusing
  the save.
- Each list's description says what has to be unique in it, such as a name
  or a number, and whether inactive entries count.
- "Create offer proposal" no longer fails when an article in the week's
  forecast has a description longer than 40 characters. Before, one such
  article stopped the proposal for the whole week, every offer group
  included. Offers and the order, delivery-note and invoice lines now take an
  article's description whole, up to its 500 characters; a line refused more
  than 200 before.
- The GDPR data export no longer has a login-history section, which was
  always empty: sign-ins go to the security log, kept up to a year, not to the
  database. The default privacy policy now says so and offers a copy of a
  member's entries on request; a farm with its own privacy policy may want to
  add the same.
- A customer's GDPR export and erasure no longer take in mail just because it
  went to an address on their contact, which the customer can set to anyone's:
  they take the mail linked to the customer's records, and mail to the login and
  invoice addresses. Offer emails are now linked to the customer they went to,
  so they stay in; offer emails sent before this update and to a contact
  address other than the login's are left out of both, export and erasure,
  until they expire after 90 days.
- Uploading a member or cooperative-share list again no longer adds anything a
  second time. A member row whose names, email addresses and birth date match an
  existing member's is skipped as already imported, as is a person the file
  lists twice. A cooperative-share row is skipped when its member already held
  cooperative shares before the upload, even if the amounts in the file were
  changed; further shares for that member go in through the cooperative-share
  list. The preview shows the skipped rows before anything is saved.
- Copying a week of the weekly staff plan now also puts back the employees
  an entered absence took out of the source week. Each returns to the cells
  they held on that weekday in the latest of the eight weeks before it, as
  long as they are not absent again in the new week. A cell someone else
  already holds, such as a stand-in, moves to the next free row of its
  category; nobody is taken out. The message after the copy names who came
  back, and a warning those for whom no row was left. An employee the source
  week leaves out without an absence stays out.
- The signature on a contract, the cooperative-share contract or a
  subscription contract, can no longer be revoked like a consent: a contract
  ends by its cancellation. The member's consents and "My data" show no
  revoke button on it, and a revoke sent anyway is refused.
- Consent records can no longer be deleted or edited, by the office either;
  a consent ends by being revoked or by a newer version, and the record
  stays as evidence.
- The dialog for publishing a consent document no longer offers the kind
  "terms", which no sign-up or page asks anyone to accept; documents and
  consents already stored keep the kind. The members settings no longer show
  the "Paper signature for cancellation of membership" switch, which had no
  effect; its stored value is kept.
- A rejected member's confirmation dialog offers "Re-open application": the
  rejection and its reason are cleared, and the member waits for confirmation
  again and is confirmed the normal way. Subscriptions the rejection rejected
  stay rejected, and the login it deactivated stays inactive until the office
  re-invites the member. No email goes out until the confirmation.

- Finalizing the share planning now also fixes the extra percentages the
  packing lists add: an article's on the commissioning list for packing, and
  an article's and a delivery station's on the bulk packing list. Changing
  one of them later no longer changes the lists of a finalized week;
  unfinalizing lets them follow the article and the station again. Weeks
  finalized before this release keep the percentages of the day it is
  deployed.

- Configuration › Users has an info icon beside each account status that
  says what it means, such as an account that can't sign in until an
  invitation is accepted. The user info now explains "Pending approval" as a
  self-registration waiting for the office to approve the member.
- The description of the farm's email under Configuration › General names only
  what applies to the farm: the offers, delivery notes and invoices only where
  it sells to resellers, and the members' notices only where it keeps its own
  members rather than importing its weekly share amounts.
- The reseller list no longer shows the "Offer as email" and "Delivery note as
  email" boxes, which had no effect; the values already set are kept.
- A member's cooperative shares no longer have the "Pay in monthly
  installments" box: a tick there was never saved.
- A member's page now shows their trial subscriptions too, marked "trial
  subscription", with their deliveries.
- The email templates under Configuration are listed in the order the emails
  go out: for members from the registration through the waiting list and the
  trial subscription to leaving, for resellers the offer, delivery note,
  invoice and reminder. Before, they were sorted by internal name.
- A waiting-list offer the member declined or let expire no longer shows as an
  unapproved subscription under Subscriptions, nor as awaiting confirmation on
  the member's page. The waiting list keeps it at the bottom, marked "Offer
  declined" or "Offer expired", until the office deletes it.
- For the office, the share weights under the boxes packing list have the
  arrow after a share that opens its share type's sizes, and the pickup lists
  the arrow after a member that opens the member's page. The crates list heads
  its number column "Art. no." like the articles, and the default amounts call
  their unit column "Unit". The tour lists' and the station fees' station
  column is wider.
- The delivery stations' "#" column takes only whole numbers and sorts them as
  numbers, station 9 before station 10; a cleared number is saved as none
  instead of being refused.
- Under reseller payments, a cancelled invoice shows "Cancellation" and the
  cancellation's number beside its own number, as under invoices, rather than
  in the buttons column.
- For the office, the share amounts split per delivery station have the arrow
  after a station that opens it, as the jokers overview has.
- Every table's note column has the same width, the one the documentation and
  reseller lists already had: wider on the members, planning, packing and
  forecast tables, narrower on the waste log. The crates list's note still
  fills its row. The cultivation batches call it "Note" in English too.
- Article numbers, PLUs and the "#" of delivery stations, offer groups and
  product groups share one column: at the left, equally wide, and sortable,
  whole numbers as numbers. The offer groups can now be sorted by number and
  the market prices by PLU.
- The variety column has one width on orders, offers, delivery notes,
  invoices, PLUs and market prices, with its text at the left.
- The reseller and supplier lists explain their active flag, as the other
  lists do: an inactive reseller is left out of the reseller choice and can no
  longer be linked to a customer login, an inactive supplier out of the
  supplier choice.
- The price columns of orders, delivery notes, invoices and purchases have
  one width each, and a 0 % VAT rate shows as such instead of blank. A line's
  net total is empty while the line has no amount, and 0.00 once it has one
  but no price. The scale tax codes show their rates in the farm's number
  format.
- The delivery notes, invoices and reseller payments show their dates,
  document numbers, net totals and sent flags alike, with the dates centered.
  The invoices can now be sorted by net total, and their accounting flag is
  called "sent to accounting", as on the payments page. The delivery notes of
  all resellers no longer show the reseller a second time at the end of the
  row.
- For the office, more names have the arrow that opens their record: the
  delivery station on a member's share deliveries, the article in both tables
  of the stock log and on the reseller labels, and the share on the delivery
  exceptions.
- The crate columns of the offers, the harvest planning, the article list and
  the sizes have one width, and so do the amount columns of an order, its
  delivery note and its invoice, and the name column of every list.
- A member's sent emails list their columns in the email log's order, and
  the email log can be sorted by purpose too.
- The login status on the members list shows once a new member is saved, as
  on the resellers list.
- An article bought from several suppliers in one week shows its planned
  purchase once, on the purchase list, in its PDF and on the purchase
  documentation: on the row of the supplier it is planned with, or, where that
  supplier has none, on the purchase documented from another one, which shows
  it under that other supplier's filter too. The stock comes off the article
  once, shared out over its suppliers' rows. Before, every supplier's row
  showed the whole plan, and the list asked for it once per supplier, next
  week's amount included. On the purchase documentation, the row showing the
  plan can be deleted while the article has another row, which then shows it.
- The share article list is called "List articles for shares" in English
  ("Liste Artikel für Anteile" in German) instead of "List vegetables/fruits",
  and the article dialog and the article choice say "article" instead of
  "vegetable/fruit" too.
- The weekly email about overdue ops checklist items carries each item's
  whole runbook instead of only its first line, and the CSP audit's runbook
  runs `journalctl` with `sudo`, which reading the container logs needs.
- The weekly staff plan's day columns are all as wide as the longest
  employee name, not each as wide as the longest name planned in it, and its
  empty cells, like those of the tour planning, show nothing.
- German pages no longer show raw text keys where a text was meant to be left
  out, as they have since the i18next upgrade: in the empty cells of the weekly
  staff plan and the tour planning, under the cultivation plot list's title,
  and in the "About Jasmin" dialog, which also drops its "What makes Jasmin
  special" heading in English.
- The super-admin "Create New Tenant" dialog notes that, while the origin
  gate is on (`BUNNY_ORIGIN_SECRET`), a new tenant's host has to be in the
  Bunny pull zone, with its DNS pointing at Bunny, before it gets any answer.

## v2026.12.07.2

### Before or after deploying

- A new migration adds the farm's chosen terms to the tenant settings; it
  only adds two empty columns.
- Where jasmin runs inside a host application, update the host's sync before
  an office starts a share delivery day anew (see below): the sync must
  reopen an ended delivery day only when no later row of its weekday exists,
  and reopen a station day only while its delivery day is open. Otherwise
  the host's next sync fails for the weeks before the new start.

### Behaviour changes

- Configuration › App has a new card, "Begriffe": the farm picks what the
  German texts call the places members collect their shares (Verteilstation,
  Abholort or Depot) and its share types and sizes (Anteilstyp and Größe, or
  Produktanteil and Anteilsgröße). The texts, the printed lists and the
  registration follow the choice; the English texts keep their words. A farm
  that picks nothing keeps today's words; when jasmin runs inside a host
  application, it gets the host's (Abholort, Produktanteil, Anteilsgröße).
  Some German texts are worded a little differently so they read right with
  every choice, the short
  "Station" is now the full word, and the older "Anteilsart", "Variante" and
  "Ernte-Anteil" follow the choice too.
- Share terms are the same throughout, in German and English. In English a
  share type's sizes are called sizes everywhere, never "variations"; the
  German texts use the farm's word (by default "Anteilsvariante"). The English
  sold-out and waiting-list messages now say a size is sold out, not the whole
  share type, since capacity is per size. Share options (such as the harvest shares) are
  called share options ("Anteilsoption"). The registration and the members'
  own pages simply say "share" ("Anteil") instead of "vegetable share",
  "harvest share" or "share variation".
- When jasmin runs inside a host application, a share type the host syncs in
  can arrive without a share option. Configuration › Sizes then asks at the
  top to pick one for each, and until then the share type shows on no
  planning page; a banner on the planning pages points this out. A share
  type's share option can't change anymore once contents are planned for its
  sizes. Share types synced in before keep their share option.
- Configuration › Sizes shows a card for each share option that has share
  types, open instead of folded; the "active" mark on the headings is gone,
  each row keeps its own status. Another share option is started with the
  picker above the cards.
- When jasmin runs inside a host application, Configuration › Delivery days
  can start a share delivery day anew from a later Monday, on a weekday the
  host already delivers on, to change its harvesting, packing, washing and
  cleaning days for good; the weeks before keep the old days. It keeps the
  number of tours of the day it follows.

- Hints that used to appear when hovering over a column heading, a button, a
  joker checkbox, a planned amount, an email's status, an email template's
  variable or the default offer group's lock now sit behind an info icon next
  to it. The email log's purpose column no longer shows the internal purpose
  code on hover.
- When jasmin runs inside a host application, the configuration's "General"
  page (the farm's name, contact, address, fiscal year and logo) is gone: the
  host syncs these details into jasmin.
- The VAT ID and the email for orders moved from Configuration › General to
  Configuration › Reseller documents, so a farm that runs jasmin inside a host
  application and sells to resellers can still set them; a farm that sells to
  no reseller keeps the VAT ID on General. The organic documentation switch has a card of its own under
  Configuration › App, which now also holds the organic control number and
  the organic logo.
- The share planning can plan per week: one amount per size for the whole
  week, written to every delivery station on every delivery day. It is
  offered for weeks with more than one delivery day, and can be the farm's
  default under Configuration › Commissioning. "Plan by days" is now called
  "Plan per day". The default stays per day. "Plan by tours" is offered only
  for weeks where a delivery day has more than one tour; before, it showed
  greyed out.
- The delivery notes' "Send delivery note to reseller" button shows only its
  icon; the info icon beside it says what it does.
- Configuration › Delivery days uses the same "Hide inactive" switch as the
  lists, on by default: delivery days that have ended are hidden, while days
  that start later stay visible (the old "only active days" switch hid them
  too).
- The share planning's article column has the office's open-article arrow
  too.
- The storage log has left the commissioning sidebar; a link at the bottom of
  the current stock page opens it.
- The share planning's backup is planned the way the page plans: per week,
  per day, per tour or per delivery station. Where a row's backup amounts
  already differ below the page's mode, it opens in the finer one, so saving
  doesn't level them.
- A share type's "Additional share" checkbox stays editable until
  subscriptions hold its sizes; before, its first size locked it. Where a
  host application syncs the sizes into jasmin, it can now be set at all.

## v2026.12.07

### Before or after deploying

- The one-shot command `recompute_donation_joker_shares` is gone. If it hasn't
  run on your installation yet, run it before deploying this release.
- Public self-registration now has a rate limit of its own (see below). Where
  you raised a tenant's member or user creation limit for a sign-up campaign,
  raise its "Public registration" limit the same way in the super-admin
  platform after deploying.

### Behaviour changes

- Cancelling a base share now cancels the member's additional shares from the
  same date, unless another base share still covers them; an additional share
  that would only start later is ended before it starts.
- An additional share can only be confirmed once confirmed base shares cover
  its whole term, so confirm the base share first.
- An additional share may now run across a base share's renewal, when the
  base share and its renewal cover it together.
- Whether a share type is an additional share can't be changed anymore once
  subscriptions hold its sizes.
- The forgot-password, reset-password and set-password pages have the
  language switcher, and a language picked before signing in is saved to the
  profile at sign-in.
- The share articles' price export leaves out extras.
- Public self-registration has its own rate limit (300 a week, 10 a minute),
  shown and adjustable on the tenant in the super-admin platform. It no longer
  counts against the office's member and user creation limits.
- The offer PDF and the PDF of the resellers' commissioning list can be created
  again; since v2026.12.06 they failed with an error.
- For the office, a small arrow after a supplier, reseller, delivery station or
  article in a table opens its edit form right there; after a member it opens
  the member's page, and after a subscription's share type variation the
  variations of that share type. The reseller form has the invoice settings a
  click away, the delivery station form its delivery days, member info and fee.
- The share article form groups its fields under headings (use, weight and
  count, packing, harvest, resellers, purchase) and leaves out the fields of
  columns the farm has hidden.
- A purchase's organic status now comes from its article and can't be set per
  purchase. Where the supplier holds no certificate for the week, the status
  shows in red instead of the save being refused.
- Share contents planned from now on keep the piece weight they were created
  with, so changing an article's piece weights later doesn't change their
  statistics; older share contents still follow the article.
- A reseller order line added by hand and finalized from now on keeps its
  packaging-unit size when the article's default changes later.
- When the harvest planning is recomputed, a harvest's crate and amount per
  packaging unit stay as the gardeners set them instead of going back to the
  article's defaults.
- An article's name, unit, bought-in flag and organic status can't be changed
  once it is in use, share contents included; an article price that has ended
  can't be changed, and one that has begun can't be deleted.

## v2026.12.06

### Before or after deploying

- `scripts/deploy.sh` now runs the new release's migrations on a copy of the
  live database before it starts the release, in a throwaway postgres
  container. A migration that fails there stops the deploy with the running
  release untouched. Docker's storage needs room for one more copy of the
  database while it runs.
- The frontend builds on Node 24; `deploy.sh` picks the new image up by itself.
  Building the frontend outside Docker needs Node 24 too.

### Behaviour changes

- Logging out ends that sign-in for good, also when a copy of its session
  token is in other hands: the copy stops working within 15 minutes. Signing in
  again in a browser whose session was taken over ends the other party's copy
  the same way.
- The share planning's stock column, now "Stock of the week", also adds the
  purchases entered for the current and future weeks and subtracts the waste
  entered for them. Planned purchases count once they are entered.
- A farm that hasn't uploaded its own app icon now gets a white jasmine flower
  on green instead of the "J" placeholder. An installed app shows it once the
  phone refreshes the app's icon, which it does on its own schedule.
- The app icon and the app's home-screen name moved from Configuration › General
  to Configuration › App, into a card of their own, "Installed app".

## v2026.12.05

### Before or after deploying

- `docker-compose.yml` now passes `TWO_FACTOR_REQUIRED_ROLES` to the backend
  and the worker. If your `.env` sets it, two-factor authentication becomes
  mandatory for those roles with this deploy.
- Sign-in emails (codes, password resets) are now sent by the Huey worker. Make
  sure the `huey` service is running, or these emails stay queued.
- Reload browser tabs left open across the deploy: an old tab counts the week's
  harvest twice in the share planning's "still free" figure until it is
  reloaded.

### Behaviour changes

**Sign-in and sessions**

- A session ends 30 days after sign-in, however often it is refreshed.
- On tenant logins, a refresh token reused more than 60 seconds after it was
  rotated or logged out ends that sign-in, on whichever device holds it; the
  user's other sign-ins go on. A browser that lost the response to a refresh
  counts as reusing it too, and has to sign in again.
- For roles that require two-factor authentication, a refresh ends sessions
  that were signed in with a password only.
- Setting up two-factor authentication from a running session asks for the
  password again and ends the user's other sessions; setting it up at sign-in,
  where a role requires it, ends every existing session.
- Token refresh and logout are rate-limited to 120 requests a minute per IP;
  starting and confirming two-factor setup share the login's 20 a minute; the
  waiting-list offer links get 20 a minute.
- Super-admin tokens are checked more strictly.

**Share planning and stock**

- The share planning's stock column is now "Stock + harvest": for the current
  and future weeks it adds the harvests already entered for the week, so a
  harvest recorded on Monday can be planned with on Monday. Past weeks keep the
  stock at the start of the week.
- "Still free" counts the entered harvest against the forecast instead of
  adding both.
- The stock is taken per storage: a counted balance where there is one, the
  calculated one elsewhere.
- "Available by current stock" adds a packing day's harvest storage by
  storage: a planned harvest counts only in a storage whose harvest of that day
  is entered.
- An entered harvest of an article without a plan for the week gets its own
  row; editing such a row fills in the standard amounts.
- Confirming the expected stock or finalizing the stock records a negative
  balance as 0.
