# Changes for a host application

What a host application that installs jasmin as a package, and syncs its own
delivery stations, share types and amounts into it, has to do to move to a
release: dependencies to add, settings to set, calls of the sync to adapt. One
section per release tag that needs something (`vYYYY.MM.DD`, cut with `make
release`); work not yet released collects under `Unreleased`. A release without
a section here needs nothing beyond updating the package. What users of jasmin
notice is in `CHANGELOG.md`.

## Unreleased

- Migrations `commissioning.0070` and `tenants.0037` drop columns that packages
  older than v2027.01.01 still read and write: stop every process of such a
  package before migrating. Once they have run, such a package no longer works
  with the database. You can update to this release from any older one.
- Create a share type also for a product type whose delivery cycle jasmin has no
  value for, such as freely chosen delivery weeks: send `"delivery_cycle": None`.
  Where the sync raises an error for it, as it may today, one such product type
  stops the sync of everything else. jasmin then estimates its amounts for every
  week, and the real amounts replace the estimate.
- Recommended, not urgent: send a changed delivery cycle of a product type to
  jasmin. Until now the sync sends it only when it creates the share type, so a
  type changed from weekly to every second week stays weekly in jasmin. jasmin
  uses the cycle only to estimate the week after the last one you send, by
  copying that week's amounts: with the old cycle it expects boxes in a week
  without delivery, or none in a week with one, until your next sync sends that
  week.

  In the sync of the product types, after the missing share types are created, go
  through the product types that already have a share type in jasmin:
  1. Translate the cycle as for a new type: weekly to `WEEKLY`, odd weeks to
     `ODD_WEEKS`, even weeks to `EVEN_WEEKS`, every four weeks to
     `ALL_FOUR_WEEKS`.
  2. If jasmin has no value for it, leave the share type as it is, and raise no
     error.
  3. Take the share type with the latest `valid_from` of that name, as your sync
     does. If the value differs from its `delivery_cycle`, send
     `{"delivery_cycle": <value>}` as a PATCH through `ShareTypeViewSet`, and
     nothing else with it. Compare first, so that an unchanged type is not
     written on every run.

  From then on the host's cycle wins over one the office picks in jasmin.
- Add jasmin's middleware for the change log, so that each entry names who made
  the change: put
  `"apps.shared.audit_log_middleware.JasminAuditlogMiddleware"` into `MIDDLEWARE`,
  in the same block that adds jasmin's tenant middleware, anywhere after Django's
  `AuthenticationMiddleware`. Use this one instead of the package's own
  `auditlog.middleware.AuditlogMiddleware`, and don't add both: it looks the user
  up when an entry is written, so it also knows someone whom Django REST
  framework signs in later. Without the step the entries say what changed and
  when, but not who did it. Entries written before stay without a name.

  Each entry then also holds personal data: the user's email address, which stays
  in it when the account is deleted, and the IP address of the request. Include
  both in your own erasure and in your record of processing activities. The
  address is read from `X-Forwarded-For`, counted from the right by
  `TRUSTED_PROXY_COUNT`, which is 1 while the setting is missing: set it if more
  than one proxy stands in front of the application.
  `AUDITLOG_DISABLE_REMOTE_ADDR = True` leaves the address out.

  A change made outside a request, in a worker or a management command, still has
  no name. A sync that runs while someone opens a page is recorded under that
  person.

  jasmin also writes a change of a protected setting (billing, collection day, tax
  rates, onboarding mode) as a warning to the logger `authz`; let that logger
  through if yours drops warnings.
- Recommended: allow only your own pages to embed jasmin. If your
  `X_FRAME_OPTIONS` is `ALLOWALL`, browsers ignore the header, as that value
  doesn't exist, and any website can show your pages in a frame and lay its own
  buttons over them. Wrap the two views that serve jasmin, the page with the frame
  and the one inside it, and leave the setting for the rest of your site as it
  is:

      from django.views.decorators.clickjacking import xframe_options_sameorigin

      path("jasmin/home", xframe_options_sameorigin(TemplateView.as_view(template_name="jasmin-dist/dist/index.html")), name="jasmin_home"),

  and the same around the `.as_view(…)` of the route `jasmin/`. Use `SAMEORIGIN`,
  not `DENY`, which would leave the frame on your own page empty. If you embed
  jasmin's page on another domain on purpose, leave the step out.

  Afterwards open jasmin once: it must appear as before, and both addresses must
  answer with `X-Frame-Options: SAMEORIGIN`. Without the step nothing breaks: with
  a session cookie on `SameSite=Lax`, Django's default, a foreign website's frame
  gets no session, so the step mainly protects against other pages on your own
  domain.

## v2027.01.01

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

  The first run deletes everything that is past these periods by then. If you
  move the stored files as described next, move them before the jobs run for the
  first time. Without the step nothing breaks, but the files stay and a changed
  invoice goes unnoticed.
- Delivery notes, invoices, offers, pictures and logos can now be opened inside a
  host. jasmin links to a stored file with a signed address that is valid for
  about a day; `core.protected_media.protected_media_view` checks it and, where
  `JASMIN_HOST` names a host, sends the file itself. If you planned to write a
  media view of your own, the route in step 4 takes its place; the other steps
  still apply. Without the steps below nothing changes: the links lead to a 404,
  and sending documents by email works as before.

  Before anything else, check whether your proxy publishes the folder. Take the
  file name of a stored invoice from `MEDIA_ROOT/invoicesresellers/` and open
  `https://<your host>/media/invoicesresellers/<file name>` in a private window.
  A 404 is right. If the PDF opens, anyone with the address can read invoices
  and offers without a login: take the rule out of the proxy at once, don't wait
  for this release. The proxy must pass `/media/` to Django and never serve
  `MEDIA_ROOT` itself.

  Then, in one deployment:
  1. Put `MEDIA_ROOT` on a volume that every container running jasmin's code
     mounts, the workers that run the upkeep jobs included. Check the path: a
     volume beside the folder keeps nothing, and the files are gone with the next
     container. If the folder is not on a volume yet, copy the files out of the
     running container before you replace it. Your own folders in `MEDIA_ROOT`
     belong on the volume too, as an empty volume mounted there hides them: check
     after mounting that they are on it.
  2. Where jasmin is switched on, make its storage the default one:
     `STORAGES["default"]["BACKEND"] = "core.protected_media.SignedTenantFileSystemStorage"`.
     It keeps the files in `MEDIA_ROOT/<schema name>/`, where the schema name is
     the one your connection reports for jasmin's tenant.
  3. Your own file fields use the default storage too. Give each of them
     `storage=FileSystemStorage()` (from `django.core.files.storage`), so their
     files stay where they are. `makemigrations` then writes a migration that
     changes no column. Check the packages you installed as well: one with file
     fields and no storage of its own would use jasmin's.
  4. Where jasmin is switched on, add the route, at the root and not below a
     prefix:
     `path("media/<path:path>", protected_media_view, name="jasmin_media")`.
     The view needs no login, as the signature is the key. You can wrap it in a
     permission check of your own, since the browser sends your session cookie
     with these requests, but one that asks for a manage permission hides the
     pictures and documents from staff without it.
  5. Make sure `SECRET_KEY` is a secret value of your own and not a default from
     the source code. Whoever knows it can sign addresses. Changing it logs
     everyone out, breaks the signed links you have already sent, and changes
     whatever else you derive from it, such as a password computed with
     `salted_hmac`. If you have to change it, put the old value into
     `SECRET_KEY_FALLBACKS` for a while so links already sent keep working, but
     not when the old value is the public default.
  6. Stop the application and its workers, move jasmin's folders, and start the
     new version:

         cd <MEDIA_ROOT>
         mkdir -p <schema name>
         mv deliverynotesresellers invoicesresellers offersresellers share_imports pictures_delivery_station pictures_share_type_variation consent_documents logos bio_logos app_icons <schema name>/

     `mv` may only complain about folders that don't exist. If it says a
     directory is not empty, the new version has already stored files there:
     merge that folder by hand and overwrite nothing. Afterwards none of these
     folders may be left directly in `MEDIA_ROOT`. The database needs no change.

     A file left behind can't be opened or emailed any more, and jasmin doesn't
     delete it when its retention period ends. So move the files before the
     upkeep jobs above run for the first time: a run between the new storage and
     the move deletes the entries of old imports and offers, and their files stay
     for good.
  7. Recommended: keep the query string of `/media/` out of your access logs. It
     holds the signature, which opens the file for a day.

  Afterwards, open a delivery note and a picture from jasmin. The same address
  without `?st=…` must answer 403. To go back to the older package and its
  storage setting, move the folders back into `MEDIA_ROOT` first: it looks for
  the files there, and emailing an older document fails otherwise.
- Install the system package `ghostscript` in the image that runs jasmin, in the
  development image too: one more name in the `apt-get install` line. jasmin
  turns each invoice PDF into an e-invoice with it, a PDF/A-3 that carries the
  XML. It needs version 9.50 or later; Debian's own package is 10.x. The color
  profile comes with jasmin, and no further fonts are needed.

  Without the step invoices are stored and emailed as plain PDFs with the XML
  beside them, the e-PDF download opens the plain PDF with a warning, and each
  new invoice logs `factur-x PDF/A-3 conversion failed`.

  To check, run `docker run --rm --entrypoint gs <image> --version`, which prints
  the version. Then download the e-PDF of an invoice that has an XML. A file must
  be downloaded, not a PDF opened in a new tab, and its attachments must list
  `factur-x.xml`. If either fails, look into the log: `sRGB profile missing`
  means that your build of the package left out the color profile,
  `apps/commissioning/services/facturx_assets/srgb.icc`. If you also move the
  stored files (see above), check this after the move.

  Invoices stored before the step need no repair for the download, which builds
  the e-PDF from the stored PDF and XML. Their stored PDF stays a plain one,
  though, so emailing such an invoice again still sends the plain PDF with the
  XML beside it.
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
