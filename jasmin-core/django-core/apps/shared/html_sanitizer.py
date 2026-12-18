"""Sanitisers for HTML the office or a tenant admin writes into an email.

Two allowlists. ``sanitize_rich_text`` keeps what the settings' rich-text
editor (``RichTextEditorModal``) produces: headings, bold, italic, underline,
strike, lists, text and background colour and links. ``sanitize_email_html``
keeps what the shipped email templates use as well, tables and inline styles
among it, for a tenant's own email template. Both drop scripts, event
handlers, forms, frames and embedded objects, and keep links to ``http``,
``https``, ``mailto``, ``tel`` and ``sms`` only (the schemes the editor's link
format accepts), opening without a referrer.
"""

from __future__ import annotations

import nh3

_URL_SCHEMES = {"http", "https", "mailto", "tel", "sms"}

_RICH_TEXT_CLEANER = nh3.Cleaner(
    tags={
        "p",
        "br",
        "h1",
        "h2",
        "h3",
        "strong",
        "em",
        "u",
        "s",
        "ol",
        "ul",
        "li",
        "a",
        "span",
    },
    attributes={"a": {"href"}, "span": {"style"}},
    filter_style_properties={"color", "background-color"},
    url_schemes=_URL_SCHEMES,
)

# A style value no email layout needs and some clients act on: old Internet
# Explorer and Outlook run ``expression()`` and ``behavior``, and ``url()``
# loads a resource.
_UNSAFE_STYLE_PARTS = ("expression(", "url(", "javascript:", "behavior", "@import")


def _drop_unsafe_style(_tag: str, attribute: str, value: str) -> str | None:
    if attribute == "style" and any(
        part in value.lower() for part in _UNSAFE_STYLE_PARTS
    ):
        return None
    return value


_TABLE_LAYOUT = {"align", "width", "border", "bgcolor"}

_EMAIL_HTML_CLEANER = nh3.Cleaner(
    tags={
        "p",
        "br",
        "hr",
        "div",
        "span",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "strong",
        "em",
        "b",
        "i",
        "u",
        "s",
        "ol",
        "ul",
        "li",
        "a",
        "table",
        "thead",
        "tbody",
        "tr",
        "th",
        "td",
    },
    clean_content_tags={"script", "style", "title"},
    attributes={
        "*": {"style", "align"},
        "a": {"href"},
        "table": {*_TABLE_LAYOUT, "cellpadding", "cellspacing"},
        "tr": _TABLE_LAYOUT,
        "th": {*_TABLE_LAYOUT, "colspan", "rowspan"},
        "td": {*_TABLE_LAYOUT, "colspan", "rowspan"},
    },
    attribute_filter=_drop_unsafe_style,
    url_schemes=_URL_SCHEMES,
)


def sanitize_rich_text(html: str) -> str:
    """``html`` with only the markup the settings' rich-text editor produces."""
    return _RICH_TEXT_CLEANER.clean(html)


def sanitize_email_html(html: str) -> str:
    """``html`` with only the markup an email template may hold."""
    return _EMAIL_HTML_CLEANER.clean(html)
