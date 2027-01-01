"""Sanitisers for HTML the office or a tenant admin writes: the texts a page
shows to members, and the ones that go into an email.

Two allowlists. ``sanitize_rich_text`` keeps what the rich-text editor
(``RichTextEditor``) produces: headings, bold, italic, underline, strike,
lists, text and background colour and links. ``sanitize_email_html`` keeps
what the shipped email templates use as well, tables and inline styles among
it, for a tenant's own email template. Both drop scripts, event handlers,
forms, frames and embedded objects, and keep links to ``http``, ``https``,
``mailto``, ``tel`` and ``sms`` only (the schemes the editor's link format
accepts), opening without a referrer.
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
    # ``start`` is the number a list begins with. ``data-list`` and the indent
    # class are how texts written with Quill, the earlier editor, mark a list
    # item's kind and depth; the pages and PDFs that show stored text read them.
    # A colour sits on a ``span``, and in a Quill text on the bold, italic,
    # underlined, struck or linked run itself.
    attributes={
        "a": {"href", "style"},
        "span": {"style"},
        "strong": {"style"},
        "em": {"style"},
        "u": {"style"},
        "s": {"style"},
        "ol": {"start"},
        "li": {"data-list"},
    },
    allowed_classes={"li": {f"ql-indent-{depth}" for depth in range(1, 9)}},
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
    """``html`` with only the markup the rich-text editor produces.

    Without a ``<`` there is no markup, and the text stays as it is: the cleaner
    would respell its ``&`` as ``&amp;``, and a host application finds the share
    sizes it synced by their exact description.
    """
    if "<" not in html:
        return html
    return _RICH_TEXT_CLEANER.clean(html)


def sanitize_email_html(html: str) -> str:
    """``html`` with only the markup an email template may hold."""
    return _EMAIL_HTML_CLEANER.clean(html)
