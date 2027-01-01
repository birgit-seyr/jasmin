"""The two allowlists for HTML written into an email: what they drop, and that
every shipped email template keeps its markup under the broader one."""

from __future__ import annotations

import re

import pytest
from django.template.loader import get_template

from apps.notifications.registry import all_specs
from apps.notifications.template_renderer import render
from apps.notifications.template_spec import template_path
from apps.shared.html_sanitizer import sanitize_email_html, sanitize_rich_text

_DANGEROUS = (
    '<p onclick="alert(1)">Hallo</p>'
    '<img src="https://evil.example/x.png" onerror="alert(2)">'
    "<script>alert(3)</script>"
    '<a href="javascript:alert(4)">j</a>'
    '<a href="data:text/html,<b>x</b>">d</a>'
    '<form action="https://evil.example"><input name="iban"><p>Formular</p></form>'
    '<iframe src="https://evil.example"></iframe>'
    '<object data="x.swf"></object><embed src="x.swf">'
    "<style>p { color: red }</style>"
)


@pytest.mark.parametrize("sanitize", [sanitize_rich_text, sanitize_email_html])
def test_scripts_handlers_forms_frames_and_unsafe_links_are_dropped(sanitize):
    cleaned = sanitize(_DANGEROUS)

    for dropped in (
        "onclick",
        "onerror",
        "<img",
        "<script",
        "alert(3)",
        "javascript:",
        "data:",
        "<form",
        "<input",
        "evil.example",
        "<iframe",
        "<object",
        "<embed",
        "color: red",
    ):
        assert dropped not in cleaned
    assert "<p>Hallo</p>" in cleaned
    assert "<p>Formular</p>" in cleaned


def test_the_rich_text_keeps_only_the_editors_formatting():
    cleaned = sanitize_rich_text(
        "<h2>Bestellen</h2><table><tr><td>x</td></tr></table>"
        '<span style="color: red; position: fixed">rot</span>'
        '<a href="mailto:hof@example.org">Mail</a>'
    )

    assert cleaned == (
        "<h2>Bestellen</h2>x"
        '<span style="color:red">rot</span>'
        '<a href="mailto:hof@example.org" rel="noopener noreferrer">Mail</a>'
    )


@pytest.mark.parametrize("tag", ["strong", "em", "u", "s"])
def test_the_rich_text_keeps_the_colour_the_earlier_editor_put_on_a_format(tag):
    """Quill writes the colour of a bold, italic, underlined or struck run on
    that run's own element, where Tiptap wraps it in a ``span``."""
    cleaned = sanitize_rich_text(
        f'<p><{tag} style="color: rgb(230, 0, 0); position: fixed;">Achtung</{tag}></p>'
    )

    assert cleaned == f'<p><{tag} style="color:rgb(230, 0, 0)">Achtung</{tag}></p>'


def test_the_rich_text_keeps_the_colour_of_a_link_and_rewrites_how_it_opens():
    cleaned = sanitize_rich_text(
        '<p><a href="https://hof.example/abholung" rel="noopener noreferrer" '
        'target="_blank" style="background-color: rgb(255, 255, 0);">Abholung</a></p>'
    )

    assert cleaned == (
        '<p><a href="https://hof.example/abholung" '
        'style="background-color:rgb(255, 255, 0)" '
        'rel="noopener noreferrer">Abholung</a></p>'
    )


def test_the_rich_text_keeps_a_lists_start_and_the_earlier_editors_list_marks():
    html = (
        '<ol start="3"><li data-list="bullet" class="ql-indent-1">Punkt</li>'
        '<li data-list="ordered">Nummer</li></ol>'
    )

    assert sanitize_rich_text(html) == html


def test_the_rich_text_drops_any_other_class_or_data_attribute():
    cleaned = sanitize_rich_text(
        '<ol><li class="ql-indent-1 sticky" data-list="bullet" data-id="7">x</li></ol>'
        '<p class="ql-indent-1">y</p>'
    )

    assert cleaned == (
        '<ol><li class="ql-indent-1" data-list="bullet">x</li></ol><p>y</p>'
    )


def test_cleaning_a_cleaned_rich_text_changes_nothing():
    cleaned = sanitize_rich_text(_DANGEROUS + "<p>Tom &amp; Jerry &lt;3</p>")

    assert sanitize_rich_text(cleaned) == cleaned


@pytest.mark.parametrize(
    "text",
    [
        "Obst & Gemüse",
        "Für > 3 Personen",
        "Obst\xa0und Gemüse",
        "Obst &amp; Gemüse & Brot",
        "&lt;script&gt;alert(1)&lt;/script&gt; & mehr",
    ],
)
def test_a_plain_text_stays_as_sent(text):
    assert sanitize_rich_text(text) == text


@pytest.mark.parametrize(
    ("text", "cleaned"),
    [
        (
            "<p>Obst & Gemüse</p><script>alert(1)</script>",
            "<p>Obst &amp; Gemüse</p>",
        ),
        ("Obst & Gemüse, < 3 kg", "Obst &amp; Gemüse, &lt; 3 kg"),
    ],
)
def test_a_text_with_an_opening_bracket_is_cleaned(text, cleaned):
    assert sanitize_rich_text(text) == cleaned


@pytest.mark.parametrize("sanitize", [sanitize_rich_text, sanitize_email_html])
@pytest.mark.parametrize("href", ["tel:+49301234567", "sms:+49301234567"])
def test_a_phone_link_is_kept(sanitize, href):
    cleaned = sanitize(f'<a href="{href}">Anrufen</a>')

    assert cleaned == f'<a href="{href}" rel="noopener noreferrer">Anrufen</a>'


def test_an_email_keeps_its_table_layout_and_styles():
    html = (
        '<table width="100%" cellpadding="4" cellspacing="0" border="1" '
        'style="border-collapse: collapse;"><tbody><tr bgcolor="#f5f5f5">'
        '<td colspan="2" align="right" style="padding: 8px;">1,20 €</td>'
        "</tr></tbody></table><hr><div><b>fett</b> <i>kursiv</i></div>"
    )

    assert sanitize_email_html(html) == html


def test_an_email_drops_a_documents_head():
    html = "<html><head><title>Titel</title></head><body><p>Text</p></body></html>"

    assert sanitize_email_html(html) == "<p>Text</p>"


@pytest.mark.parametrize(
    "style",
    [
        "width: expression(alert(1))",
        "background: url(javascript:alert(1))",
        "background-image: url(https://tracker.example/pixel.gif)",
        "behavior: url(x.htc)",
    ],
)
def test_an_unsafe_inline_style_is_dropped(style):
    cleaned = sanitize_email_html(f'<p style="{style}">Text</p>')

    assert cleaned == "<p>Text</p>"


_BODY = re.compile(r"<body[^>]*>(.*)</body>", re.DOTALL)


def _normalised(html: str) -> str:
    """Without what the sanitiser adds or spells differently: the link ``rel``,
    ``<br>`` for ``<br />`` and the layout whitespace."""
    html = html.replace("<br />", "<br>").replace(' rel="noopener noreferrer"', "")
    return " ".join(html.split())


def _shipped_bodies():
    for spec in all_specs():
        for stem in filter(None, (spec.default_template, spec.hosted_template)):
            for language in ("de", "en"):
                yield pytest.param(spec, stem, language, id=f"{stem}.{language}")


@pytest.mark.parametrize(("spec", "stem", "language"), _shipped_bodies())
def test_a_shipped_template_keeps_its_markup(spec, stem, language):
    """A tenant's own template starts from the shipped one, rendered as an own
    template is: placeholders filled from the sample, then sanitised."""
    source = get_template(template_path(stem, language, "html")).template.source
    rendered = render(_BODY.search(source).group(1), spec.sample)

    assert _normalised(sanitize_email_html(rendered)) == _normalised(rendered)
