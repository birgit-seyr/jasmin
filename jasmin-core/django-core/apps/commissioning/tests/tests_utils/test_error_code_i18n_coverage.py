"""Drift guard: every backend error ``code`` must have a frontend i18n entry.

`JasminError` subclasses carry a stable `code` field (e.g.
`"commissioning.share_days_locked"`) that the frontend looks up in
`react-core/src/shared/i18n/locales/<lang>/errors.json` to render an authored,
localized message. When someone adds a new error class without adding the
matching i18n entry, the user gets the raw backend message (English) until
someone notices. This test fails the build instead, so it gets noticed.

Run: ``poetry run pytest apps/commissioning/tests/tests_utils/test_error_code_i18n_coverage.py``
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from apps.commissioning.services.send_failures import SendFailure

# Anchor on django-core itself (this file is
# apps/commissioning/tests/tests_utils/<file>, i.e. parents[4]) and derive the
# sibling react-core. Anchoring on a fixed directory instead of counting up to
# the repo root keeps these paths correct if the tree is relocated.
DJANGO_CORE = Path(__file__).resolve().parents[4]
REACT_CORE = DJANGO_CORE.parent / "react-core"
APPS_DIR = DJANGO_CORE / "apps"


def _relative(path: Path) -> str:
    return path.relative_to(DJANGO_CORE).as_posix()


def _discover_errors_modules() -> list[Path]:
    """Every ``errors.py`` under ``apps/``, at ANY depth, and every module of an
    ``errors/`` package.

    Apps are not all one level deep: ``apps/shared/tenants``,
    ``apps/shared/super_admin`` and ``apps/shared/support`` are nested, so a
    one-level ``apps/*/errors.py`` scan covers neither them nor any future
    nested app. An app whose errors outgrew one module keeps them in an
    ``errors/`` package (``apps/commissioning/errors/``), whose modules carry
    other names. Test and migration trees are skipped — an errors module there
    would be fixture code, not a wire contract.
    """
    candidates = [*APPS_DIR.rglob("errors.py"), *APPS_DIR.rglob("errors/*.py")]
    return sorted(
        path
        for path in candidates
        if not {"tests", "migrations"} & set(path.relative_to(APPS_DIR).parts)
    )


ERRORS_FILES = [DJANGO_CORE / "core" / "errors.py", *_discover_errors_modules()]

# Every errors module that exists today. Discovery must keep finding all of them:
# the scope of this guard can otherwise shrink in silence — a renamed app, a
# moved module, a re-narrowed glob — and the codes it stops covering reach
# users as raw English without any test turning red.
EXPECTED_ERRORS_MODULES = frozenset(
    {
        "core/errors.py",
        "apps/accounts/errors.py",
        "apps/authz/errors.py",
        "apps/commissioning/errors/__init__.py",
        "apps/commissioning/errors/deletion.py",
        "apps/commissioning/errors/delivery.py",
        "apps/commissioning/errors/generic.py",
        "apps/commissioning/errors/members.py",
        "apps/commissioning/errors/orders.py",
        "apps/commissioning/errors/shares.py",
        "apps/commissioning/errors/subscriptions.py",
        "apps/commissioning/errors/time_bound.py",
        "apps/gdpr/errors.py",
        "apps/notifications/errors.py",
        "apps/payments/errors.py",
        "apps/shared/errors.py",
        "apps/shared/super_admin/errors.py",
        "apps/shared/support/errors.py",
        "apps/shared/tenants/errors.py",
        "apps/staff/errors.py",
    }
)

# Discovered errors.py modules deliberately held out of the i18n requirement,
# each mapped to the reason. A module whose codes never reach a user still has
# to be DISCOVERED and then listed here — being missed by the scan is the
# failure mode this guard exists to prevent, so "no user-facing codes" is a
# statement someone writes down, not something a glob decides. Exemptions for
# individual codes go in SERVER_TRANSLATED_CODES instead.
EXEMPT_ERRORS_MODULES: dict[str, str] = {}

# The modules whose codes must have i18n entries.
COVERED_ERRORS_FILES = [
    path for path in ERRORS_FILES if _relative(path) not in EXEMPT_ERRORS_MODULES
]

I18N_LOCALES_DIR = REACT_CORE / "src" / "shared" / "i18n" / "locales"
REQUIRED_LANGS = ("de", "en")

# Helper functions that FORWARD a ``code=`` kwarg into a JasminError (so an
# inline ``code=`` on a call to one of these reaches the wire as the envelope
# code, exactly like constructing the error directly). Kept as a small explicit
# allowlist because they can't be discovered from errors.py.
_CODE_FORWARDING_HELPERS = frozenset(
    {
        "assert_not_finalized",
        "parse_body_date",
        "parse_composite_id",
        "parse_composite_pk",
    }
)

# The keywords a wire code travels under: ``code=`` on an error class or a
# helper, and the two codes ``parse_body_date`` takes.
_CODE_KEYWORDS = frozenset({"code", "required_code", "format_code"})

# Codes that intentionally pass through to DRF/Django's server-side
# translations and shouldn't be translated again on the frontend.
SERVER_TRANSLATED_CODES = frozenset(
    {
        "validation_error",
        "not_authenticated",
    }
)


def _collect_backend_codes() -> set[str]:
    """Parse every errors.py and return the union of `code = "..."` literals."""
    codes: set[str] = set()
    for path in COVERED_ERRORS_FILES:
        if not path.exists():
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            for stmt in node.body:
                # Match either bare `code = "..."` or annotated `code: str = "..."`
                if isinstance(stmt, ast.Assign):
                    targets = stmt.targets
                elif isinstance(stmt, ast.AnnAssign):
                    targets = [stmt.target]
                else:
                    continue
                for tgt in targets:
                    if (
                        isinstance(tgt, ast.Name)
                        and tgt.id == "code"
                        and isinstance(stmt.value, ast.Constant)
                        and isinstance(stmt.value.value, str)
                    ):
                        codes.add(stmt.value.value)
    return codes


def _jasmin_error_callees() -> set[str]:
    """Names whose call carries a wire-reaching ``code=``: every class defined
    in an errors.py (all ``JasminError`` subclasses by the per-app convention)
    plus the code-forwarding helpers. A Django/DRF ``ValidationError`` is NOT in
    this set — its ``code=`` is flattened to ``validation_error`` by the DRF
    exception handler and never reaches the client as the envelope code, so
    scanning by callee (not just "any ``code=``") avoids demanding i18n for
    field-validation codes that the frontend can't key on."""
    names = set(_CODE_FORWARDING_HELPERS)
    for path in COVERED_ERRORS_FILES:
        if not path.exists():
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ClassDef):
                names.add(node.name)
    return names


def _app_modules() -> list[Path]:
    """Every non-test, non-migration app module."""
    modules: list[Path] = []
    for py in sorted((DJANGO_CORE / "apps").rglob("*.py")):
        parts = py.relative_to(DJANGO_CORE / "apps").parts
        if "tests" in parts or "migrations" in parts:
            continue
        modules.append(py)
    return modules


def _call_name(call: ast.Call) -> str | None:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _collect_inline_codes() -> set[str]:
    """Codes raised INLINE as ``SomeJasminError(..., code="x")`` (or via a
    code-forwarding helper) rather than declared as an errors.py class attribute.

    ``JasminError.__init__`` takes a per-instance ``code=``, so a viewset/service
    can mint a wire-reaching code without a dedicated error class — invisible to
    :func:`_collect_backend_codes`. Scanning by callee keeps this to codes that
    actually surface as the envelope ``code`` (see :func:`_jasmin_error_callees`)."""
    callees = _jasmin_error_callees()
    codes: set[str] = set()
    for path in _app_modules():
        try:
            tree = ast.parse(path.read_text())
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if _call_name(node) not in callees:
                continue
            for kw in node.keywords:
                if (
                    kw.arg in _CODE_KEYWORDS
                    and isinstance(kw.value, ast.Constant)
                    and isinstance(kw.value.value, str)
                ):
                    codes.add(kw.value.value)
    return codes


def _flatten(obj: dict, prefix: str = "") -> set[str]:
    """`{a: {b: "..."}}` -> `{"a.b"}`."""
    keys: set[str] = set()
    for k, v in obj.items():
        path = f"{prefix}{k}"
        if isinstance(v, dict):
            keys |= _flatten(v, prefix=f"{path}.")
        else:
            keys.add(path)
    return keys


def _load_i18n_codes(lang: str) -> set[str]:
    path = I18N_LOCALES_DIR / lang / "errors.json"
    if not path.exists():
        return set()
    return _flatten(json.loads(path.read_text()))


@pytest.mark.parametrize("lang", REQUIRED_LANGS)
def test_every_backend_error_code_has_i18n_entry(lang: str) -> None:
    backend_codes = (
        _collect_backend_codes() | _collect_inline_codes()
    ) - SERVER_TRANSLATED_CODES
    # Non-vacuity guard: if the source paths break again, both sets go empty
    # and the coverage assertion below passes trivially. Fail loudly instead.
    assert backend_codes, (
        "No backend error codes collected — ERRORS_FILES is mis-pathed "
        f"({[str(p) for p in ERRORS_FILES]}). This guard must not pass on "
        "an empty set."
    )
    # The inline scan must find something too, or a broken _app_modules() path
    # would silently drop the whole inline dimension of this guard.
    assert _collect_inline_codes(), (
        "No inline error codes collected — _app_modules() is mis-pathed. "
        "This guard must not pass on an empty inline set."
    )
    i18n_codes = _load_i18n_codes(lang)
    assert i18n_codes, (
        f"No i18n codes loaded for {lang!r} — I18N_LOCALES_DIR is mis-pathed "
        f"({I18N_LOCALES_DIR}). This guard must not pass on an empty set."
    )
    missing = sorted(backend_codes - i18n_codes)
    assert not missing, (
        f"{len(missing)} backend error code(s) without an entry in "
        f"src/i18n/locales/{lang}/errors.json:\n"
        + "\n".join(f"  - {c}" for c in missing)
        + "\nAdd them so users see authored, localized error text instead of "
        "the raw backend message."
    )


@pytest.mark.parametrize("lang", REQUIRED_LANGS)
def test_every_bulk_send_failure_has_i18n_entry(lang: str) -> None:
    texts = json.loads((I18N_LOCALES_DIR / lang / "job_progress.json").read_text())
    assert set(texts["reasons"]) == set(SendFailure.values)


def test_no_error_code_is_built_at_runtime() -> None:
    """A wire code put together from pieces (an f-string, ``+``, ``%`` or
    ``.format``) is invisible to the coverage test above, so its translation
    can be missing without anything failing. So is a code picked with ``or``
    or ``if``, whose literals sit one level below the keyword. A code is a
    literal, a class attribute, or a variable a code-forwarding helper hands
    on."""
    callees = _jasmin_error_callees()
    built: list[str] = []
    for path in _app_modules():
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.Call) or _call_name(node) not in callees:
                continue
            for kw in node.keywords:
                value = kw.value
                if kw.arg in _CODE_KEYWORDS and (
                    isinstance(value, (ast.JoinedStr, ast.BinOp, ast.BoolOp, ast.IfExp))
                    or (
                        isinstance(value, ast.Call)
                        and isinstance(value.func, ast.Attribute)
                        and value.func.attr == "format"
                    )
                ):
                    built.append(f"{_relative(path)}:{node.lineno}")
    assert not built, (
        "error code(s) built at runtime — write each code out as a literal, "
        "or give it an error class:\n" + "\n".join(f"  - {b}" for b in built)
    )


def test_discovery_finds_every_known_errors_module() -> None:
    """Scope guard for the guard: the scan must still reach every errors.py.

    The coverage test above can only be as wide as this discovery. When a scan
    narrows — a module moves a directory deeper, an app is renamed — the codes
    it drops stop being checked and nothing else notices.
    """
    discovered = {_relative(path) for path in ERRORS_FILES}
    missing = sorted(EXPECTED_ERRORS_MODULES - discovered)
    assert not missing, (
        f"{len(missing)} known errors.py module(s) no longer discovered:\n"
        + "\n".join(f"  - {m}" for m in missing)
        + "\nThe i18n coverage guard has stopped checking their codes. Widen "
        "the discovery, or update EXPECTED_ERRORS_MODULES if the module moved."
    )
    unlisted_exemptions = sorted(set(EXEMPT_ERRORS_MODULES) - discovered)
    assert not unlisted_exemptions, (
        "EXEMPT_ERRORS_MODULES names module(s) the scan doesn't find: "
        f"{unlisted_exemptions}. An exemption for a path that isn't discovered "
        "hides nothing and rots — drop it, or fix the path."
    )


def test_de_and_en_have_same_keys() -> None:
    """Drift guard the other direction: catch entries that exist in only one
    language so future translation work doesn't silently fall back."""
    de = _load_i18n_codes("de")
    en = _load_i18n_codes("en")
    # Non-vacuity guard: empty sets (mis-pathed locales) would make the
    # parity assertion below pass trivially.
    assert de and en, (
        "errors.json failed to load for de/en — I18N_LOCALES_DIR is mis-pathed "
        f"({I18N_LOCALES_DIR}). This parity guard must not pass on empty sets."
    )
    only_de = sorted(de - en)
    only_en = sorted(en - de)
    assert not only_de and not only_en, (
        f"errors.json key drift between de and en.\n"
        f"  only in de ({len(only_de)}): {only_de}\n"
        f"  only in en ({len(only_en)}): {only_en}"
    )
