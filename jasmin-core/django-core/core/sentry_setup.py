"""Sentry/GlitchTip initialisation, called from settings when a DSN is set."""

from __future__ import annotations

import logging
import os

import sentry_sdk
from sentry_sdk.integrations.django import DjangoIntegration
from sentry_sdk.integrations.huey import HueyIntegration
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.integrations.redis import RedisIntegration

from core.sentry_scrub import (
    before_breadcrumb,
    before_send,
    before_send_transaction,
)


def init_sentry(dsn: str, *, debug: bool) -> None:
    sentry_sdk.init(
        dsn=dsn,
        integrations=[
            DjangoIntegration(),
            # INFO and WARNING log lines become Sentry breadcrumbs; ERROR
            # and above become Sentry events. Keeps the noise floor
            # honest without flooding the project.
            LoggingIntegration(level=logging.INFO, event_level=logging.ERROR),
            # Surface Huey periodic-task crashes as Sentry events with
            # task name + args + traceback (the LoggingIntegration alone
            # would catch the bare exception line but lose the context).
            HueyIntegration(),
        ],
        # The SDK switches this one on by itself. It writes every cache key into
        # the breadcrumbs, and the keys of the throttles and of the email
        # verification hold IP and email addresses.
        disabled_integrations=[RedisIntegration],
        # ``traces_sample_rate`` stays unset, which turns performance samples
        # off: their spans name outgoing URLs and cache keys, and no hook scrubs
        # them. A rate of 0 would not do, as a request's own ``sentry-trace``
        # header then decides.
        # No outgoing request carries ``sentry-trace`` or ``baggage`` (the DSN's
        # public key, environment, release): the backend calls no service that
        # traces, only third parties such as the HR system.
        trace_propagation_targets=[],
        # GDPR: never auto-attach user.email / IP. If you ever decide
        # to attach them deliberately, do it per-event with
        # ``sentry_sdk.set_user(...)`` after consent gating.
        send_default_pii=False,
        # The Django integration attaches request bodies whatever
        # send_default_pii says, so a 500 on a member form would ship the
        # email address and IBAN typed into it.
        max_request_body_size="never",
        # Frame locals hold the request (its path can carry a mailed link's
        # token), model instances and form data, which no hook can scrub
        # reliably. Passing ``data_collection`` would bring them back: its
        # ``stack_frame_variables`` (default on) then takes over from this.
        include_local_variables=False,
        # send_default_pii=False does not cover PII the app put into a log
        # message or an exception; these hooks scrub email/IP/IBAN substrings
        # and mailed-link tokens.
        before_breadcrumb=before_breadcrumb,
        before_send=before_send,
        before_send_transaction=before_send_transaction,
        environment="development" if debug else "production",
        # The release deploy.sh baked into the image (<UTC time>-<git hash>),
        # which groups the errors by deploy. Unset outside a deploy.
        release=os.environ.get("JASMIN_RELEASE", "").strip() or None,
    )
