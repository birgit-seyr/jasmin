"""What an email template spec is: its shape, the languages templates ship
in, and the categories the admin UI groups them by. The specs themselves are
in ``apps.notifications.registry``."""

from __future__ import annotations

from dataclasses import dataclass, field

from apps.shared.languages import DEFAULT_LANGUAGE_CODE, SUPPORTED_LANGUAGE_CODES

# Languages we ship templates for. The first one is the fallback when a
# requested language has no on-disk file or DB override. Derived from the
# single source in apps/shared/languages.py so this and the accounts
# user_language choices can't drift.
SUPPORTED_LANGUAGES: tuple[str, ...] = SUPPORTED_LANGUAGE_CODES
DEFAULT_LANGUAGE: str = DEFAULT_LANGUAGE_CODE


def normalize_language(raw: str | None) -> str | None:
    """Map a free-form language value to one of SUPPORTED_LANGUAGES.

    Accepts ``de``, ``de-DE``, ``de_DE``, ``deutsch``, ``german``, ``en``,
    ``en-US``, ``english``, etc. Returns ``None`` if no supported match — so
    callers can fall through to a tenant/default language rather than silently
    mis-resolving a template against an unsupported code.

    Lives here (beside SUPPORTED_LANGUAGES) so the shared EmailService and the
    notifications viewsets share ONE normalizer instead of two parallel ones.
    """
    if not raw:
        return None
    val = str(raw).strip().lower().replace("_", "-")
    if not val:
        return None
    aliases = {
        "de": "de",
        "deu": "de",
        "ger": "de",
        "deutsch": "de",
        "german": "de",
        "en": "en",
        "eng": "en",
        "english": "en",
        "englisch": "en",
    }
    if val in aliases and aliases[val] in SUPPORTED_LANGUAGES:
        return aliases[val]
    head = val.split("-", 1)[0]
    if head in aliases and aliases[head] in SUPPORTED_LANGUAGES:
        return aliases[head]
    if head in SUPPORTED_LANGUAGES:
        return head
    return None


def template_path(stem: str, language: str, ext: str) -> str:
    """Build a per-language template path: ``<stem>.<lang>.<ext>``."""
    return f"{stem}.{language}.{ext}"


@dataclass(frozen=True)
class EmailVariable:
    """A placeholder available inside an email template.

    name        Dotted path used in the template, e.g. ``user.first_name``.
                Inserted into the body as ``{{ user.first_name }}``.
    label       Short, human-friendly name shown as a chip in the editor.
                Speaks the user's language ("Vorname Mitglied" not
                "user.first_name").
    description Longer explanation shown in the chip's tooltip.
    """

    name: str
    label: str
    description: str = ""


@dataclass(frozen=True)
class EmailTemplateSpec:
    slug: str
    label: str
    description: str
    # Stem of the on-disk default template (NO extension, NO language
    # suffix). The renderer appends ``.<lang>.html`` / ``.<lang>.txt``.
    # Example: ``accounts/emails/invitation``.
    default_template: str
    # ``default_subject`` is the German (source-of-truth) subject; the bodies are
    # per-language files, so ``default_subject_en`` supplies the English subject
    # (else an English send gets an English body under a German subject).
    # _resolve_template picks by send language.
    default_subject: str
    default_subject_en: str | None = None
    # Grouping shown in the admin UI. One of CATEGORY_ORDER below.
    category: str = "users"
    variables: list[EmailVariable] = field(default_factory=list)
    sample: dict[str, object] = field(default_factory=dict)
    # Stem used instead of ``default_template`` inside a host application,
    # where no tenant edits templates (``has_email_records``). Its context may
    # hold more than ``variables``, which are what the editor offers.
    hosted_template: str = ""


# Display order for the admin UI. Templates are grouped and sorted by
# this order; within a group they keep their order in ``REGISTRY``.
CATEGORY_ORDER: tuple[str, ...] = ("members", "resellers", "users", "office")
