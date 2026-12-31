"""The Sentry/GlitchTip hooks scrub email/IP/IBAN substrings from breadcrumbs,
the event's log entry and its exception values, and request bodies are never
attached, so app-authored PII doesn't accumulate in the monitoring store
(beyond the reach of the Art. 17 erasure pipeline). The token of a mailed link
goes from those texts, from breadcrumb data and ``extra``, and from the
request's URL and header values on error events and transactions, for every URL
that takes one; the query string goes whole and frame locals are never sent."""

from __future__ import annotations

import logging
import sys

import pytest
from django.conf import settings
from django.db import IntegrityError
from django.urls import get_resolver

from core.sentry_scrub import (
    RowValueFormatter,
    before_breadcrumb,
    before_send,
    before_send_transaction,
    scrub_pii,
    scrub_secret_paths,
)

# The URL parameters reviewed as no secret; any other one must be scrubbed.
NON_SECRET_PARAMS = {
    "pk",
    "format",
    "slug",
    "path",
    "composite_id",
    "request_id",
    "user_id",
    "member_id",
    "reseller_id",
}

# A constant, because a traceback prints the source line that raises.
NAME_VIOLATION = (
    'violates unique constraint "member_name_uniq"\n'
    "DETAIL:  Key (last_name)=(Lovelace) already exists.\n"
)


def _url_formats(resolver, prefix=""):
    """Every URL the resolver reverses, as a format string and its params."""
    for key in list(resolver.reverse_dict):
        for possibilities, *_ in resolver.reverse_dict.getlist(key):
            for url_format, params in possibilities:
                yield prefix + url_format, params
    for namespace_prefix, namespaced in resolver.namespace_dict.values():
        yield from _url_formats(namespaced, prefix + namespace_prefix)


class TestScrubPii:
    def test_scrubs_email(self):
        assert (
            scrub_pii("2fa.verified user=alice@example.com method=totp")
            == "2fa.verified user=<email> method=totp"
        )

    def test_scrubs_ipv4(self):
        assert scrub_pii("logout.success ip=203.0.113.42") == "logout.success ip=<ip>"

    @pytest.mark.parametrize(
        "address",
        [
            "2a02:8109:9c00::1",
            "2a02:8109:9c00:1::",
            "2001:db8:1:2:3:4:5:6",
            "::ffff:203.0.113.42",
        ],
    )
    def test_scrubs_ipv6(self, address):
        assert address not in scrub_pii(f"login.success ip={address} ok")
        assert "<ip> ok" in scrub_pii(f"login.success ip={address} ok")
        assert scrub_pii(f"{address}: refused").endswith("<ip>: refused")

    @pytest.mark.parametrize("address", ["203.0.113.7", "2a02:8109:9c00:1::"])
    @pytest.mark.parametrize("prefix", [":1:throttle_login_", "throttle:"])
    def test_scrubs_an_address_inside_a_cache_key(self, prefix, address):
        assert scrub_pii(f"GET '{prefix}{address}'") == f"GET '{prefix}<ip>'"

    @pytest.mark.parametrize("text", ["at 12:30:45", "mac 00:1a:2b:3c:4d:5e"])
    def test_leaves_a_time_and_a_mac_address_alone(self, text):
        assert scrub_pii(text) == text

    def test_scrubs_both(self):
        assert scrub_pii("u=bob@x.co ip=10.0.0.1") == "u=<email> ip=<ip>"

    def test_non_string_passthrough(self):
        assert scrub_pii(None) is None
        assert scrub_pii(42) == 42

    def test_no_pii_unchanged(self):
        assert (
            scrub_pii("password_reset.request unknown")
            == "password_reset.request unknown"
        )

    @pytest.mark.parametrize(
        "detail",
        [
            "Key (last_name)=(Lovelace) already exists.",
            "Key (member_id)=(Ada Lovelace) is not present in table "
            '"commissioning_member".',
            "Failing row contains (m1, Ada, Lovelace, Hauptstr. 5, null).",
        ],
    )
    def test_scrubs_the_row_values_of_a_database_error(self, detail):
        """Postgres quotes the offending row after the constraint's name, and a
        name or an address has no shape the other patterns catch."""
        violation = 'violates unique constraint "member_name_uniq"'

        scrubbed = scrub_pii(f"{violation}\nDETAIL:  {detail}")

        assert scrubbed == f"{violation}\nDETAIL:  <row values>"

    def test_leaves_a_detail_without_row_values_alone(self):
        text = (
            "numeric field overflow\nDETAIL:  A field with precision 10, scale 2 "
            "must round to an absolute value less than 10^8."
        )

        assert scrub_pii(text) == text


class TestRowValueFormatter:
    def test_a_traceback_keeps_everything_but_the_row_values(self):
        try:
            try:
                raise ValueError(NAME_VIOLATION)
            except ValueError as error:
                raise IntegrityError(NAME_VIOLATION) from error
        except IntegrityError as error:
            record = logging.LogRecord(
                "jasmin.errors",
                logging.ERROR,
                __file__,
                1,
                "Unhandled exception: %s",
                (error,),
                sys.exc_info(),
            )

        text = RowValueFormatter("{message}", style="{").format(record)

        assert "Lovelace" not in text
        # In the message, in the driver's error and in Django's.
        assert text.count("DETAIL:  <row values>") == 3
        assert "member_name_uniq" in text
        assert "The above exception was the direct cause" in text
        assert text.count("Traceback (most recent call last):") == 2

    def test_every_log_formatter_leaves_the_row_values_out(self):
        assert {
            formatter.get("class")
            for formatter in settings.LOGGING["formatters"].values()
        } == {"core.sentry_scrub.RowValueFormatter"}


class TestBeforeBreadcrumb:
    def test_scrubs_breadcrumb_message(self):
        crumb = {"message": "login user=alice@example.com from 198.51.100.7"}
        assert before_breadcrumb(crumb, None)["message"] == (
            "login user=<email> from <ip>"
        )

    def test_no_message_key_passthrough(self):
        assert before_breadcrumb({"category": "x"}, None) == {"category": "x"}


class TestBeforeSend:
    def test_scrubs_logentry_and_breadcrumbs(self):
        event = {
            "logentry": {"message": "boom for carol@example.org"},
            "breadcrumbs": {"values": [{"message": "seen dave@example.net"}]},
        }
        out = before_send(event, None)
        assert out["logentry"]["message"] == "boom for <email>"
        assert out["breadcrumbs"]["values"][0]["message"] == "seen <email>"

    def test_breadcrumbs_as_bare_list(self):
        event = {"breadcrumbs": [{"message": "from ip 172.16.0.9"}]}
        assert before_send(event, None)["breadcrumbs"][0]["message"] == "from ip <ip>"

    def test_empty_event_passthrough(self):
        assert before_send({}, None) == {}

    def test_drops_the_origin_secret_header(self):
        event = {
            "request": {
                "headers": {
                    "x-origin-secret": "the-secret",
                    "X-Origin-Secret": "the-secret",
                    "Host": "farm.example.org",
                }
            }
        }
        assert before_send(event, None)["request"]["headers"] == {
            "Host": "farm.example.org"
        }

    def test_request_without_headers_passthrough(self):
        for event in [{"request": "not a dict"}, {"request": {"headers": ["x"]}}]:
            assert before_send(event, None) is event


class TestScrubIban:
    def test_scrubs_compact_iban(self):
        assert scrub_pii("iban=DE89370400440532013000 ok") == "iban=<iban> ok"

    def test_scrubs_spaced_iban(self):
        assert scrub_pii("iban DE89 3704 0044 0532 0130 00.") == "iban <iban>."

    def test_leaves_a_record_id_alone(self):
        assert scrub_pii("member=AB12cdEFgh34") == "member=AB12cdEFgh34"


class TestBeforeSendFormattedParamsAndExceptions:
    def test_scrubs_formatted_message(self):
        event = {
            "logentry": {
                "message": "tenant.create_failed ip=%s user=%s iban=%s",
                "formatted": (
                    "tenant.create_failed ip=203.0.113.42 user=eve@example.com "
                    "iban=DE89370400440532013000"
                ),
            }
        }
        out = before_send(event, None)
        assert out["logentry"]["formatted"] == (
            "tenant.create_failed ip=<ip> user=<email> iban=<iban>"
        )

    def test_scrubs_every_string_param(self):
        event = {
            "logentry": {
                "message": "%s %s %s %s",
                "params": [
                    "203.0.113.42",
                    "eve@example.com",
                    "DE89370400440532013000",
                    7,
                ],
            }
        }
        out = before_send(event, None)
        assert out["logentry"]["params"] == ["<ip>", "<email>", "<iban>", 7]

    def test_scrubs_named_params(self):
        event = {"logentry": {"params": {"who": "eve@example.com", "n": 3}}}
        out = before_send(event, None)
        assert out["logentry"]["params"] == {"who": "<email>", "n": 3}

    def test_scrubs_exception_values(self):
        event = {
            "exception": {
                "values": [
                    {"type": "ValueError", "value": "bad iban DE89370400440532013000"},
                    {"type": "KeyError", "value": "eve@example.com from 10.0.0.1"},
                ]
            }
        }
        out = before_send(event, None)
        values = out["exception"]["values"]
        assert values[0]["value"] == "bad iban <iban>"
        assert values[1]["value"] == "<email> from <ip>"
        assert values[0]["type"] == "ValueError"

    def test_survives_unexpected_shapes(self):
        odd_events = [
            {"logentry": "not a dict"},
            {"logentry": {"params": "a string", "formatted": None}},
            {"logentry": {"params": None}},
            {"exception": "not a dict"},
            {"exception": {"values": None}},
            {"exception": {"values": ["not a dict", {"value": None}, {}]}},
            {"exception": [{"value": "eve@example.com"}]},
            {"breadcrumbs": "not a list"},
            {"breadcrumbs": [{"data": "not a dict"}]},
            {"extra": "not a dict"},
        ]
        for event in odd_events:
            assert before_send(event, None) is event


class TestInitSentry:
    def test_never_attaches_request_bodies(self, monkeypatch):
        from core import sentry_setup

        captured: dict = {}
        monkeypatch.setattr(
            sentry_setup.sentry_sdk, "init", lambda **kwargs: captured.update(kwargs)
        )
        sentry_setup.init_sentry("https://key@example.invalid/1", debug=False)

        assert captured["max_request_body_size"] == "never"
        assert captured["send_default_pii"] is False
        assert captured["before_send"] is before_send
        assert captured["before_breadcrumb"] is before_breadcrumb
        assert captured["before_send_transaction"] is before_send_transaction
        assert captured["include_local_variables"] is False
        assert captured["trace_propagation_targets"] == []
        assert captured["environment"] == "production"

    def test_sends_no_performance_samples_and_no_cache_keys(self, monkeypatch):
        """A sample rate of 0 would leave the choice to a request's own
        ``sentry-trace`` header, so no rate is given at all."""
        from sentry_sdk.integrations.redis import RedisIntegration

        from core import sentry_setup

        captured: dict = {}
        monkeypatch.setattr(
            sentry_setup.sentry_sdk, "init", lambda **kwargs: captured.update(kwargs)
        )
        sentry_setup.init_sentry("https://key@example.invalid/1", debug=False)

        assert "traces_sample_rate" not in captured
        assert "traces_sampler" not in captured
        assert captured["disabled_integrations"] == [RedisIntegration]

    @pytest.mark.parametrize(
        ("value", "release"),
        [
            ("20261218-120000-a1b2c3d", "20261218-120000-a1b2c3d"),
            ("", None),
            (None, None),
        ],
    )
    def test_reports_the_release_the_image_was_built_as(
        self, monkeypatch, value, release
    ):
        from core import sentry_setup

        if value is None:
            monkeypatch.delenv("JASMIN_RELEASE", raising=False)
        else:
            monkeypatch.setenv("JASMIN_RELEASE", value)
        captured: dict = {}
        monkeypatch.setattr(
            sentry_setup.sentry_sdk, "init", lambda **kwargs: captured.update(kwargs)
        )
        sentry_setup.init_sentry("https://key@example.invalid/1", debug=False)

        assert captured["release"] == release


class TestScrubSecretPaths:
    @pytest.mark.parametrize(
        ("url", "scrubbed"),
        [
            ("/api/auth/invitations/tok3n/", "/api/auth/invitations/<token>/"),
            (
                "/api/commissioning/waiting_list_offers/tok3n/accept/",
                "/api/commissioning/waiting_list_offers/<token>/accept/",
            ),
            (
                "/api/gdpr/confirm-deletion/tok3n/",
                "/api/gdpr/confirm-deletion/<token>/",
            ),
            ("/waiting-list-offer/tok3n", "/waiting-list-offer/<token>"),
            (
                "http://uptime-kuma:3001/api/push/tok3n?status=up",
                "http://uptime-kuma:3001/api/push/<token>?status=up",
            ),
            (
                "https://farm.example.org/set-password/tok3n",
                "https://farm.example.org/set-password/<token>",
            ),
            (
                "https://farm.example.org/reset-password/MQ/tok3n",
                "https://farm.example.org/reset-password/<token>",
            ),
        ],
    )
    def test_blanks_the_token(self, url, scrubbed):
        assert scrub_secret_paths(url) == scrubbed

    def test_leaves_other_urls_alone(self):
        for url in [
            "/api/commissioning/resellers/ReSeLlEr0001/",
            "https://farm.example.org/login",
            None,
        ]:
            assert scrub_secret_paths(url) == url

    def test_leaves_the_invitation_accept_path_alone(self):
        assert (
            scrub_secret_paths("/api/auth/invitations/accept/")
            == "/api/auth/invitations/accept/"
        )

    def test_before_send_scrubs_the_request_and_the_log_line(self):
        event = {
            "transaction": "/api/gdpr/confirm-deletion/tok3n",
            "request": {
                "url": "https://farm.example.org/api/auth/invitations/tok3n/",
                "query_string": "st=signed-media-token",
                "headers": {
                    "Referer": "https://farm.example.org/waiting-list-offer/tok3n",
                    "User-Agent": "Firefox",
                },
            },
            "logentry": {
                "message": "Unhandled exception in %s: %s",
                "params": ["/api/auth/invitations/tok3n/", "boom"],
            },
        }
        out = before_send(event, None)
        assert out["transaction"] == "/api/gdpr/confirm-deletion/<token>"
        assert out["request"] == {
            "url": "https://farm.example.org/api/auth/invitations/<token>/",
            "headers": {
                "Referer": "https://farm.example.org/waiting-list-offer/<token>",
                "User-Agent": "Firefox",
            },
        }
        assert out["logentry"]["params"] == ["/api/auth/invitations/<token>/", "boom"]

    def test_before_send_scrubs_extra_and_breadcrumb_data(self):
        # Serialized, as before_send gets them: a logged request is its repr.
        event = {
            "extra": {
                "status_code": 400,
                "request": "<WSGIRequest: GET '/api/gdpr/confirm-deletion/tok3n/'>",
                "who": ["eve@example.org"],
            },
            "breadcrumbs": {
                "values": [
                    {"data": {"url": "/api/commissioning/waiting_list_offers/tok3n/"}}
                ]
            },
        }
        out = before_send(event, None)
        assert out["extra"] == {
            "status_code": 400,
            "request": "<WSGIRequest: GET '/api/gdpr/confirm-deletion/<token>/'>",
            "who": ["<email>"],
        }
        assert out["breadcrumbs"]["values"][0]["data"] == {
            "url": "/api/commissioning/waiting_list_offers/<token>/"
        }

    def test_before_send_transaction_scrubs_the_request_and_the_name(self):
        event = {
            "transaction": "/api/commissioning/waiting_list_offers/tok3n/",
            "request": {
                "url": "https://farm.example.org/api/auth/invitations/tok3n/",
                "query_string": "st=signed-media-token",
                "headers": {"Referer": "https://farm.example.org/set-password/tok3n"},
            },
        }
        out = before_send_transaction(event, None)
        assert out == {
            "transaction": "/api/commissioning/waiting_list_offers/<token>/",
            "request": {
                "url": "https://farm.example.org/api/auth/invitations/<token>/",
                "headers": {"Referer": "https://farm.example.org/set-password/<token>"},
            },
        }

    def test_keeps_a_route_pattern_name(self):
        event = {"transaction": "/api/auth/invitations/{token}/"}
        assert before_send_transaction(event, None)["transaction"] == (
            "/api/auth/invitations/{token}/"
        )

    def test_before_send_transaction_survives_unexpected_shapes(self):
        for event in [{}, {"request": "not a dict"}, {"transaction": None}]:
            assert before_send_transaction(event, None) is event

    @pytest.mark.parametrize("urlconf", ["config.tenant_urls", "config.public_urls"])
    def test_covers_every_url_that_takes_a_secret(self, urlconf):
        for url_format, params in _url_formats(get_resolver(urlconf)):
            secret_params = set(params) - NON_SECRET_PARAMS
            if not secret_params:
                continue
            url = "/" + url_format.lstrip("^") % {
                param: "s3cret" if param in secret_params else "1" for param in params
            }
            assert "s3cret" not in scrub_secret_paths(url), url_format
