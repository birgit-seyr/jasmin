# CLAUDE.md

Guidance for Claude Code (claude.ai/code) when working in this repository.

Part 1 is the **rulebook** — standing instructions that always apply. Part 2 is
the **reference** — how the system is built and how to run it. New rules go in
the matching section of Part 1.

## Contents

**Part 1 — Rules**

- [Working agreements](#working-agreements)
- [Universal conventions](#universal-conventions)
- [Backend rules](#backend-rules)
  - [Per-app layout](#per-app-layout)
  - [Errors](#errors)
  - [API design & query params](#api-design--query-params)
  - [ORM & data hygiene](#orm--data-hygiene)
  - [Django coding style](#django-coding-style)
  - [Migrations](#migrations)
  - [Typing (mypy)](#typing-mypy)
  - [Hygiene gates](#hygiene-gates)
  - [Commissioning isolation](#commissioning-isolation)
  - [Scheduled work](#scheduled-work)
- [Frontend rules](#frontend-rules)
  - [Reuse the building blocks](#reuse-the-building-blocks)
  - [EditableTable](#editabletable)
  - [Structure & imports](#structure--imports)
  - [Data fetching](#data-fetching)
  - [Styling & accessibility](#styling--accessibility)
  - [i18n](#i18n)
- [Testing rules](#testing-rules)
  - [Backend testing](#backend-testing)
  - [Frontend testing](#frontend-testing)

**Part 2 — Reference**

- [Architecture](#architecture)
- [Commands](#commands)
- [Test fixtures & patterns](#test-fixtures--patterns)
- [Configuration files](#configuration-files)
- [Common workflows](#common-workflows)
- [Debugging & logs](#debugging--logs)

---

# Part 1 — Rules

## Working agreements

- **DO NOT commit.** The user commits manually.
- **No commit message before the code review and the checks.** Before
  suggesting a commit message or saying a change can be committed, run the
  `code-reviewer` agent over the whole uncommitted diff and the checks for what
  it touches, both on the code as it will be committed: `make check-backend`
  for a diff only in `django-core`, `make check-frontend` for one only in
  `react-core` (it runs the backend tests that read react-core files too), and
  the full `make check` for a diff in both or in anything they share —
  `schema.yml` and the generated client, the lock files, the Makefile, CI,
  Docker, compose or nginx config — and whenever unsure. Fix the failures and
  the blocking and should-fix findings, and name any finding left for the user
  to decide. A small fix made after them needs only the checks it touches — the
  affected tests and gates, and a look at the changed lines; a larger one, or
  one that reaches into other code, means running both again. Report what ran
  and its result alongside the message; if something couldn't run or still
  fails, say so instead of giving the message.
  They can run side by side as long as the reviewer reads only: a second test
  run would clobber the suite's schema.
- **Every commit message comes with its `CHANGELOG.md` entry.** Write it under
  `## Unreleased` in the same step, for whoever runs a fork: what to do before
  or after deploying (env vars, commands, services), and the behaviour users
  notice. Internal refactors, tests and tooling get no entry. Releases are cut
  by the user with `make release` (a `vYYYY.MM.DD` tag on main); never run it.
  It refuses while the newest E2E run on main isn't green
  (`--skip-e2e-check` or `SKIP_E2E_CHECK=1` overrides, with a warning).
- **A change that gives the host application something to do gets its
  `HOST-CHANGES.md` entry** under `## Unreleased`, in the same step: a new
  dependency of the modules it imports, a setting, a changed or newly refused
  field of a viewset or service the sync writes through
  (`apps/shared/tests/test_starts_inside_a_host.py` imports them). Written as
  steps for the host's developers. `make release` turns that section into the
  tag's only when it lists something. Two tests catch these changes:
  `test_starts_inside_a_host.py` holds the packages the host's modules load to
  its `HOST_DEPENDENCIES` list, and
  `apps/commissioning/tests/tests_viewsets/test_host_sync_contract.py` makes
  the sync's writes the way the sync makes them. A failure in either names the
  step the host needs.
- **The word "Tapir" never appears in a commit message, `CHANGELOG.md` or
  `HOST-CHANGES.md`.**
  Describe the case without the name: "when jasmin runs inside a host
  application", "the synced share types". Code, comments and tests may name it.
- **Never guess paths.** Always check which ones this repository actually uses —
  no reverse-engineering a plausible path.
- **One plain command per shell call — subagents included.** Read, search and
  edit files with the Read, Grep, Edit and Write tools; keep each Bash call to
  a single command with absolute paths. No `cd`, `&&`, `;`, pipes, variable
  assignments or `python -c` one-liners: a chained or interpreter command
  isn't recognised as safe, so each one stops for the user's approval.
- **Production is LIVE — always assume dev AND prod.** Backward compatibility
  matters. Every change ships to a running production with real tenant data,
  in-flight browser clients, cached artifacts, and already-issued tokens/URLs.
  Do NOT make hard cutovers to anything a live client or stored datum depends
  on: on-the-wire formats, signed tokens (e.g. media `?st=` tokens),
  cached/bookmarked URLs, API response shapes, enum values persisted in the DB,
  or stored data. Prefer a backward-compatible path — dual-read/dual-write,
  accept-old-and-new during a transition window, additive migrations (see
  [Migrations](#migrations)) — over a breaking change. When a change could still
  break prod despite care, call it out explicitly and describe the
  migration/rollout path rather than assuming a clean slate.
- **Audits go in a structured `.md` file.** When asked for an audit, write the
  findings to a file rather than only reporting in chat.
- **When fixing something from an audit file, don't reference that audit file in
  code comments.**
- **Never reference `docs/*.md` files in code comments.** Audit / TODO / roadmap
  docs get deleted as work lands, and the references rot. If a comment needs
  context, inline the _fact_ itself — not a pointer. `CLAUDE.md` and `README.md`
  at the repo root are durable and may be referenced, and so may the GDPR
  documents in `docs/gdpr/`: they are tracked compliance records the code must
  agree with (e.g. `apps/gdpr/vvt.py` with `processing-activities.md` and
  `data-inventory.md`).
- **Comments explain the code as it is, not how it got there.** Write a comment
  only when a reader needs it to understand the current code: a non-obvious
  reason, constraint, invariant or pitfall, or why an obvious-looking
  alternative is wrong. Don't narrate history or process — what the code used
  to do, which bug, incident, review, audit, finding or batch led to it, dates
  of fixes, ticket or finding IDs (e.g. `SEC-1`), "previously", "no longer",
  "before the fix". That belongs in the commit message. If a history comment
  still carries a reason that matters today, rewrite it as a short present-tense
  statement of that reason. This applies to docstrings and test docstrings too.
- **No over-engineering.** Choose the smallest change that solves the
  problem, and measure what a bigger one would gain before building it.
  Machinery — a new helper module or abstraction, a configuration layer, a
  guard test, a generic utility — has to pay for the code it adds and for the
  next reader who must understand it. When an approach needs workarounds to
  work at all (re-implementing what a library or tool already does, patching
  around its behaviour), step back and look for the simpler route instead of
  stacking fixes on it, and delete what the abandoned attempt left behind in
  the same change. When a change is borderline — a modest gain for real
  complexity — say so and let the user decide. Add a guard only where a
  mistake would be silent and likely to recur.
- **Write skill files whenever useful.**
- **Don't proactively start new feature work in the cultivation / economics /
  staff domains** unless asked. Their code is, however, held to **every gate**
  like any other feature's — the frontend type-check / lint / build and the
  backend guards alike — so keep those green when you touch it.

## Universal conventions

- **Use modern, state-of-the-art approaches** — current Django/React best
  practices, no legacy patterns.
- **Follow the codebase's established patterns.** Before writing something
  new, look at how the neighbouring code already does it — the sibling page, the
  parallel viewset, the existing test file — and match its structure, naming,
  idioms and comment density, so the code reads as if one person wrote it. When
  the local code follows a pattern this rulebook calls legacy or wrong, don't
  copy it and don't rewrite it unasked: flag it and ask how to proceed.
- **English only for anything new.** No German in new code, names, or anywhere
  else. The German names already shipped stay as they are — renaming them would
  break stored columns, bookmarked URLs and in-flight clients: `rabatt` /
  `source_rabatt` (model columns and wire fields), `netto` / `brutto` (the money
  helpers below), `abos` (an API path and the `src/features/abos/` folder), and
  `storno` (the invoice-reversal action). Don't extend the pattern to new names.
- **Frontend identifiers say `Subscription`, not `Abo`.** The
  `src/features/abos/` folder keeps its name, but the names inside it don't
  carry the German word on: name new ones `Subscription…`
  (`useSubscriptionListColumns`, `RejectSubscriptionModal`). The generated
  client's names (`commissioningAbos…`, `CommissioningAbosListParams`) follow
  the `abos` API path and stay.
- **No hard-to-read abbreviations.** Not `dsd` for DeliveryStationDay, not `oc`
  for OrderContent. Longer but readable wins.
- **Names say what a thing is; no needless constants.** Don't give a trivial
  value used in a couple of places its own constant — write
  `classNames={{ root: "custom-tooltip" }}`, not a `LIGHT_TOOLTIP_CLASS_NAMES`
  alias. Name a value only when the name adds meaning (a tunable, a domain value,
  something many modules share) or its identity must stay stable.
  `SCREAMING_SNAKE_CASE` is for true module-level constants only, never for
  functions or values built per render. Avoid vague names (`data`, `info`,
  `item`, `temp`) and noise words (`Helper`, `Wrapper`, `Data`, doubled words).
- **`Share` and `CoopShare` are fundamentally different models — never conflate
  them.** Use `share` in function names only where shares are meant, and
  `coop_share` where coop shares are meant. See
  [docs/domain-glossary.md](docs/domain-glossary.md).
- **Model instance IDs are strings, not UUIDs or ints.** See
  [the CharField primary key pitfall](#charfield-primary-key-pitfall).
- **`valid_from` is a Monday and `valid_until` a Sunday** on `TimeBoundMixin`
  models — a validity window is whole ISO weeks. Enforced in Python, not by a DB
  constraint. One exception: `ConsentDocument` opts out on purpose (a policy
  revision goes live the day legal review finishes).

## Backend rules

### Per-app layout

The convention the apps converge on — keep new code consistent. Don't reshuffle
existing apps wholesale; apply this when creating or substantially touching a
file.

| Layer | Goes in |
| ----- | ------- |
| DRF `ViewSet`s | `viewsets.py` or a `viewsets/` package |
| `APIView`-style endpoints | `views.py` or a `views/` package |
| Serializers | `serializers` (**plural**) — never singular `serializer/` |
| Services | `services.py` or a `services/` package |
| Errors | `errors.py` or an `errors/` package (every app that raises one has it; the `economics` stub doesn't) |

Within a `services/` package, modules that expose a `*Service` class take the
`_service.py` suffix (the dominant pattern); function-only helper / operation
modules keep a plain descriptive name **without** the suffix (e.g.
`recompute.py`, `member_cancellation.py`, `trial_conversion.py`,
`trial_policy.py`, `finalize_utils.py`). The suffix signals "there's a Service
class here", so don't add it to function modules.

**DRF `serializers` import aliasing** (by layer):

- **Serializer modules** (anything under a `serializers/` package) import DRF
  plainly — `from rest_framework import serializers` → `serializers.ModelSerializer`.
- **Viewsets / views / services** import DRF's module **aliased** —
  `from rest_framework import serializers as drf_serializers` →
  `drf_serializers.CharField()` (typically inside `inline_serializer(...)`).

There's no real name collision (these modules import serializer _names_ from the
local `serializers` package, not the `serializers` module), so this is a
readability convention — the alias keeps DRF primitives visually distinct from
the app's own serializers. Don't define ad-hoc response serializers in a views
module; put them in the local `serializers` package.

**Tenant API naming** (commissioning / payments / shared.tenants): URL paths,
`@action url_path`, and URL `name=` are all **`snake_case`** — no kebab strays
like `data-import/` or `toggle-optin`. Router `basename=` is `snake_case` too
(it only drives `reverse()`, not the URL path, so it has no client/schema
impact — but keep it readable). Prefer **plural** resource nouns for new
endpoints (`share_deliveries`, not `share_delivery`). Viewset / serializer /
service classes are `PascalCase` and **mirror their model**; don't rename a
viewset/service away from its model name to "fix" casing — fix the model (a
deliberate migration) or leave it.

Outside those three apps the dialect varies, and each app is internally
consistent enough to leave alone — only hold _new_ tenant-API endpoints to
snake. `gdpr` and `shared.support` are kebab on both surfaces (`deletion-log/`,
`gdpr-my-data`, `set-status`, `basename="support-ticket"`). `notifications` is
kebab (`basename="email-log"`) with a single snake stray,
`url_path="test_send"`. `accounts` splits deliberately: kebab paths and
basename (`logout-all/`, `step-up/`, `admin-users`) against snake URL `name=`
(`logout_all`, `step_up`, `two_factor_verify`). `staff` is fully snake
(`basename="weekly_plan_categories"`).

### Errors

Use the errors in `errors.py` whenever possible, or write new ones there where
necessary. New errors go in the corresponding app's `errors.py` (in `commissioning`,
the matching module of the `errors/` package, re-exported with `__all__` from its
`__init__.py`) and subclass
`JasminError` (`core/errors.py`), with a stable per-case `code` — never a bare
DRF `ValidationError` or a hand-built `Response`.

Every `JasminError` code needs `de` **and** `en` entries in the locale
`errors.json` files.

### API design & query params

- **For params: use the ones in the catalogue if possible.**
- **ALWAYS use the generated types and API clients** — see
  [Data fetching](#data-fetching) for the frontend half of this rule.
- **Help texts sparingly.** A serializer field's `help_text` or a parameter's
  `description` lands in the schema and the generated client, so it follows
  the comment rule: write one only when it tells what the name doesn't — a
  unit, a format, what `null` means, a constraint, a counting rule. `year =
  IntegerField(help_text="The year.")` is noise; leave it bare. Facts shared
  by several fields go once into the serializer's docstring.
- **A malformed path id is a 400; one that parses but names no row is a 404.**
  A commissioning composite id (`year_week_…` slot ids, a crate line's
  `{crate_type_id}_{row_pk}`) that doesn't parse raises `CompositeIdInvalid`
  with its resource's own code — `stock.invalid_composite_id`,
  `share_content.invalid_composite_id`,
  `default_share_content.invalid_composite_id`, `crate_line.invalid_id`, or the
  class default `composite_id.invalid`. A well-formed id that matches no row is
  a 404 `not_found`. The frontend branches on these codes, so a new composite id
  follows the same split with a code of its own (and its `de`/`en` entries),
  and an existing status never moves.

**OpenAPI query params come from the catalogue — never hand-roll
`OpenApiParameter` in `@extend_schema`.** A query parameter is declared ONCE as
a `ParamSpec` (defined in `apps/shared/query_params.py`) inside the app's OWN
catalogue — there are six: `PARAM_CATALOGUE` in
`apps/commissioning/utils/query_params.py`, `apps/notifications/query_params.py`
and `apps/shared/super_admin/query_params.py`, `STAFF_PARAM_CATALOGUE` in
`apps/staff/query_params.py`, `CULTIVATION_PARAM_CATALOGUE` in
`apps/cultivation/query_params.py`, and payments' inline one in
`apps/payments/viewsets.py`. Reach for your app's, never another's. That
catalogue is what `validate_query_params(...)`
actually enforces at runtime, so the schema must be derived from it rather than
re-typed by hand — otherwise the docs and the validator drift silently. Real
bugs this caught: `undo` documented as `string` but validated as `bool`,
`share_option` missing its 7-value `enum`, `num_weeks`/`years_back` missing
their catalogue defaults.

**How:** build the parameter with your app's `catalogue_param(name,
required=...)`, which binds the shared `catalogue_parameter` to that app's
catalogue: the one in the `schemas.py` of commissioning, staff, cultivation,
notifications and `shared/super_admin` (the support tickets use the
super-admin one), and payments' one, beside its inline catalogue in
`apps/payments/viewsets.py`. Call the shared builder only inside such a
binding. Type / `enum` / `default`, the description and the examples come from
the `ParamSpec` — pass only `required`, a `description` where the endpoint
means more by the parameter, and genuine per-endpoint overrides. **If a param
isn't catalogued, add a `ParamSpec` for it** (with its `description`) rather
than declaring it inline. The only legitimate inline `OpenApiParameter` is a
non-query one (`location=OpenApiParameter.PATH`/`HEADER`), which the catalogue
doesn't model.

**CI enforces this**, from both ends, in
`apps/shared/tests/test_query_param_catalogue_drift.py`: one class reads the
emitted schema and matches every documented query parameter against the
catalogue its path is served from; the other reads the SOURCE, so a hand-rolled
parameter is caught even on an endpoint that is unrouted, unreachable, or simply
not exercised by any other test.

### ORM & data hygiene

- **Avoid Django signals where possible; prefer explicit service calls.**
- **If you write a query, make sure it's not N+1.**

#### CharField primary key pitfall

`JasminModel.id` is a `CharField` (not int/UUID). Django's ORM does NOT
auto-unwrap Model instances when filtering against a `CharField`:

```python
qs.filter(pk=member_instance)    # silently becomes filter(id=str(member))
                                 # -> matches nothing
qs.filter(pk=member_instance.pk) # CORRECT
```

With normal int/UUID PKs, `filter(pk=instance)` works because Django calls
`instance._get_pk_val()`. With `CharField`, `get_prep_value` falls back to
`str(value)` and silently produces a non-matching value.

Always pass `.pk` explicitly when filtering `JasminModel` rows by a model
instance (e.g. in `apps/authz/scoping.py::scope_by_user_attr`).

`JasminModel` and `generate_jasmin_id` are duplicated per app **on purpose** —
each app stays independently extractable, and its historical migrations keep
resolving its own `generate_jasmin_id`. Don't consolidate them into one shared
base; `apps/shared/tests/test_jasmin_model_consistency.py` holds the copies
byte-identical and will fail if one drifts.

#### Money / Decimal hygiene

All money + stock-quantity model fields are `DecimalField`. Keep the arithmetic
in `Decimal` end-to-end — `float()` casts on a money value introduce
binary-floating-point drift that compounds over thousands of invoice lines and
gets persisted as garbage decimals like `Decimal("0.30000000000000004")` when
assigned back to a `DecimalField`.

Three rules:

1. **Never use `Decimal(float_value)` directly.** It captures the float's binary
   representation:

   ```python
   Decimal(1.1)        # Decimal('1.10000000000000008881784...')
   Decimal(str(1.1))   # Decimal('1.1')  ← always do this
   ```

2. **Use the existing helpers** at the line-item layer. Don't reinvent the
   calculator:
   - `apps.commissioning.models.mixin._to_decimal(value)` — safe float-to-Decimal
     coercer (uses the `Decimal(str(value))` pattern).
   - `_calc_line_netto(...)` / `_calc_line_brutto(...)` / `sum_netto(...)` /
     `sum_brutto(...)` / `tax_breakdown(...)` — the canonical money math, all
     quantizing to `apps.shared.money.CENT` (`Decimal("0.01")`) with
     `ROUND_HALF_UP`. Every `LinePricingMixin` subclass goes through these.

3. **Send money as STRING on the wire, not float.** The frontend gets canonical
   2dp strings (e.g. `str(line.quantize(CENT))`), not JSON numbers — full
   precision survives the API boundary. Float in JSON responses is OK only for
   non-money values (quantities sent for display, percentages like `rabatt` /
   `tax_rate` that get re-coerced via `_to_decimal()` on any downstream
   arithmetic).

Rounding in a NEW location (a new export, a new calculator) imports the shared
primitives — `round_money`, `to_decimal` and `CENT` from `apps.shared.money`.
That module is domain-free and explicitly safe to import from any app,
`commissioning` included. Don't hand-roll a local `_round_money`: a copy drifts
from the shared one, which additionally treats `None` as zero and passes a
`Decimal` through unchanged.

### Django coding style

Backend code follows Django's coding style. Ruff's formatter and its
import-order and naming rules cover most of it; these parts have their own
checks.

**Model member order.** A model's body runs in this order:

1. class constants, choices classes and other class attributes
   (`DOCUMENT_TYPE`, `class WaitingListReason(models.TextChoices)`,
   `overlap_unique_fields`);
2. database fields;
3. managers;
4. `class Meta`;
5. `__str__()` and the other magic methods;
6. `save()`;
7. `get_absolute_url()`;
8. every other method, `clean()` and `delete()` included since Django's list
   leaves them out — properties, class and static methods too.

Each group keeps its own order when members move: the fields' order is
`_meta.fields` (and with it every `fields = "__all__"` serializer and the
schema), and the first manager declared is the default one.
`apps/shared/tests/test_model_member_order.py` holds every model to the order,
abstract ones included; ruff's DJ012 checks the models it can see.

**Named choices.** A model field's `choices` is a `TextChoices` /
`IntegerChoices` class or an upper-case class constant, never a list written
into the field.

**No settings read at import time.** A module- or class-level `settings.X`, a
default argument or a decorator reads the setting once, when the module is
imported, and `override_settings` never reaches it. Read it where it is used —
a small function such as `mass_delete_threshold()` when several places need it.
`settings.AUTH_USER_MODEL` is exempt — Django's own pattern for pointing at the
user model. `apps/shared/tests/test_django_style_rules.py` holds this rule
across `apps/` and `core/`, test files included, and the choices rule over every
model module.

**Today is `timezone.localdate()`.** `timezone.now()` is the UTC instant, so
its `.date()`, `.year` or `.isocalendar()` is still yesterday between midnight
and 01:00 (02:00 in summer) in `TIME_ZONE`. The same guard holds it, and ruff's
`DTZ` catches a naive `datetime.now()`, `date.today()` or `strptime` outside
tests.

**Ruff holds the rest:** no trailing whitespace or whitespace-only lines
(W291, W293, inside strings too — an API description is published as written),
no f-string in a logging call (G004; pass the values as arguments), and
`[*a, b]` unpacking instead of concatenating collections (RUF005).

### Migrations

**Migrations are forward-only in prod.** Once a migration ships to prod, never
run `migrate <app> <previous>` to reverse it — write a forward fix instead.
Reverse migrations exist for dev / CI sanity (so a local `migrate <app> zero`
works), not as a production rollback strategy.

When writing a new migration that's irreversible (RemoveField after a backfill,
schema-affecting RunSQL, etc.), make the reverse a `noop` rather than
fake-reversibility — a dropped column's data can't be restored, and pretending
otherwise is worse than declaring it gone. See
`apps/commissioning/migrations/0011_backfill_over_default_variation_capacity.py`
for the shape.

**A new NOT NULL column on an existing table gets `db_default=`** (or
`null=True`), not only a Python `default=`. `scripts/rollback.sh` switches
back to a release that doesn't know the column, and every insert it makes
into that table would fail on the constraint.
`apps/shared/tests/test_new_columns_have_database_defaults.py` holds every
migration after its app's cut-off to it.

**A migration never drops, renames or retypes what the release before it
uses.** While a deploy migrates, the old containers still serve, and
`scripts/rollback.sh` runs the old code against the new schema. So
`RemoveField`, `RenameField`, `DeleteModel`, `RenameModel`, `AlterModelTable`
and an `AlterField` that changes a column's type (a longer `max_length` is
fine) take two releases: the first stops using the column (a state-only
removal in `SeparateDatabaseAndState`, or a new column filled alongside the
old one), the next drops it and states why that is safe in a module-level
`BREAKS_PREVIOUS_RELEASE = "<reason>"`.
`apps/shared/tests/test_migrations_keep_the_previous_release_running.py` holds
every migration after its app's cut-off to this.

**A data migration runs beside live writes.** `deploy.sh` migrates while the
release before still serves, so that release can change a row between the
migration's read and its update, and write rows in its own way after the
migration ran. Write the change as one conditional UPDATE where that works, and
let the new code cope with a row the migration never saw. If a migration can't
bear that, its `CHANGELOG.md` entry says to stop backend and huey before the
deploy, and to start them again (`docker compose start backend huey`) should
the deploy stop before the switch.

#### FinalizedProtectedMixin: keep Python + Postgres allowlists in sync

`Offer`, `Order`, `DeliveryNoteReseller`, `InvoiceReseller`, and the 6 content
models (`OrderContent`, `DeliveryNoteContent`, `InvoiceResellerContent`, and the
three crate variants) are protected by **two parallel layers** that enforce the same
"which columns may change after `is_finalized=True`" whitelist:

1. **Python** — `FinalizedProtectedMixin.ALLOWED_FINALIZED_UPDATES` on the model
   class. Checked in `save()`.
2. **Postgres** — a `BEFORE UPDATE` / `BEFORE DELETE` trigger function installed
   via RunSQL, with its own column allowlist baked into the function body at
   migration time. The canonical shape is `PROTECTED_TABLES[<table>]["allowed"]`
   inside `apps/commissioning/migrations/0002_finalized_protection_and_reference_data.py`
   (the post-squash installer; the earlier 0007/0019/0020/0032 chain was folded
   into it. Those numbers have since been reused by unrelated migrations, so
   don't go looking for the old chain under them).

The two allowlists MUST stay in sync. Drift between them means either:

- the trigger accepts a write that Python rejects (silent bypass via
  `.objects.update()`, raw SQL, etc.), or
- the trigger rejects a write that Python allows (`IntegrityError` bubbling up
  from a `model.save(update_fields=[...])` that should have worked).

The second case is the one that bites: makemigrations doesn't know about
RunSQL-installed triggers, so adding/removing/renaming a column in
`ALLOWED_FINALIZED_UPDATES` updates Python only. The trigger keeps its stale
allowlist until a follow-up migration explicitly rewrites the function body.

**Rule:** any change to `ALLOWED_FINALIZED_UPDATES` on a
`FinalizedProtectedMixin` model — adding a field, renaming it, dropping it —
needs a follow-up migration that rebuilds the trigger function with the matching
`PROTECTED_TABLES[<table>]["allowed"]` list. Copy the builder of migration
`0061_finalized_lines_release_their_notes`, which is self-contained. Give
the rebuild a real `reverse_sql` that restores the previous function body — a
trigger-body swap touches no data, so it is genuinely reversible, and 0002,
0015, 0024, 0055 and 0061 each declare one. (The `noop` reverses in 0002 belong
to its reference-data seeds, which are a different case.) Same column names on
both sides.

**Any of the ten functions: copy 0061, not an earlier one.**
`apps/commissioning/migrations/0061_finalized_lines_release_their_notes.py`
holds the current bodies of all ten. A rebuild has to keep two parts of them
that the allowlists don't show:

- the parent-move block of the six content tables: an UPDATE that changes a
  parent FK is refused when the old or the new parent is finalized
  (`apps/commissioning/tests/tests_lifecycle/test_finalized_parent_move.py`
  checks the live trigger);
- the `clearable` exception: `created_by_id` and `finalized_by_id` may become
  NULL, because deleting a user empties them. They are deliberately not in
  `ALLOWED_FINALIZED_UPDATES`, which would let them be changed to another person
  (`test_finalized_allowlist_sync.py` and `test_user_deletion.py` beside it).
  On the six content tables `note` may become NULL as well, because erasing a
  reseller clears the free text of its documents; the erasure writes through
  `_base_manager`, as the models' own queryset still refuses
  (`test_finalized_line_notes.py`).

Symptoms to grep for if you suspect drift:

- `IntegrityError: Cannot update column "X" on commissioning_Y: row has been
  finalized` for a column that's listed in `ALLOWED_FINALIZED_UPDATES`.
- A test that mutates a column on a finalized row, asserts the flag flipped, and
  the assertion fails because `refresh_from_db()` reloads the unchanged value
  (the service's broad-but-bounded except swallowed the IntegrityError
  silently).

### Typing (mypy)

mypy runs in CI against a **frozen baseline** (`jasmin-core/django-core/mypy-baseline.txt`),
so only findings the change introduces fail. The baseline is a ratchet: it also
fails when it lists findings mypy no longer reports, which forces it down over
time.

- **Never hand-edit the baseline.** Regenerate it with
  `poetry run python scripts/mypy_baseline.py freeze` (or `make mypy-freeze`)
  and commit the result.
- **Don't quiet a finding with `# type: ignore`.** `warn_unused_ignores` is on,
  so a stale one becomes an error of its own — and a suppression at the call
  site hides the same gap everywhere else it occurs. When a finding is a stub
  gap rather than a real defect, fix it at the source with one narrow, named
  accessor: `core/tenant_db.py` (django-tenants' `connection.schema_name` /
  `.tenant`), `core/jwt_tokens.py` (`encoded_token`, simplejwt's token
  annotation), `apps/shared/request_utils.py` (`body`, `auth_user`,
  `request_tenant`), `apps/shared/super_admin/permissions.py`
  (`super_admin_user`), `core/throttling.py` (`set_throttle_scope`). Those
  exist so the untyped read happens once, with the reason written down.
- **Widening a type to silence mypy is a defect.** If the checker is right that
  a value can be `None`, handle the `None`.
- **Every function's body is checked**, also where the function carries no
  annotations; its own parameters count as `Any` there.
- **A package without type information is listed by name** in the
  `ignore_missing_imports` override in `pyproject.toml`; any other import mypy
  can't resolve is an error. Add a new untyped dependency there, and delete the
  entry when the package is removed or gains types.
- **Three modules are strict** (`[[tool.mypy.overrides]]` in `pyproject.toml`):
  `apps.shared.money`, `apps.payments.sepa_export` and
  `apps.commissioning.utils.iso_week_utils`. Every function there is annotated.
  Widen the list module by module, adding only a module that passes clean.

### Hygiene gates

Five more CI gates hold size, naming, layering and promise handling still, and
all five ratchet in BOTH directions like the mypy baseline above: a finding the
change introduces fails, and so does a register entry that no longer occurs. The
finding registers can only shrink; a size pin may grow a little, as below.

| Gate | Command | Register |
| ---- | ------- | -------- |
| ruff hygiene rules (`N`, `C901`, `PLR0913`, `PLR0915`) | `poetry run python scripts/ruff_baseline.py check` / `make ruff` | `jasmin-core/django-core/ruff-baseline.txt` |
| Backend import layering (commissioning one-way, shared is the bottom layer) | `poetry run python scripts/import_contracts.py` / `make import-contracts` | `EXEMPTIONS` in the script |
| Backend module length (1000 lines, the frontend's `max-lines`; tests and migrations don't count) | `poetry run python scripts/module_length.py check` / `make module-length` | `jasmin-core/django-core/module-length-baseline.txt` |
| Frontend size & complexity (`max-lines`, `max-lines-per-function`, `complexity`) | `npm run lint` **and** `npm run lint:pins` / `make lint-pins` | `jasmin-core/react-core/eslint.hygiene-pins.js` |
| Frontend type-aware lint (`no-floating-promises`, `no-misused-promises`, `switch-exhaustiveness-check`, `no-explicit-any` and the `no-unsafe-*` rules) | `npm run lint` / `make lint` | `jasmin-core/react-core/eslint-suppressions.json` |

- **Never hand-edit a finding baseline** (mypy, ruff). Re-freeze it: `poetry
  run python scripts/ruff_baseline.py freeze` (or `make ruff-freeze`) and commit
  the result. The size pins below are the one exception.
- **A pin follows the code down, and goes up only a little.** When a function
  or file gets shorter, lower the number to whatever `npm run lint:pins`
  reports — or delete the entry once the file is under the global threshold.
  `npm run lint` alone can't see below a pin, which is why `lint:pins`
  re-measures. A change that adds a few lines to a pinned function or file — an
  extra conditional entry, a guard — may raise its pin to the new measured
  value; say so in the report. Growth beyond a few lines means splitting the
  function or the file instead: pins raised by whole features are how a gate
  quietly stops gating. The backend's module-length pins work the same way:
  split the module, then `poetry run python scripts/module_length.py freeze`
  (or `make module-length-freeze`), which only ever lowers or drops a pin, so
  a small raise there is a hand edit of that module's line.
- **An exemption is a documented extraction blocker, not a permission slip.** A
  new one carries its unwind plan; one that stops matching a real import is an
  error and has to be deleted rather than left standing.
- **A new gate never fails on existing code.** Grandfather what's there into a
  register that fails in both directions, then ratchet it down.
- **The ESLint suppressions file ratchets the same way.** A fixed finding makes
  `npm run lint` fail until `npx eslint . --prune-suppressions` (in react-core)
  has run and the file is committed. Never quiet a new finding with
  `--suppress-all` or `--suppress-rule`: await the promise, handle its
  rejection, or mark it `void` when it cannot reject or handles its own errors.
- **Dead code** has two gates without a register: `poetry run vulture` / `make
  vulture` (80% confidence, `[tool.vulture]` in `pyproject.toml`) and `npm run
  knip` / `make knip` (`knip.jsonc`). Something unused is deleted. A name a
  framework or a signature needs goes into
  `jasmin-core/django-core/vulture_whitelist.py` with its reason, and
  `knip.jsonc` ignores only what knip cannot see. Neither reports an ignore
  entry that stopped matching, so delete one with the code it covered.
- **No install scripts.** react-core and e2e install with `ignore-scripts=true`
  (their `.npmrc`), so no dependency runs code at install time. A new
  dependency that really needs its install script gets an explicit `npm
  rebuild <pkg> --ignore-scripts=false` step, with its reason in the `.npmrc`.
  `npm run` skips pre- and post-scripts under this setting, so package.json
  defines none.

### Commissioning isolation

The `commissioning` app should — in the future — be isolated and moved to
another project, so avoid interweaving it too much with the others, or at least
keep the option to cut it off.

**The isolation is one-way.** Other apps importing FROM `apps/commissioning/` is
fine (e.g. `apps/gdpr/models.py` reuses
`apps.commissioning.models.mixin.AdminConfirmableMixin`). What's NOT fine is the
reverse — `apps/commissioning/` importing FROM apps outside it, other than the
always-shared `apps/accounts/`, `apps/authz/`, `apps/shared/*` — because those
imports would have to be unwound at extraction. Keep that direction in mind when
making cross-app solutions.

**Status of the cross-app edges:**

- `payments` — inverted via the `apps/shared/subscription_hooks.py` seam
  (commissioning calls `notify_subscription_changed`; payments registers the
  handler in its `AppConfig.ready()`).
- `gdpr` — gone (`PIIReadLoggingMixin` now lives in `apps/shared/pii_logging.py`).

**Remaining known extraction blockers** (all deferred/runtime imports, to unwind
at extraction):

- The background-job infra `apps.notifications.jobs` (`enqueue_job` + progress
  helpers) and `apps.notifications.models.BackgroundJob`, used by
  `bulk_email_views`/`tasks` for bulk-send jobs. The clean fix is relocating that
  infra (incl. the `BackgroundJob` model, a migration) into `apps/shared/`.
- A read-only `apps.notifications.models.EmailLog` query in `members_viewsets`
  (the "Sent emails" modal), which needs a shared read interface.

The frontend mirrors this rule — see [Structure & imports](#structure--imports).

### Scheduled work

**Scheduled and background work runs in Huey, not cron** — a
`@db_periodic_task` for anything on a schedule, a `@db_task` for anything
deferred. There is one scheduler to run and monitor; every task runs in the full
Django context (settings, `for_each_tenant`, the configured loggers), so its
failures land in the same logs as the rest of the app; and there is no host
crontab, which nothing commits and every redeploy can drift from. Three jobs stay
outside Huey on purpose:

- the database dump, with the media archive, the copy of the app's log and the
  deletion of expired backups, on the backup sidecar's own cron
  (`backups/backup.sh`), so a dead worker can't silently stop the backups and
  huey needs no write access to them;
- certificate renewal, in certbot's renewal loop, with the gateway's 12-hourly
  nginx reload that picks the renewed certificate up. The same loop refreshes
  Bunny's edge list before each reload (`nginx/refresh_bunny_edges.sh`), where
  nginx can check the new list;
- the worker's own liveness, through the `huey` container's heartbeat
  healthcheck (`docker-compose.yml`) and the Uptime Kuma push monitor the same
  heartbeat feeds (`KUMA_PUSH_HUEY_URL`), since a dead Huey can't report
  itself. Docker only marks the container unhealthy; Kuma raises the alert.

## Frontend rules

### Reuse the building blocks

**REUSE existing components/hooks/utils — always prefer them over
hand-rolling.** Before building a page/table/selector/download/formatter, look
for an existing one and use it. Hand-rolling a plain AntD `Table`, an inline
date range, a bespoke CSV writer, or a `dayjs().format(...)` string when a shared
equivalent exists is a defect, not a shortcut.

| Need | Use |
| ---- | --- |
| Table | `EditableTable` for anything editable; `CrudListPage` / `useCrudListPage` for a standard CRUD list page; `ReadOnlyReportTable` for read-only, server-paginated or custom-action tables (`READ_ONLY_PERMISSION` gates an EditableTable read-only) |
| Column defs | the `use*Column(s)` hooks — `useTimeBoundColumns`, `useActiveStatusColumn`, `useIsActiveColumn`, `useNoteColumn`, `useNumberColumn`, `useVarietyColumn`, `useLinePriceColumns`, `useResellerDocumentColumns`, `useSellerColumn`, `useShareArticleColumn`, `useExpectedActualColumns`, `useEmailLogColumns`, … |
| Date-range picker | AntD `RangePicker` + `useDateRangePresets` |
| Date display/format | `useDateFormat` — `dateFormat` (picker), `formatDate` (cells), `formatDateForAPI` (`YYYY-MM-DD` payloads), `monthFormat` / `shortMonthFormat` (a month in full, or on a chart axis; they don't depend on the tenant, so plain code imports them as `MONTH_FORMAT` / `SHORT_MONTH_FORMAT` from `@shared/utils`); `useTimeFormat` — `formatTime`, `formatDateTime` for a timestamp. Never hardcode a date format. It is a hook (it reads tenant settings through `useTenant`), so it cannot be called from a plain service — format in the component and pass the string down, or hand the formatter in. Wire dates outside a component come from `@shared/utils/apiDate`: `toApiDate`, `formatApiDate`, and `todayApiDate` for today's local date (never `toISOString().slice(0, 10)`, which is the UTC date). |
| CSV | `buildCsvString` + `downloadCsvBlob` (`src/shared/utils/csv.ts`), or `ExportCsvDateRangeModal` for a date-range export honoring the tenant `csv_format`. The export-modal shells live in `src/features/commissioning/modals/csv/`, not `shared`. |
| Money / currency | `useCurrency` |
| Selectors | `src/shared/selectors/*` — Year/Week/Month/Day/Member/Reseller/ShareType |
| Data | the `use*List` TanStack hooks + the `use<Entity>` wrappers (`useDeliveryStations`, `useShareTypeVariations`, `useSellers`, …) |

For most columns there are hooks — reuse them. If a needed component doesn't
exist, build it in `src/shared/` so the next page reuses it.

### EditableTable

If there needs to be an editable table, use the `EditableTable` component.

**The page owns the data.** A TanStack `use*List` query → `initialData={data}`;
the table saves through `apiFunctions` (the generated client, via
`wrapApiFunctions`). Search (`showSearchBar`) filters the loaded rows, and
post-mutation refresh comes from `onSaveSuccess`/`onDeleteSuccess` → query
invalidation.

**Loading state — one prop, deliberate flag.** Drive the grid spinner via the
single declared `loading` prop (it's OR-ed with the table's own save/delete
loading; do NOT rely on prop-spread). Pick the source flag by page type:

- `isFetching` for filter-driven tables (year/week/member selectors) — with the
  global `staleTime: 0`, a revisited cached key has `isLoading === false` and
  would show no refresh spinner.
- `isLoading` for plain lists (spinner only on the genuine first load).
- `isPending` for mutations (TanStack Query v5 renamed mutation `isLoading` →
  `isPending`).

**Time-bound tables — declare the overlap group.** Every `useTimeBoundColumns`
call names the model's `overlap_unique_fields` as `overlapGroup` (`null` only
where rows may overlap, as subscriptions do). The table then refuses a period
the backend would refuse — an overlap within the group, or a new row starting
before the group's open row — in the backend's own words (`errors.time_bound.*`),
and lets a later row succeed the open one. Don't hand-roll period checks with
`uniqueCheck` combinations or in `customSave`.

**Row keys.** A table of server rows names the field holding the row's id —
`rowKey="id"`, or `"delivery_station_day_id"` where the payload calls it that; a
`rowKey` function only builds a composite key and never takes AntD's deprecated
row index. `EditableTable` keys its rows on `id` itself, and an id names one
record for as long as the table is mounted — a page whose ids repeat across the
views it switches between gives each view its own `key`.

### Structure & imports

**Domain-first.** There is no single global modals folder. A modal that is
generic or used by several unrelated apps lives in `src/shared/modals/`; a modal
that belongs to exactly one app lives in `src/features/<app>/modals/`. The same
rule applies to components and hooks (generic → `src/shared/{ui,hooks}/`;
app-specific → `src/features/<app>/{components,hooks}/`). Page-level
cards/sections are co-located in `src/features/<app>/components/`. See
[Frontend structure](#frontend-structure) for the full layout.

- **Path aliases** — keep the three config files that declare them in sync:
  `vite.config.js` (the production build's `vite.config.production.js`
  extends it), `vitest.config.ts` and `tsconfig.json`. Live aliases: `@`
  (src root), `@app`, `@shared`, `@features`, `@hooks` (→ `shared/hooks`),
  `@routing` (→ `app/routing`). The old `@components`/`@pages`/`@services`
  aliases are **removed**.
- **Cross-boundary → alias; intra-module near-siblings → relative.** Importing
  the shared layer or another feature uses `@shared/…` / `@features/<app>/…`; a
  file importing the card beside it uses `./Card`.
- **One-way layering (ESLint-enforced):** `src/shared/**` must NOT import
  `@features/*`, `@app/*` or `@routing/*`, nor the same folders through `@/`.
  Features import `shared/` freely.
  (`eslint.config.js` has the `no-restricted-imports` rule.)
- **Commissioning isolation (one-way, mirrors the backend rule):**
  `commissioning`, `members`, `abos`, `customer`, `warehouse` form the
  commissioning bounded context — they may import each other + `shared/`, but
  must NOT import non-context features (`configuration`, `auth`, `platform`, …).
  Other features may import FROM the context. A module shared _across_ contexts
  (or domain-free) stays in `shared/`.
- **Verify a structural move with all four:** `npm run type-check`,
  `npm run lint`, `npm run build`, `npm run test:run`. type-check skips
  `vi.mock()` strings, so tests catch stale `vi.mock` paths and the
  `no-raw-axios` allowlist.
- **A component is its module's default export as `export default function
  Name()`**, not declared first and exported below. Existing files of the
  other form change only when touched anyway.
- **Frontend source is TypeScript** — `.ts`/`.tsx` only; `tsconfig.json`
  doesn't allow JavaScript in `src/`. ESLint's plain-JS `no-unused-vars` can't
  see a name used only in JSX.
- **An indexed access may be `undefined`** (`noUncheckedIndexedAccess`):
  `array[i]` and `record[key]` are typed with it. Handle the missing case — a
  guard, a default the surrounding code already uses, destructuring, `for…of`
  or `Object.entries` instead of an index. A `!` only where the line beside it
  proves presence (a capture group the pattern always fills, a non-empty
  constant), never a cast that drops `undefined`. In tests a `!` is fine, but
  never `?.` on an action, which would skip it silently.
- **Every `eslint-disable` says why**, in ESLint's own syntax on the directive:
  `// eslint-disable-next-line <rule> -- <reason>`. A comment elsewhere in the
  function doesn't count. `src/test/eslint-disable-reasons.test.ts` enforces it.

### Data fetching

- **ALWAYS use TanStack Query whenever possible** (except for multipart).
- **Use the generated interfaces wherever possible.** Almost never use a raw URL
  — always the generated types and API clients. The exceptions are upload and
  multipart.

### Styling & accessibility

- **Don't use inline styles** unless really necessary — use the CSS files.
- **A colour in an inline style is a design token.** Write a `var(--color-*)`
  from `src/shared/styles/globals/variables.css`; when none fits, add one there
  together with its `:root.dark` override, so dark mode follows.
  `themes/dark-mode.css` holds component overrides, not tokens. Styles for
  `@react-pdf/renderer` are exempt — a PDF has no CSS variables.
- **a11y is a CI gate, not advice.** The `jsx-a11y` recommended set runs at
  `error` over every hand-written `.tsx` with zero debt, so a missing
  `alt`, a label-less control or a stray `autoFocus` fails `npm run lint`. Add
  `aria-label`s as you go rather than discovering them in CI.
- **No black hover tooltips.** Never wrap an element in AntD's `Tooltip`: its
  default is black. A hint goes into a `ToolTipIcon` (`@shared/ui`) placed
  beside the heading, button or mark it explains. Only the shared components
  that build on `Tooltip` (`ToolTipIcon`, `ButtonLibrary`,
  `DisabledReasonTooltip`) import it, and they give it the house look with
  `classNames={{ root: "custom-tooltip" }}`.
- **Don't use AntD `<Empty/>`** — use the shared `EmptyHint` (`@shared/ui`) for
  every "nothing here" state, including inside an AntD table via
  `locale={{ emptyText: <EmptyHint>…</EmptyHint> }}`.

### i18n

**No inline fallbacks.** Use bare `t("ns.key")` — never `t(key, "Fallback")`.

The German locale files under `src/shared/i18n/locales/de/**` are the source of
truth and must stay complete. `de` is the `fallbackLng`, so a key missing from
`en`/`fr`/`it` degrades to German (acceptable for now), but a key missing from
`de` renders the raw key string to the user. Whenever you add a `t()` call, add
the `de` key in the same change.

Keys use `.` as the separator, so a key like `commissioning.x_template.csv` must
be **nested** (`{"x_template": {"csv": "…"}}`), not a flat dotted JSON key — a
flat `"x_template.csv"` is unreachable and renders the key.

**`fr` and `it` can be ignored for now** — don't add or maintain their keys;
their incompleteness is a deliberate, deferred gap (they degrade to `de` via
`fallbackLng`). Keep `de` complete (mandatory) and add `en` alongside it; only
`de` must never miss a key.

**German copy never uses the formal "Sie/Ihr".** Prefer a passive or impersonal
phrasing ("Für diese Seite fehlt die Berechtigung.", "Bitte erneut versuchen.");
where addressing the reader is unavoidable — the registration wizard, the
privacy texts about the reader's own data — use "du". A "sie" that means "they"
or "it" is not address.

**English copy follows one house style.** Sentence case for all UI chrome —
titles, buttons, labels, menu entries, column headers — while names keep their
own capitals ("SEPA Direct Debit", day and month names). American spelling,
straight quotes, "VAT ID", "ZIP code", and the weekday abbreviations "Mon" …
"Sun". The words:

- **delivery station** — where members collect their shares;
- **cancellation** / **cancel** for a storno — `storno` stays in code and wire
  names only;
- **subscription** is the contract, **share** the box it delivers, and
  **cooperative share** the equity a member holds in the cooperative;
- **reseller** is the business object, **customer** the login role bound to
  one;
- **share type**, **supplier**, and **PU** for a packaging unit;
- **the farm** — never "solawi".

Fixing copy changes the value; the key never changes.

## Testing rules

**Style conventions stop at the test files.** The naming, abbreviation and
building-block rules above are for app code; in test code they are optional,
and an audit or review leaves them out. The rules below still hold in tests,
because breaking one hides a failure: discovery, the suite's clock, random order,
the fixtures that make a gate actually run. So does the part of
[Django coding style](#django-coding-style) a check holds — the ruff rules and
the import-time settings guard scan test files too — plus its one rule for
tests: a test's or a test class's docstring states the behaviour, without a
"Tests that …", "Ensures that …" or "Verify …" preamble
(`apps/shared/tests/test_django_style_rules.py`).

### Backend testing

**Tests run in random order** (pytest-randomly), so a test may rely on nothing
another test leaves behind. Three traps catch it:

- `@pytest.mark.django_db(transaction=True)` commits, and nothing is flushed
  after it — the commissioning conftest turns pytest-django's flush off, which
  would otherwise wipe the session tenants on the public schema — so those
  rows outlive the test. Don't assume an empty table — measure from what is
  there, as `test_member_numbering_concurrency.py` does.
- A routed request leaves the connection on the schema its host resolved
  (`TenantMainMiddleware` never switches back). `apps/conftest.py` puts every
  test back on the public schema afterwards, so a test that touches tenant
  data asks for the `tenant` fixture instead of inheriting a schema from the
  test before.
- Change settings through `override_settings` or through pytest-django's
  `settings` fixture, never both in one test: the fixture's teardown restores
  the decorator's layer, whose value then stays for every later test
  (`apps/shared/tests/test_no_mixed_settings_overrides.py` refuses the mix).

A failing run prints `Using --randomly-seed=N` at its top; replay that order
with `--randomly-seed=N`, or run in file order with `-p no:randomly`.

**Test classes are plain pytest classes**: `class TestSomething:` under
`@pytest.mark.django_db`, with the `tenant` fixture as a test argument. No
Django `TestCase`. pytest collects only `Test*` classes, so a plain class
named `SomethingTests` silently never runs.

**Property tests use Hypothesis** with `settings(max_examples=200,
deadline=None, database=None)`: bounded, no timing deadline, no example
database on disk.

**A CI run fails on a skipped test.** The guard tests skip themselves when a
file or binary they check is missing (react-core, `backups/restore.sh`,
Ghostscript, WeasyPrint's libraries). In CI all of them are present, so
`apps/conftest.py` fails the session when `CI` is set and any test skipped, and
lists those tests under "skipped in CI". Locally (`CI` unset) a skip stays a
skip. A test that would skip in CI for a reason of its own makes its own data
instead.

**Mutation testing, each quarter.** `make mutation-backend` runs
mutmut (`[tool.mutmut]` in `pyproject.toml`) over `apps/shared/money.py`, the
line-pricing helpers in `apps/commissioning/models/mixin.py`,
`iso_week_utils.py` and the tier-price picker, with only their own
database-free tests, and mutates only the lines those tests run. It is not part
of `make check` or the CI on a push: `.github/workflows/mutation.yml` runs it
with the frontend's on the 1st of January, April, July and October (or on
demand) and opens one issue, "Mutation testing, <date>", with both scores and
every surviving mutant. A survivor is either a missing test — add one; a
tier-price case goes into the shared `tierPriceCases.json` — or a change no
input can observe. The copy lands in `jasmin-core/django-core-mutants/`;
`poetry run mutmut browse` in django-core shows the survivors. Property tests
run there under the `mutation` Hypothesis profile (`apps/conftest.py`).

**Test both the present AND absent case of an optional/nullable FK** (or any
presence-guarded branch). A guard like `x.seller.name if x.seller else ""`
short-circuits: a fixture that leaves the FK NULL takes the `else` branch and
NEVER evaluates the related-object access, so the test goes green while the real
failure hides in the present-branch. Build fixtures from realistic data (a
documentation `Purchase` almost always HAS a seller), not the minimal happy
path — the "rare" branch is often the common one in prod.

> The concrete miss this rule was written for: the purchase CSV export crashed
> on `seller.name` (Reseller has no `name` — it's `seller.contact.name`) for
> every real row, but the export test passed because its purchase had
> `seller=None`, so `.name` was never touched.

**Every test starts on Monday 2026-04-06, 12:00.** `apps/conftest.py` puts the
whole suite on that clock (`_suite_clock`, ticking), so no test reads the real
date and none goes red because time has passed. The factories' fixed dates are
written for it: their subscriptions, seasons and delivery days run through 2026.
Write a test's dates as fixed 2026 values around that Monday, never relative to
the real today.

A test that needs another day travels there itself, with
`time_machine.travel(datetime(YYYY, M, D, 12, 0), tick=False)` as a method
decorator or — for a whole plain-pytest class or module, where a class
decorator doesn't work — an autouse fixture. Its travel nests inside the
suite's.

- Keep the travel on the **whole flow**, not just data creation: the
  past/future *query* must run on the same day as the setup.
- `tick=False` ties every timestamp, so scope it to the tests that need it — a
  "sort newest first" test beside them would break.
- Stay away from a year boundary unless the boundary is what the test is about.
- A session- or module-scoped fixture runs before the suite's clock is set, on
  the real one. Don't let it store a date the tests compare with today.

### Frontend testing

**ANY frontend test that mocks `react-i18next` MUST export the full surface** —
`useTranslation`, `Trans`, AND `initReactI18next`. Almost everything in `src/`
(any `hooks/`, `pages/`, `services/`, `utils/apiError`, plus any component that
imports those) transitively pulls in `src/shared/i18n/index.ts`, which calls
`.use(initReactI18next)` at module load. A partial mock fails the whole test file
with `No "initReactI18next" export is defined on the "react-i18next" mock`
before any test runs.

Canonical shape — do NOT shorten; `Trans` and `initReactI18next` are
load-bearing even when the component doesn't reference them:

```tsx
vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: unknown) =>
      typeof fallback === "string" ? fallback : key,
    i18n: { language: "de", changeLanguage: () => Promise.resolve() },
  }),
  Trans: ({ children }: { children?: React.ReactNode }) => <>{children}</>,
  initReactI18next: { type: "3rdParty", init: () => {} },
}));
```

#### Frontend test conventions — `jasmin-core/react-core`

**Setup**

| | |
| --- | --- |
| Runner | Vitest 5 + jsdom + @testing-library/react |
| Configs | `vitest.config.ts` (jsdom default); per-file `// @vitest-environment node` pragma for Node-only suites (PDF generation, file I/O) |
| Setup | `src/test/setup.ts` — jest-dom matchers, RTL cleanup, stand-ins for what jsdom lacks (env-guarded so node-env files don't crash) |
| MSW | `src/test/msw/server.ts` — `setupServer` with default 401 on `/auth/refresh/` so pages start logged-out. `setup.ts` wires `listen()` / `resetHandlers` / `close` — with an `onUnhandledFrame` callback, not `'error'`: it returns silently for static assets and wasm (`yoga.wasm`, pulled in by @react-pdf) and calls `defaults.error()` for everything else, so an unmocked API call still fails the test without dumping a binary blob into the output. |
| Run | `npm test` (watch), `npm run test:run` (CI-style single run), `npm run test:ui` (browser UI) |

**Conventions**

- **Mock the boundary, not the world.** Prefer `vi.mock` of the API/axios layer
  over MSW unless real network behaviour is needed (Tier 4 pages).
- **Keep the in-memory tokenStore REAL.** AuthContext's subscribe/notify wiring
  depends on it.
- Use a small `<Probe/>` component + module-scoped `let probedAuth` pattern to
  assert on hook return values from the outside.
- `userEvent` for keyboard/mouse; `fireEvent` only for low-level cases.
- Canonical jasmin error body in MSW handlers: `{ code, message, field?, details? }`.
- Prefer 400 over 401 for credential/validation failures unless intentionally
  testing the silent-refresh chain — 401 has special-cased behaviour in
  `src/shared/services/api.ts`.
- Per-file `// @vitest-environment node` pragma for PDF tests: they lay out real
  documents and need no DOM.
- **react-i18next mock:** minimal stub returning the fallback when given (or the
  key otherwise). Do NOT spread `vi.importActual('react-i18next')` — the real
  i18n isn't initialised inside vitest. Same when unit-testing a hook that calls
  `useTranslation()`: mock at module level, or it logs `NO_I18NEXT_INSTANCE`
  warnings.
- **AntD `Form.Item` with no `name`** does NOT wire the input to its label, so
  `getByLabelText` fails. Use `getByDisplayValue` or scope with
  `within(formItemEl)`.
- **AntD `Switch.onChange` is `(checked, event)`.** Use
  `expect(spy.mock.calls[0][0]).toBe(true)`, not `toHaveBeenCalledWith(true)`.
- **AntD `Form.useForm()` outside a rendered `<Form/>`** works for
  `setFieldsValue`, but `getFieldsValue()` returns `{}` (no fields registered).
  Pass `true` to read every entry in the internal store:
  `form.getFieldsValue(true)`.
- **Heavy pages** (lots of subcomponents): mock every child component with a
  `data-testid` stub + mock the modals to expose their `onSubmit` via the shim.
  Wrap renders in `QueryClientProvider` with `retry:false` + `gcTime:0`.
  Reference: `src/features/members/pages/__tests__/MemberDetail.test.tsx`.
- **`TableRecord` literals require a `key` field** — keep test fixtures honest
  with `{ key, id, ... }` so TS stays green.
- **`vi.mock()` factories are hoisted above imports.** A closed-over variable
  used as a DIRECT PROPERTY VALUE of the factory's returned object (e.g.
  `notify: notifyMock`, or shorthand `{ notify }`) MUST be declared via
  `vi.hoisted(() => ({...}))`, or the test fails with "Cannot access X before
  initialization" (the factory reads it before the module-scope `const`
  initialises). A variable dereferenced LAZILY — behind a `() => ...mock(...)`
  arrow, read only at call/render time — is safe as a plain module-scope `const`.
  Reference: `src/shared/ui/__tests__/BulkActionButton.test.tsx`.
- **`makeUseTenantMock`** (`src/test/tenantMock.ts`) builds a complete `useTenant`
  stub; a hand-rolled one breaks as soon as the component reads a field it lacks.
- **`getErrorMessage` only inspects errors that look like axios errors** — mocks
  must include `isAxiosError: true` alongside `response.data`.
- **Render-loop smoke test pattern:** use `profileRenders()` from
  `src/test/profileRenders.tsx`, as the page suites do, rather than hand-rolling
  a `<Profiler>`, and assert a LOOSE upper bound on the commit count. Healthy baselines so far:
  LoginPage ~6, MemberDetail ~5 commits on initial mount; bounds set to 50 / 80
  (10× headroom). A real setState-in-render loop produces thousands of commits,
  so loose bounds catch the bug while tolerating legitimate dep changes.
  References: `src/features/auth/pages/__tests__/LoginPage.test.tsx`,
  `src/features/members/pages/__tests__/MemberDetail.test.tsx`. Add this test to
  any new heavy page.
- **Property tests** (`*.property.test.ts`) use fast-check with a bounded
  `numRuns`. `fc.assert` returns a promise and must be awaited, or a failing
  property passes.
- **Mutation testing** (Stryker, `stryker.config.js`) runs over
  `src/shared/utils/lineNetto.ts`, `weekRange.ts` and `tierPrice.ts`, against
  their own unit and property tests only: `make mutation-frontend` (or `npm run
  test:mutation` in react-core). It is not part of `make check` or the CI on a
  push; the quarterly `.github/workflows/mutation.yml` runs it and puts the
  score and the survivors into an issue, with the HTML report as the run's
  `stryker-report` artifact. A surviving mutant gets a focused test unless no
  input can observe it. The HTML report lands in `react-core/reports/mutation/`
  (gitignored).

---

# Part 2 — Reference

## Architecture

jasmin Platform is a multi-tenant CSA (Community Supported Agriculture)
management system built with Django (backend) and React (frontend), deployed
with Docker and Nginx. The platform supports multiple independent tenant
organizations accessing the same codebase through multi-schema PostgreSQL
isolation (via django-tenants).

**Core stack:**

- Backend: Django 5.2, Django REST Framework, PostgreSQL (multi-tenant via
  django-tenants), Redis (cache/Huey broker)
- Frontend: React 19, Vite, TanStack Query, React Router, Ant Design, Lucide icons
- Task queue: Huey (with Redis broker)
- Authentication: JWT (djangorestframework-simplejwt) with tenant-bound tokens
- Build/deploy: Docker Compose, Gunicorn, Nginx, Poetry (Python), npm (Node)

### Multi-tenant design

The platform uses django-tenants to isolate tenant data at the PostgreSQL schema
level:

- **Public schema** — shared data (Tenant definitions, Domains, super-admin users)
- **Tenant schemas** — each tenant gets its own isolated schema containing all
  business data (users, members, payments, etc.). The dev seed creates `test`,
  served at `test.localhost`.

**URL routing:**

- Super-admin platform: `marillen.localhost` (prod: `SUPER_ADMIN_SUBDOMAIN` for
  backend + nginx, and `VITE_SUPER_ADMIN_SUBDOMAIN` — a BUILD arg baked into the
  frontend image, so setting it after the build silently keeps `marillen`) →
  serves SuperAdminApp (tenant management, dashboards)
- Tenant subdomains: `tenant-name.localhost` → serves JasminApp with that tenant's
  data
- Backend detects the tenant via subdomain using `TenantMainMiddleware`

**django-tenants behaviour worth remembering:**

- Queries are automatically scoped to the active schema.
- `TenantMainMiddleware` resolves the tenant from the request (subdomain →
  `Tenant.domain_url` → `schema_name`).
- `SHARED_APPS` models live in the public schema; `TENANT_APPS` models live in
  tenant schemas.
- Migrations must run both `migrate_schemas --shared` (once) and
  `migrate_schemas --tenant` (for each tenant).
- Platform endpoints (tenant management) live on the public schema; super-admin
  users are stored there and don't have tenant-specific roles.

### Backend apps

Located in `jasmin-core/django-core/apps/`:

| App | Purpose |
| --- | ------- |
| `accounts` | User authentication, profiles, roles (member, staff, admin) |
| `authz` | Authorization, role-based permissions, tenant-bound JWT authentication |
| `commissioning` | Members, subscriptions, shares and weekly deliveries, stations and tours, resellers and orders, warehouse/stock |
| `cultivation` | Vegetables, plant families, bed types, plots, cultivation batches and planting history, seed/seedling vendors; a CP-SAT placement planner (`optimizer/`, OR-Tools) run as a Huey job, its candidate plans and solver settings. Writes gated by `CanEditCultivation` (gardener, office, management, admin). The older pages under `src/features/cultivation/pages/` without a backend are still placeholders. |
| `economics` | Chart of accounts — `Account` / `AccountValue` (monthly debit/credit). No API surface. Invoicing lives in `commissioning`, billing in `payments`. |
| `gdpr` | Data export/deletion for GDPR compliance |
| `notifications` | Email templates, notification dispatch, background jobs (via Huey) |
| `payments` | SEPA Direct Debit, billing runs, charge schedules, subscriptions |
| `staff` | Employees (with weekly hours as a planning guide), weekly staff plan, absences, Saturday shifts (the weekly plan's Saturday rows, set from a year view). A read-only sync pulls employees and their absences from an external HR system (`services/hr_system.py`; addresses and an encrypted API token in the tenant settings). Role-gated through `apps.authz`. |
| `shared.tenants` | Tenant and domain models, multi-tenancy bootstrap |
| `shared.super_admin` | Platform-wide admin endpoints (tenant CRUD, etc.) |
| `shared.support` | Support tickets (tenant `tickets`, super-admin `support-tickets`) |

`apps/shared/` also holds standalone always-shared utility modules (importable
from `commissioning`): `audit_log.py` (a bulk update that has to appear in the
change log goes through its `update_and_log`), `audit_log_middleware.py`,
`auth_cookies.py`, `csp_report.py`, `csv_safety.py`, `deferred_email.py`,
`display_formats.py` (dates, times and money in text the server writes for
people, emails above all, go through its `DisplayFormats`),
`host_capabilities.py`, `html_sanitizer.py`, `iban_validator.py`,
`image_upload.py`, `invitations.py`, `iso_week_filters.py`, `languages.py`,
`model_fields.py`, `money.py`, `numbering_hooks.py`,
`openapi_params.py`, `ops_alerts.py`, `outbound_hosts.py`,
`packing_mode_hooks.py`, `pii_logging.py`, `pii_masking.py`,
`query_params.py`, `request_utils.py`, `retention.py`, `same_origin.py`,
`sepa_mandate_hooks.py`, `smtp_host_validator.py`, `subscription_hooks.py`,
`tenant_urls.py`.

**Key Django patterns:**

- Multi-tenant migrations: `makemigrations` creates shared + tenant migrations;
  `migrate_schemas --shared` and `migrate_schemas --tenant` apply them separately
- Tests use pytest fixtures with session-scoped tenant setup (see
  `apps/commissioning/tests/conftest.py`)
- Settings split: `SHARED_APPS` (cross-tenant) and `TENANT_APPS` (per-tenant)
- Email via Django's SMTP backend — MailHog in dev, a tenant/ops SMTP host in
  prod, with an SSRF guard (`SMTP_ALLOW_PRIVATE_HOSTS`) on tenant-supplied hosts
- Security: django-axes for account lockout, django-auditlog for audit trail,
  encrypted fields for PII

### Frontend structure

Located in `jasmin-core/react-core/src/`. **Domain-first ("feature-sliced")**:
everything lives under `app/`, `features/<app>/`, or `shared/` — there are NO
top-level `components/`, `hooks/`, `pages/`, `services/`, `contexts/` folders
anymore.

```
src/
  ├── app/                # bootstrap & shell: App, main, JasminApp, SuperAdminApp,
  │                       #   UnauthorizedPage, routing/ (AppRouter, ProtectedRoute, routes/)
  ├── shared/             # the COMMON layer — importable by any feature
  │   ├── ui/             # design-system primitives  ├── tables/  EditableTable & friends
  │   ├── selectors/      # generic Year/Week pickers ├── layout/  app shell (Sidebar, UserMenu…)
  │   ├── modals/         # generic + cross-feature modals
  │   ├── hooks/          # cross-cutting hooks + the `index.ts` barrel
  │   ├── contexts/       # Auth, Tenant, Locale, Navigation …
  │   ├── services/       # the wire: api.ts, tokenStore, authEndpoints, stepUp
  │   └── utils/  styles/  i18n/  api/ (Orval client)  auth/ (role helpers)
  ├── features/           # ONE folder per app
  │   ├── commissioning/  members/  abos/  customer/  warehouse/   # commissioning bounded context
  │   ├── configuration/  cultivation/  economics/  staff/  auth/  public/  platform/
  │   │     └─ each: pages/  components/ (cards/sections)  modals/  hooks/  pdfs/  services/
  └── test/               # vitest setup, MSW, profileRenders helper
```

Import and boundary rules are in [Structure & imports](#structure--imports).

**Frontend architecture notes:**

- Single codebase with runtime tenant detection (`TenantContext.isPlatformDomain()`)
- `src/app/App.tsx` / `src/app/routing/AppRouter.tsx` dispatch to `SuperAdminApp`
  (platform) or `JasminApp` (tenant) via `isPlatformDomain()`
- Tenant resolution is subdomain-only (backend `TenantMainMiddleware`); the
  frontend sends no tenant header
- React Query is configured (in `src/app/App.tsx`) with `staleTime=0` and
  `refetchOnWindowFocus=true` to avoid stale data across tenant switches
  (`staleTime=0` means data is always stale, so it refetches on mount)

**Key frontend patterns:**

- Routing: React Router with lazy-loaded route components
- Data fetching: TanStack Query with the OpenAPI-generated client (Orval)
- State: React Context for auth/tenant/locale (no separate global state lib;
  Zustand was evaluated and not adopted)
- Forms: Ant Design Form (React Hook Form was evaluated and not adopted)
- PDF generation: @react-pdf/renderer (jsPDF was evaluated and not adopted)
- Auth: JWT. The refresh token lives in an **HttpOnly cookie** (never visible to
  JS); the access token is held **in memory only** (`shared/services/tokenStore.ts`
  — a module-scoped variable), deliberately NOT in localStorage/sessionStorage,
  where it would outlive the page and sit readable for any script. That limits
  what an XSS payload gets without stopping it: running in the page, it can still
  send API requests as the user and call `/api/auth/refresh/` itself (the cookie
  rides along) for a fresh access token. It can never read the refresh token, so
  anything it carries away dies with the access token's 15 minutes. The CSP
  (`nginx/security_headers.conf`) is enforced with `script-src 'self'`, so an
  injected inline or foreign script doesn't run. A hard reload drops the in-memory token and AuthContext silently
  re-obtains one via `/api/auth/refresh/`, which works because the HttpOnly
  cookie survives. **Don't "fix" the reload by persisting the access token to
  storage** — losing it on reload is the point.
- Locale: i18next with language detection and backend translation loader

### API generation

- Backend exposes the OpenAPI schema at `/api/schema/` (via drf-spectacular)
- Frontend runs `npm run generate-api` (orval) to generate the typed API client
- Regenerate after backend API changes: `make generate-api`

### Key dependencies & integrations

- **Payments**: SEPA Direct Debit via custom billing logic (no third-party
  processor in base)
- **Email**: Django's SMTP backend (no Anymail) — MailHog in dev, tenant/ops
  SMTP host in prod
- **PDF generation**: WeasyPrint (backend) and @react-pdf/renderer (frontend)
- **Internationalization**: i18next (frontend), Django i18n (backend), supports
  de/en/fr/it (de is the primary locale and `fallbackLng`)
- **Security**: django-axes (brute force protection), auditlog (action audit
  trail), encrypted model fields (PII)
- **Task queue**: Huey + Redis (async email, notifications, reports)

## Commands

### Docker development

Uses `docker-compose.dev.yml` for a development environment with auto-reload and
bind-mounted source:

```bash
make dev-up                      # Start dev stack (postgres, redis, backend, frontend, nginx)
make dev-down                    # Stop dev stack
make dev-logs                    # Tail logs
make dev-rebuild                 # Rebuild images without cache
make dev-sync-deps               # Install lock changes into the dev containers' venv / node_modules
make dev-reset                   # Full reset (down -v, then up -d --build)
make dev-seed                    # Re-seed the test tenant
make dev-bash                    # Shell into backend container
make dev-shell                   # Django shell in backend container
make dev-migrate                 # Run shared + tenant migrations
make dev-makemigrations          # Create new migrations
make dev-superuser EMAIL=<email> # Super-admin login for marillen.localhost
```

**Access points:**

- Frontend: http://localhost:3000 (gateway nginx proxying frontend dev server + backend)
- Backend API: http://localhost:8000
- API docs: http://localhost:8000/api/docs (Swagger) or http://localhost:8000/api/redoc (ReDoc)
- MailHog: http://localhost:8025 (email inbox)
- Postgres: localhost:5433 (host port, password in `.env.dev` — created via `cp .env.dev.example .env.dev`)

### Local development (no Docker)

**Backend:**

```bash
cd jasmin-core/django-core
poetry install                                        # Install dependencies
poetry run python manage.py migrate_schemas --shared  # Shared schema migration
poetry run python manage.py migrate_schemas --tenant  # Tenant schemas
poetry run python manage.py runserver 0.0.0.0:8000    # Dev server (port 8000)
poetry run python manage.py shell                     # Interactive shell
```

**Frontend:**

```bash
cd jasmin-core/react-core
npm install                      # Install dependencies
npm run dev -- --port 3000       # Dev server with HMR (port 3000)
npm run build                    # Production build
```

### API generation (after backend API changes)

```bash
DEBUG=True make generate-schema  # Generate OpenAPI schema from Django
make generate-frontend-api       # Run orval to update React client
DEBUG=True make generate-api     # Both steps combined
```

`manage.py` force-enables DEBUG only for `runserver` / `shell` / `shell_plus` /
`dbshell`. `spectacular` is not in that set, so without `DEBUG=True` it boots
with `DEBUG=False`, hits the prod boot guards and leaves `schema.yml` silently
stale — which then fails CI's "API schema is up-to-date" step. Running it inside
the backend container works too.

### Testing

**Backend (pytest):**

```bash
make test-local                             # the whole suite against the dev Postgres (:5433)
cd jasmin-core/django-core
POSTGRES_PORT=5433 poetry run pytest -k test_name          # single test by name
POSTGRES_PORT=5433 poetry run pytest apps/payments/tests/  # one app
POSTGRES_PORT=5433 poetry run pytest apps/payments/tests/test_models.py::TestBillingProfileValidation
POSTGRES_PORT=5433 poetry run pytest --maxfail=1 -q        # stop after first failure
POSTGRES_PORT=5433 poetry run pytest --randomly-seed=1234  # replay one random order
POSTGRES_PORT=5433 poetry run pytest -p no:randomly        # file order
POSTGRES_PORT=5433 poetry run pytest --cov --cov-report=html
make mutation-backend                       # mutmut over the money, ISO-week and tier-price cores (host, ~2 min; quarterly in mutation.yml)
```

**`POSTGRES_PORT=5433` is not optional on the host.** The setting defaults to
5432, where a native Postgres usually sits with no `jasmin` role, so a bare
`poetry run pytest` errors in every fixture. `make test-local` sets it for you.
Never run two pytest sessions at once — they share one schema and clobber each
other; give a second run its own `POSTGRES_DB=<name>` (`make test-local
TEST_DB=<name>`, which ignores a `POSTGRES_DB` passed to it).

Pytest configuration lives in `pyproject.toml`:

- `DJANGO_SETTINGS_MODULE = "config.settings"`
- `testpaths = ["apps"]` — only discovers tests in `apps/`
- `python_files = ["test_*.py"]`, `python_classes = ["Test*"]`,
  `python_functions = ["test_*"]`
- Fixtures: session-scoped tenant setup in `apps/commissioning/tests/conftest.py`
  (re-exported by other apps)

**Frontend (Vitest):**

```bash
cd jasmin-core/react-core
npm run test:run                 # Run tests
npm run type-check               # TypeScript check (no emit)
npm run test:coverage            # v8 coverage, report-only; HTML in react-core/coverage/ (nightly in coverage.yml)
npm run test:mutation            # Stryker on the money / ISO-week / tier-price helpers (quarterly in mutation.yml; make mutation-frontend)
```

**E2E tests (Playwright):**

```bash
make e2e-install                     # once: npm ci + Chromium in jasmin-core/e2e
make e2e                             # seed_e2e, then the suite (dev stack must be up)
make e2e E2E_ARGS="--repeat-each=3"  # extra Playwright args
make e2e-ui                          # Playwright UI mode
```

`jasmin-core/e2e/` is a package of its own (pinned `@playwright/test`, its own
`npm run type-check`), outside react-core's lint, type-check and tests. It runs
against the dev stack in its own `e2e` / `e2e_other` tenants, never in `test`.
CI runs it on every push to main, nightly and on demand
(`.github/workflows/e2e.yml`); a newer push cancels the running suite. Its
README holds the details; the rules:

- Select by role and accessible name; a `data-testid` only where none fits.
- The E2E tenants run in English. Assert copy through `t("ns.key")` from
  `support/i18n.ts` (react-core's `en` locale files), never as a literal.
- No `waitForTimeout`: wait for a visible result or a response.
- The stack runs on the real clock: compute weeks and dates at run time.
- Every test creates the rows it changes, with a unique run id.
- `workers: 1`. A flaky test is fixed or removed within the week.
- Every page a flow reaches gets an axe check
  (`expectNoAccessibilityViolations` from `support/axe.ts`). Its list of known
  violations only shrinks: a fixed one is deleted from it in the same change.
- Mail-reading flows use `support/mailhog.ts` with a per-run address. The
  super-admin login is throttled to 10 an hour per IP, so the setup project
  logs in once per run (`test.use({ superAdmin: true })` reuses it); the
  README has the Redis command that resets the throttle — never
  `cache.clear()`.
- The dev `backend` reloads on code changes, the `huey` container doesn't:
  restart it (`docker compose -f docker-compose.dev.yml restart huey`) after
  pulling backend changes.

### Linting & code quality

`make check` runs everything CI checks except the image builds and the nginx
config check, in the dev containers (`make dev-up` first): deps-check, lock-check,
secrets, lint-shell, format, ruff, import-contracts, module-length, vulture,
mypy, migrations-check, schema-check, api-breaking-changes, client-check,
type-check, lint, lint-pins, knip, audit, test-local, test-frontend, size.
The E2E suite is not part of it, yet `scripts/update.sh` and `make release` need
its run on main to be green; `make e2e` runs it locally.
`client-check` runs orval on `schema.yml` and fails when that changes the
generated client, which it then leaves regenerated in place.
`api-breaking-changes` (`scripts/api_breaking_changes.sh`) runs oasdiff between
`schema.yml` and the one of the newest release tag, and the one of `origin/main`
(in CI the newest main commit whose CI passed), and fails on a change that
would break a bundle a live tab still runs (a removed endpoint or response
field, a narrowed enum, a newly required request field); a deliberate break
goes into `scripts/api_breaking_changes.ignore` with its reason. `lint-shell`
runs shellcheck over the shell scripts, hadolint over the Dockerfiles and
zizmor (offline, `.github/zizmor.yml`) over the workflows and `dependabot.yml`.
The backend suite runs on the host (`test-local`), as in CI's checkout: some
tests read repo files outside `django-core` that the backend container doesn't
mount. `deps-check` comes first because the containers' venv and `node_modules`
are named volumes a lock change never reaches; when it fails, `make
dev-sync-deps` installs the locks into them (the host venv: `poetry sync`). `secrets` (`scripts/secret_scan.sh`) runs CI's
gitleaks over the files a commit would carry, not the gitignored ones.

`make check-backend` and `make check-frontend` run its two halves. The
frontend half adds `test-cross-stack`: the backend test modules that name
`react-core` and read its files — the role list, the error-code locales, shared
constants, the tier-price cases, the e-invoice samples, and the comment guard
over `src`. No frontend test reads a backend file; the backend reaches the
frontend only through `schema.yml` and the generated client.

Much of it also runs on `git commit` through pre-commit (once you have run
`pre-commit install`): gitleaks secret scanning, `ruff --fix` and `ruff
format` over `jasmin-core/django-core/(apps|config|core|scripts)`, and `npm
run lint` over the frontend `src`. The ruff hooks run the locked ruff from the
backend's Poetry venv on the host. The lint one passes `--extend-ignore` for
the hygiene rules (naming, complexity, argument and statement counts) because
those are gated in CI through `scripts/ruff_baseline.py` instead — ruff reports
every finding in a file you touch rather than only your lines, so leaving them
on here would block a commit on pre-existing findings elsewhere in the same
file. Skip one hook with `SKIP=ruff git commit`, or all of them with
`--no-verify`.

**Backend:**

```bash
poetry run ruff format --check apps config core scripts   # Check formatting (CI)
poetry run ruff format apps config core scripts           # Auto-format
poetry run ruff check apps config core scripts            # Lint
poetry run ruff check apps config core scripts --fix
poetry run pip-audit                                      # Security audit (dependencies)

poetry run python scripts/mypy_baseline.py check          # Type check (CI gate)
poetry run python scripts/mypy_baseline.py freeze         # Re-freeze after fixing findings
```

Ruff config lives in `pyproject.toml` (`[tool.ruff]` and `[tool.ruff.lint]`). The
selected rule set is `E,F,B,BLE,UP,I`, the Django-style rules
`W291,W293,G004,RUF005,DJ012` (see [Django coding style](#django-coding-style)),
the safety rules `RUF100,DTZ,T20,PERF,S` (tests and conftest files are exempt
from `S,DTZ,PERF,T20`, the gate scripts from `T20,S603`; a justified site
carries `# noqa: <code> - <reason>`), plus the hygiene rules
`N,C901,PLR0913,PLR0915` (gated against `ruff-baseline.txt`, see
[Hygiene gates](#hygiene-gates)), with `__init__.py` re-exports, conftest
fixtures, Django settings star-imports, generated migrations, and the
`apps/cultivation/optimizer/**` solver code allow-listed. The formatter reads
`[tool.ruff]` too: lines wrap at 88, migrations are left as `makemigrations`
writes them, and the target is py314, so it writes `except A, B:` without
parentheses (PEP 758).

**Frontend:**

```bash
npm run lint                     # ESLint check
npm run lint:fix                 # Auto-fix issues
```

**CI/CD** — configured in `.github/workflows/ci.yml`:

- Runs on all pushes to main and all PRs, and weekly on main (or on demand) so
  the dependency audits catch new advisories between pushes; seven jobs, one of
  them only on the weekly and manual runs
- Frontend: the generated client matches `schema.yml`, type-check, lint,
  `lint:pins`, knip, production build, bundle-size budget, vitest, npm audit
  (fails closed when npm returns no audit report)
- Backend: ruff format, ruff baseline, mypy baseline, import contracts, module
  length, vulture, the oasdiff check against the newest release's `schema.yml`,
  pytest (with a Postgres service for django-tenants tests)
- Production images: builds the backend runtime, frontend nginx and backup
  images from `docker-compose.yml`; Trivy scans their OS packages, and a HIGH
  or CRITICAL finding with a fixed version fails. The Dockerfiles' final stages
  upgrade the base image's packages (`apt-get upgrade`, `apk upgrade`), so only
  a fix the distribution has announced but not yet published can fail, and
  `.trivyignore` skips one of those with an expiry date. It then boots them on
  production settings with the app logged in as its own database role, runs
  Django's deploy checks (`check --deploy --fail-level WARNING`; an accepted
  warning is silenced in `SILENCED_SYSTEM_CHECKS` with its reason), runs the
  migration trial and the deploy's migration command, and takes a backup
  through a restore (`docker-smoke` boots the dev image). The weekly run also
  scans the images run as published (Postgres, nginx, Uptime Kuma, …) and keeps
  one open issue with the counts, which a run without findings closes
- Gateway: the nginx config check, shellcheck over the shell scripts, hadolint
  over the Dockerfiles and zizmor over the workflows
- Two "you forgot to regenerate" gates fail PRs most often: `makemigrations
  --check --dry-run`, and the schema-freshness diff (`spectacular` then
  `git diff --exit-code` on `schema.yml`)
- Concurrency-cancels in-flight runs when a new commit lands on the same branch/PR
- `mutation.yml` runs on a schedule, not on pushes: Stryker and mutmut on the
  1st of January, April, July and October, or on demand. It opens one issue
  with both scores and the surviving mutants, also when a job failed;
  surviving mutants never fail it; the issue also lists the tool versions
  pinned outside Dependabot's reach
- `coverage.yml` runs nightly and on demand: vitest and pytest coverage, the
  totals in the step summary and the HTML reports as artifacts. Report-only: a
  number never fails it

### Production deployment

**Build & deploy:** there are no `make prod-*` targets, but there IS a committed
flow — run `./scripts/deploy.sh` from the repo root on the server. It is
idempotent: validates `.env` (a secret under 32 characters stops it;
`ALLOW_SHORT_SECRETS=1` in the environment deploys anyway), issues the wildcard cert, pulls the newest build
of every image tag and builds under a release tag (`<UTC time>-<git hash>`, the
last five kept), runs the new migrations on a copy of the database
(`scripts/migration_trial.sh`), snapshots it — a failure of either stops the
deploy before anything changes, the tag the services run included — then runs
them on the live database while the old release still serves, moves that tag to
the release, brings the core stack up and waits for backend health. A failed
migration stops the deploy before the switch. A bare `docker compose build`
skips all of that and moves the running tag at once.
`scripts/update.sh` is the "I pushed — now what?" wrapper around it, and it
deploys only a commit CI and E2E passed: before it fast-forwards it asks the
GitHub API (no token — the repository is public) for the newest CI run and the
newest E2E run of that commit's push to `main`, and anything but `success` for
either — still running, red, cancelled, no run, no answer — stops it.
`--skip-ci-check` (or `SKIP_CI_CHECK=1`) skips both, the emergency override for
a GitHub outage. Incoming changes to the deploy, the server setup or the CI
workflows it lists and deploys only after a "y", the override included.
`scripts/rollback.sh` switches back to a kept release whose migrations are a
prefix of those the database has applied. Both end by probing
`https://<domain>/health/ready/`, which answers 200 only while the backend
reaches the database and Redis takes writes — `/health/`, the containers'
healthcheck, is liveness only and stays 200 through an outage of either. A
failed probe stops nothing, but makes the script exit 1 at the very end.

**Database backups:** the `backup` service runs them — a nightly GPG-encrypted
`pg_dump` plus a media archive (`backups/backup.sh`), with an rclone off-host
push scaffold; deploy.sh adds a DB-only `predeploy` dump before every deploy.
Every backup is deleted once it is a year old, by the nightly run itself: on the
server, where it keeps one a week after 30 days, and off-host. Huey mounts
`backups/` read-only, as the directory also holds `restore.sh`, the image's build
files and the rclone config.
`BACKUP_ENCRYPTION_KEY` is required; compose refuses to start without it.
Don't hand-roll `pg_dump`; that skips the encrypted path. The restore procedure
is in the header of `backups/restore.sh`. The nightly run also keeps an
encrypted copy of each finished day of the app's log in `backups/logs/`, and
off-host under `logs/`, for a year; `backup.sh` alone writes and prunes that
directory, and its "App log copy" section has the command that reads a day.

**Database roles:** backend and huey log in as the app's own role,
`APP_DB_USER`, which owns the database and everything in it but is no
superuser; the superuser `POSTGRES_USER` serves backups, restores and psql.
`postgres/app_db_role.sh` creates the role with a new data volume, and its
header has the steps for moving a running database over; a restore loads the
dump as the role. While `APP_DB_USER` is unset, the app logs in as the
superuser. A migration that needs a superuser fails in CI's production-images
job. The role owns `public` and may create schemas, so it could plant an
operator, function or view for a superuser session to run: every superuser
session in the scripts pins `search_path` to `pg_catalog`, quotes names, and
reads plain tables only, each locked before it is checked. A superuser's own
psql there pins it too (`PGOPTIONS='-c search_path=pg_catalog' psql …`), and SQL
built from the app's data quotes it.

**Query statistics:** Postgres loads `pg_stat_statements`, utility statements
left out, so no `CREATE ROLE … PASSWORD` text is kept. The extension lives in
the `postgres` database (`postgres/pg_stat_statements.sh`, whose header has the
query for the 20 slowest), never in the app's, whose dump has to load as the
app's role. Slow statements are deliberately not logged: the app's queries carry
their values in the text, personal data among them, and the journal would keep
them. For the same reason a failed statement is logged as its error line only
(`log_error_verbosity=terse`, `log_min_error_statement=panic`), without the
DETAIL that quotes the row and without the statement.

**Stack components** (`docker-compose.yml`):

- `postgres`: PostgreSQL 18, persistent volume. A new major can't open the
  old data directory: `scripts/upgrade_postgres.sh` copies the data onto the
  new major's volume, and `deploy.sh` refuses to deploy one before it has
- `redis`: Redis 7 for cache and Huey broker
- `backend`: Django + Gunicorn
- `huey`: Background task worker (async jobs, notifications)
- `frontend`: React + Nginx (built SPA); keeps the hashed assets of the last
  three releases on the `frontend_assets` volume, so a tab still running an
  older release can lazy-load its chunks after a deploy
- `gateway`: Public Nginx with TLS, routes to backend/frontend. While
  `BUNNY_ORIGIN_SECRET` is set, the tenant hosts serve only requests that came
  through the Bunny pull zone and take the client's IP from Bunny's
  `X-Forwarded-For` (`nginx/render_config.sh`) — so a new tenant's hostname
  has to be in the pull zone before it gets any answer
- `certbot`: Let's Encrypt renewal (wildcard certs via Linode DNS plugin)
- `backup`: nightly encrypted DB dump + media archive
- `uptime-kuma`: uptime monitor with the push monitors for backup, huey and the
  login to the platform's mail account, which carries the operator alerts
  (`KUMA_PUSH_SMTP_URL`); its UI on `127.0.0.1:3001`, reached through an SSH
  tunnel. It sits on `monitoring-net`, off the app's `jasmin-net`; a service of
  the app that listens on a port must not join it. GlitchTip (`glitchtip-web`,
  `127.0.0.1:8004`) starts once its database exists

### Management commands

The repo's own commands. `check_invoice_hashes`, `reconcile_current_stock`,
`seed_demo_data`, `seed_test_users`, `seed_dev_lists` and
`seed_dev_saturday_shifts` work inside one tenant's schema, so they run through
`python manage.py tenant_command <command> --schema=<schema>`; the others find
their schemas themselves. In production, run them in the backend container
(`docker compose exec backend python manage.py …`).

| Command | Where | What it does, and when to run it |
| ------- | ----- | -------------------------------- |
| `createsuperadmin` | both | Creates a platform super-admin login in the public schema, asking for the password; `--update-if-exists` resets an existing one's password and re-activates it — the only way to do that from the shell. `--list` prints every account with its state and last sign-in, `--deactivate --email …` closes one; creating, resetting or deactivating an account from the shell mails the operator. `make dev-superuser EMAIL=…` in dev. Every backend/huey start runs `--bootstrap` from `DJANGO_SUPERUSER_*`, which creates one only while none exists and never touches an existing account. |
| `check_invoice_hashes` | prod | Checks one tenant's finalized invoices against their sealed hashes; exits 1 on drift and logs `invoice.hash_drift` to the security log. Huey's `nightly_invoice_hash_check` checks every tenant at 03:00 and emails the operator, so run this for an on-demand check. |
| `reconcile_current_stock` | prod | Compares one tenant's stock balances and snapshots with the movement ledger; `--fix` rebuilds the rows that drifted. Run when stock figures look wrong. |
| `normalize_ibans` | prod, once after its deploy | Rewrites every billing profile's IBAN into the canonical form the SEPA export needs (no spaces, upper-case), in all active tenants or in `--tenant <schema>`; preview with `--dry-run`. Idempotent. An IBAN that is invalid even then is left unchanged and listed by member number for the office to correct. Run it once after the deploy that brought it; afterwards only when stored IBANs look wrong. |
| `regenerate_charge_schedules` | prod | Re-plans every billable subscription's charges, in all active tenants or in `--tenant <schema>`. A subscription change re-plans its own charges and the office can regenerate its tenant's; run this when every tenant needs it, e.g. after a billing change. |
| `recompute_virtual_size_shares` | prod | Recomputes the writable-week shares of every virtual size and of every physical size it packs as, along its succession chain, so stored theoreticals and movements carry a virtual size's demand once, on the member running each week. Run it once after the deploy that brought the recompute of the virtual size itself; afterwards only when a virtual size's demand is counted twice or shows on a succeeded size. Idempotent; `--tenant <schema>` for one tenant. |
| `clear_legacy_crate_notes` | prod, one-shot | Clears the "+N" / "-N" notes the crate amount adjustment used to write on order, delivery-note and invoice crate rows, which the crate summaries would now show as the office's own. Only a note that is exactly a sign and a number goes; a finalized row, or one of a finalized document, keeps its note and is counted. Idempotent; `--dry-run`, `--tenant <schema>` for one tenant. |
| `prune_orphan_support_tickets` | prod | Deletes the support tickets of tenants that no longer exist. Huey runs it nightly at 04:45; run it by hand right after a tenant teardown. |
| `replay_gdpr_deletions` | prod, after a restore | Re-applies the GDPR erasures a backup restore undid, from the deletion ledger kept outside the database (`--ledger`, `--dry-run`). Run it after the restore: backend and huey refuse to start on the restored database until a real run (no `--dry-run`) has finished; the module docstring has the command line. |
| `rotate_django_secret`, `rotate_db_password` | prod | Generate a new secret and print the steps to apply it; they change nothing themselves. |
| `rotate_email_creds` | prod | Clears every tenant's stored SMTP password, so an admin of each farm has to re-enter it before mail goes out again. Preview with `--dry-run`. |
| `rotate_bunny_token` | prod | Prints the rotation steps for the Bunny account's API key and for the origin secret (`BUNNY_ORIGIN_SECRET`); both are changed by hand. |
| `rotate_field_encryption` | prod | Re-encrypts every encrypted field with the first key in `FIELD_ENCRYPTION_KEY` — step 3 of the key rotation its docstring describes. `--dry-run`, `--schema`. |
| `run_periodic_tasks_now` | dev, QA | Runs every Huey periodic task once, in-process (`--only`, `--skip`). Nothing stops it in production, where it does at once what the schedule would. |
| `seed_demo_data` | a farm's test instance | Fills the empty data lists of an instance a farm tries jasmin on: share articles of a whole year with prices, extra articles, crates, plots, suppliers and reseller customers without an email address. No forecasts, offers, orders or planning, which the farm tries out itself, and nothing a host application syncs. Refuses to run once an article, crate, plot or reseller exists. Inside Tapir it runs as a plain `manage.py seed_demo_data`, before or after the sync. |
| `seed_dev_tenant` | dev | Creates or refreshes the `test` tenant at `test.localhost` with an admin and the persona logins (`make dev-seed`). |
| `seed_dev_lists` | dev, after `seed_test_users` | Fills this ISO week and the next with what the printed lists show: December produce with packaging units, crates, plots and suppliers, forecasts and share planning, 36 members (most at the largest station of the last delivery day, some with fruit, bread or honey), four reseller customers' orders and a market price for every PLU, all through the app's services. Builds on the tenant's data and adds only what is missing, so it is idempotent; nothing is deleted or finalized. A first run takes a few minutes, as subscription confirmations are capped per minute. |
| `seed_dev_saturday_shifts` | dev | Gives every ISO week of the current year without a Saturday row two employees on Saturday (every third week three), in turns and passing over an absence, for the Saturday-shift page and its PDF. Idempotent. |
| `seed_cultivation_demo` | dev | Fills one tenant (`--schema`) with a small market garden for the placement planner: plots, bed types, vegetables, finalized batches of next year (`--year`) and two years of rotation history. Idempotent; `--clean` removes only what it made. |
| `seed_e2e` | dev | Creates or refreshes the E2E suite's `e2e` and `e2e_other` tenants (`e2e.localhost`, `e2e-other.localhost`) with the persona logins; in `e2e` the commissioning data the flows use (`seed_e2e_commissioning`: share type, day, station, order-day defaults, a share article, a confirmed subscription for the member persona), SMTP to MailHog and the `de` CSV format; and the platform super-admin `e2e-superadmin@example.com`. `--reset` drops and recreates those two tenants only. `make e2e` runs it. |
| `seed_test_users` | dev | Creates or resets the `test-*@example.com` persona logins, password `Test-Test-2026`. |
| `seed_user_status_demo` | dev | Seeds members and resellers in every account status, for the status-button demos (`--schema`, `--clean`). |

Every `rotate_*` command but `rotate_field_encryption` shares its code with the
super-admin "Run rotation" buttons. The seed commands but `seed_demo_data`
refuse to run with `DEBUG=False`.

## Test fixtures & patterns

Tests in `apps/*/tests/` use pytest with session-scoped database setup.

**Shared fixtures** (from `apps/commissioning/tests/conftest.py`):

| Fixture | What it gives you |
| ------- | ----------------- |
| `_tenant_schema` | Creates the `test_pytest` schema (session-scoped, shared across apps via get-or-create) |
| `tenant` | Switches the DB connection to the `test_pytest` schema |
| `user` | Authenticated `JasminUser` with `office` role |
| `member_user` | Authenticated `JasminUser` with `member` role only |
| `api_client` | DRF APIClient authenticated as `user` |
| `step_up_client` | `api_client` whose token carries a fresh `step_up_verified_at` claim — required by any `RequiresStepUp` endpoint; plain `api_client` leaves `request.auth` None, so the gate raises before the view runs |
| `anon_client` | Unauthenticated APIClient |
| `api_request_factory` | DRF APIRequestFactory for unit-testing views without routing |

**App-specific fixtures** (e.g. `apps/payments/tests/conftest.py`) re-export the
shared fixtures and add domain-specific ones (`billing_profile`, `subscription`).

**Factories** — factory-boy for test data creation (see imports in conftest.py),
e.g. `MemberFactory(user=user)` creates a Member with a linked `JasminUser`.

**Key patterns:**

- One schema for the whole suite: every app's conftest re-exports commissioning's
  session-scoped `_tenant_schema` (`test_pytest`); only `apps/shared/tenants/tests/`
  owns its own (`test_tenants`). There is no pytest-xdist — two concurrent pytest
  sessions clobber the same schema, so give a second run its own `POSTGRES_DB`
- Use `@pytest.mark.django_db` if needed (usually implicit with fixtures)
- Parametrize with `@pytest.mark.parametrize` for data-driven tests
- Time travel: the `time-machine` library; the suite starts every test on one
  fixed day (see [Backend testing](#backend-testing))
- Mock external calls (email, Huey, payments) with `unittest.mock`
- `apps/commissioning/services/recompute.py` provides `recompute_shares()` and
  `recompute_order_contents()` — call these at the end of any service operation
  that mutates `ShareContent`, `ShareDelivery`, or `Forecast`

## Configuration files

**Backend settings** — `jasmin-core/django-core/config/settings.py`

- Multi-tenant setup: `SHARED_APPS`, `TENANT_APPS`, `PUBLIC_SCHEMA_NAME`, `ROOT_URLCONF`
- Security: CSRF, CORS, rate limiting (django-axes)
- Email: Django SMTP backend config (host, port, TLS), per-tenant overrides
- JWT: token lifetime (access 15m, refresh 7d), rotation enabled
- Logging: on bare metal, three rotating files — `app.log`, `auth.log`,
  `security.log` (the `tenants` logger writes into `app.log`); in any container
  every logger in `LOGGING` writes to stdout, and in production also to one file
  per UTC day on the logs volume (`core/day_log_file.py`), which the backup
  container copies off-host. gunicorn's own lines and the entrypoint's go to
  stdout only

**Frontend config** — `jasmin-core/react-core/vite.config.js` (plugins, aliases,
dev server); `vite.config.production.js` extends it with the build settings
(`npm run build`); `vitest.config.ts` for tests. Aliases must stay in sync
across `vite.config.js`, `vitest.config.ts` and `tsconfig.json`.

- Path aliases: `@`, `@app`, `@shared`, `@features`, `@hooks`, `@routing`
- API proxy: proxies `/api`, `/media`, `/static` to backend (tenant-aware)
- Build (Rolldown): named chunks for React, the router, the API client, Ant
  Design's config provider and the PDF stack (`codeSplitting.groups`), one per
  language. Rolldown loads every module a barrel re-exports with each chunk
  that imports the barrel, so a component with a heavy library (the recharts
  charts) is imported by its own path, not through `@shared/ui`. `npm run size`
  budgets the boot path and its boot code

**Docker Compose** — multi-stage builds, dev vs. runtime targets, health checks

- Frontend builds during image creation (production) or mounts source (dev)
- Backend entrypoint: `docker_entrypoint.sh` handles migrations, collectstatic,
  gunicorn/runserver selection

**Environment** — `.env.dev.example` (dev template — `cp .env.dev.example
.env.dev`) and `.env.example` (prod template → `.env`)

- Required in prod: `DJANGO_SECRET_KEY`, `FIELD_ENCRYPTION_KEY`, `INVOICE_HASH_KEY`
  (the key of the invoices' tamper hash, an HMAC; losing it leaves every sealed
  hash unverifiable, and `INVOICE_HASH_KEY_FALLBACKS` keeps an old one during a
  rotation), `POSTGRES_*`, `FRONTEND_DOMAIN`
- Development defaults use insecure values (for convenience)

## Common workflows

**Add a new tenant-scoped feature:**

1. Create a new Django app in `apps/` with models
2. Register it in `TENANT_APPS` in `config/settings.py` (or `SHARED_APPS` if its
   data is public-schema) — until you do, `makemigrations` produces nothing and
   step 3 silently no-ops
3. Add migrations (stored in `apps/myapp/migrations/`)
4. Run `make dev-migrate` to apply to shared + tenant schemas
5. Add DRF viewsets/views in the app's `viewsets.py`/`views.py` and wire routes in
   `apps/<app>/urls.py`; ensure the app is `include()`d in `config/tenant_urls.py`
6. Generate schema: `DEBUG=True make generate-schema`
7. Generate React client: `make generate-frontend-api`
8. Build React pages under `src/features/<app>/pages/` (with co-located
   `components/`, and `modals/`/`hooks/` for app-specific ones; generic ones go
   in `src/shared/`)

**Update an existing API:**

1. Modify the Django viewset/serializer
2. Generate the new schema: `make generate-schema`
3. Regenerate the React client: `make generate-frontend-api`
4. Update the React components using the new API

**Add a migration after model changes:**

```bash
cd jasmin-core/django-core
poetry run python manage.py makemigrations
# Creates both shared and tenant migrations
poetry run python manage.py migrate_schemas --shared
poetry run python manage.py migrate_schemas --tenant
```

**Debug tenant issues:**

```bash
make dev-bash                                          # Enter backend container
python manage.py tenant_command shell --schema=test    # Tenant-specific shell
python manage.py tenant_command showmigrations --schema=test
```

**Monitor background tasks:**

- Huey logs appear in `make dev-logs` output
- `make huey` runs a worker on the host (`manage.py run_huey -w 1 -k thread`)
  when you want the queue draining outside the dev stack
- In dev docker-compose, check redis at `localhost:6379`
- Production: Huey is a separate service consuming the Redis queue

## Debugging & logs

- **Backend**: on bare metal, logs in `jasmin-core/django-core/logs/` (app.log,
  auth.log, security.log); in Docker, container stdout — `make dev-logs` in dev,
  and in prod the host's journal (`docker compose logs backend`, or
  `sudo journalctl CONTAINER_NAME=<container>` for older entries). Past days of
  the app's own lines are also in the encrypted copies under `backups/logs/`
- **Frontend**: browser console + Vite HMR logs
- **Docker Compose**: `make dev-logs` tails all services
- **Database**: `docker exec -it jasmin-postgres-1 psql -U jasmin -d jasmin`
  (compose sets no `container_name`, so names carry the project prefix and `-1`)
- **API docs**: `/api/docs/` (Swagger) and `/api/redoc/` (ReDoc) during development
