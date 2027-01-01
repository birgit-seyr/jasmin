# Changes for a host application

What a host application that installs jasmin as a package, and syncs its own
delivery stations, share types and amounts into it, has to do to move to a
release: dependencies to add, settings to set, calls of the sync to adapt. One
section per release tag that needs something (`vYYYY.MM.DD`, cut with `make
release`); work not yet released collects under `Unreleased`. A release without
a section here needs nothing beyond updating the package. What users of jasmin
notice is in `CHANGELOG.md`.

## Unreleased

- Migration `commissioning.0067` stops if a delivery station day still has a tour
  number below 1, which only one saved before October 2026 can have. Set such
  days to 1 in a shell, per tenant
  (`DeliveryStationDay.objects.filter(tour_number__lt=1).update(tour_number=1)`),
  and migrate again. It also drops columns that packages older than v2026.12.05
  still read: stop every process of such a package before migrating.
- `SharesDeliveryDayViewSet` refuses another `day_number` for a delivery day in use
  with a 409, `shares_delivery_day.weekday_locked`. To move deliveries to another
  weekday, end the day and create a new one. Sending the stored number again stays
  allowed.
- Schedule four upkeep jobs in the host's own scheduler. jasmin runs them in its
  background worker, which a host doesn't start, so there nothing runs them yet.
  Each is a function without arguments that goes through every tenant itself:
  - `apps.commissioning.services.scheduled_upkeep.check_all_invoice_hashes`,
    nightly: compares the finalized invoices with their sealed hashes and emails
    `ADMINS` when one has changed;
  - `apps.shared.tenants.rate_limits.prune_action_rate_log`, daily: deletes the
    rate limits' records older than 30 days;
  - `apps.commissioning.services.scheduled_upkeep.prune_stale_import_batches`,
    weekly: deletes share imports that failed or were only previewed, with their
    files, after 90 days;
  - `apps.commissioning.services.scheduled_upkeep.prune_offer_pdfs`, weekly:
    deletes the PDFs of sent offers after six full calendar years and those never
    sent after a week.

  The first run deletes everything that is past these periods by then. Without
  the step nothing breaks, but the files stay and a changed invoice goes
  unnoticed.
- A share size's `description` and a station day's `special_instructions` are
  stored exactly as sent when they hold no `<`: a name such as `Obst & Gemüse`
  stays that way, where v2026.12.31 turns it into `Obst &amp; Gemüse`. A sync
  that finds its sizes by their description needs no change for such names.
  Update straight to this release and skip v2026.12.31: its migration
  `commissioning.0060` rewrites the names already stored, and the sync then no
  longer finds those sizes. If v2026.12.31 has already been migrated, set the
  affected descriptions back to the host's names in a shell before the next
  sync. A text with a `<` is still cleaned and respelled as described under
  v2026.12.31, so a size's name must not contain one.

## v2026.12.31

- Recommended: put `core.parsers.SizeLimitedJSONParser` in place of DRF's
  `JSONParser` in `REST_FRAMEWORK["DEFAULT_PARSER_CLASSES"]`. DRF parses a JSON
  body whole in memory, at about 26 MB per MB for a hostile one, and Django's
  upload limits don't apply to it. The parser answers a JSON body over 5 MB with
  status 413 before parsing it; a `JSON_BODY_MAX_BYTES` setting changes the
  ceiling. Without the step everything works as before.
- Migration `commissioning.0063` allows only one additional purchase without a
  supplier per article, unit, size, storage and week, and stops where two such
  rows already exist, which only two requests at the same moment could have
  made. The error names the doubled row. Delete the surplus one in a shell
  (`AdditionalTheoreticalPurchase.objects.get(pk=…).delete()`), not in SQL, so
  that its planned stock movement goes with it, run `manage.py
  reconcile_current_stock --fix`, and migrate again.
- A share size's `description` and a station day's `special_instructions` are
  HTML, and jasmin now cleans them when they are written: only headings, bold,
  italic, underline, strike, lists, colours and links stay. What stays is
  respelled: a plain `&`, `<` or `>` comes back as `&amp;`, `&lt;` or `&gt;`, a
  link gains `rel="noopener noreferrer"` and loses its `target`, and a style
  keeps only its colours, written as `color:rgb(230, 0, 0)`. Nothing is
  refused. A sync that compares what it sent with what jasmin holds compares
  against the HTML jasmin returned, or it writes the field again on every run.
- A tenant's mail no longer logs in with the host's own `EMAIL_HOST_USER` /
  `EMAIL_HOST_PASSWORD`. Until now it did when the tenant's email settings
  named the host's `EMAIL_HOST` and `EMAIL_PORT` and stored neither a username
  nor a password. If a tenant sends that way, store the login in its email
  settings (`TenantEmailConfig.smtp_username`, `smtp_password`), or its mail
  goes out without a login and the mail server refuses it. Tenants with a
  stored login, and hosts that configure `MAILERS`, need nothing.
- The package depends on `psycopg >= 3.3` in place of `psycopg2-binary`. Django
  uses psycopg 3 as soon as it can be imported, also while psycopg2 is still
  installed, so the host's own database access moves to it too. jasmin asks for
  plain `psycopg`, which needs the system's libpq: replace `psycopg2-binary` in
  the host's dependencies with `psycopg[binary] >= 3.3`, or with `psycopg[c]`
  where the image has a compiler and libpq's headers to build it and libpq to
  run it. Without the step an image without libpq stays on psycopg2 while that
  is installed and doesn't start once it is gone, and an image with libpq runs
  psycopg's slow pure-Python implementation. Search the host's own code for
  `psycopg2` imports, for `except` clauses on its error classes and for `IN %s`
  with a tuple, and run its tests on the new driver before deploying.

## v2026.12.22

- Add `nh3 >= 0.3.8` to the dependencies of the package. jasmin cleans the
  HTML of its e-mails to resellers with it, and the e-mail modules don't
  import without it.
- Raise `django-encrypted-model-fields` to `>= 0.8.0`. From this version a
  stored value no configured key decrypts raises an error when its row loads,
  where the old version returned the ciphertext. Inside a host the encrypted
  values are the IBANs of the resellers' contacts, the SMTP password of the
  e-mail settings and, where set, the HR system's API token. Before deploying,
  make sure each of them decrypts with `FIELD_ENCRYPTION_KEY`; one still stored
  as plain text is saved once more first, which stores it encrypted. Filtering
  by an encrypted field's value now raises `FieldError`; only `isnull` still
  works.
- Check that the database runs PostgreSQL 15 or later, the version jasmin
  needs. Several of its unique constraints treat empty values as equal
  (`nulls_distinct=False`), which only 15 and later enforce: on 14 Django only
  warns and leaves them out, and two requests at once can then store a stock
  balance twice. jasmin's own CI and stack run 18.

## v2026.12.16

- Migrations `commissioning.0049` and `commissioning.0050` stop where two
  active rows of a tenant carry the same name, upper and lower case ignored: two
  articles that also share `default_movement_unit` and `is_purchased`, or two
  crates, two storages or two plots. Deactivate or rename one of them before
  updating. `CHANGELOG.md` has the two queries that find them, under this
  release's "Before or after deploying".
- Where a share size is composed of others, run
  `manage.py recompute_virtual_size_shares` once after migrating, at a quiet
  time and not while an import runs. It corrects harvest and stock from last
  week on, where such a size could be counted twice. Without the step those
  amounts stay as they are.
