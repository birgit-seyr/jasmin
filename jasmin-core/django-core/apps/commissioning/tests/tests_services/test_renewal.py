"""Auto-renewal service — apps/commissioning/services/renewal.py.

A confirmed, non-trial subscription whose cancellation deadline has lapsed (and
that hasn't been renewed) gets an UNCONFIRMED draft renewal for the immediately
following term: same member / quantity / cycle / station-day, re-resolved price,
the same-size successor variation if its own has ended. A failure creates no
draft (the source stays renewable), is counted, and never aborts the run.
"""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest
import time_machine
from auditlog.models import LogEntry
from django.db.models import F
from django.utils import timezone

from apps.commissioning.errors import (
    SubscriptionTermAlreadyRenewed,
    SubscriptionTermPredecessorAmbiguous,
    TimeBoundInvalidRange,
)
from apps.commissioning.models import (
    CapacityReservation,
    Member,
    ShareDelivery,
    Subscription,
)
from apps.commissioning.services.member_cancellation import (
    cancel_member_with_coop_shares,
)
from apps.commissioning.services.renewal import (
    create_renewal_draft,
    resolve_variation_for_term,
    run_renewals,
    term_predecessor,
)
from apps.commissioning.services.share_demand_service import ShareDemandService
from apps.commissioning.services.subscription_service import SubscriptionService
from apps.commissioning.services.variation_capacity_service import (
    VariationCapacityService,
)
from apps.commissioning.tests.factories import (
    DeliveryStationDayFactory,
    JasminUserFactory,
    MemberFactory,
    ShareTypeFactory,
    ShareTypeVariationFactory,
    ShareTypeVariationGrossPriceFactory,
    SubscriptionFactory,
)
from apps.payments.models import ChargeSchedule
from apps.shared.tenants.models import TenantSettings

_VALID_FROM = datetime.date(2026, 1, 5)  # Monday
_VALID_UNTIL = datetime.date(2026, 12, 27)  # Sunday — inside the renewal window
_TODAY = datetime.date(2026, 11, 30)  # within 6 weeks before _VALID_UNTIL
_MIN_WEEKS = 6


def _renewable_sub(**kwargs) -> Subscription:
    defaults = dict(
        admin_confirmed=True,
        is_trial=False,
        valid_from=_VALID_FROM,
        valid_until=_VALID_UNTIL,
        # A real subscription carries a price; without one the renewal
        # refuses (a None price would materialise a €0 term). Tests
        # exercising the None-price refusal override this explicitly.
        price_per_delivery=Decimal("10.00"),
    )
    defaults.update(kwargs)
    subscription = SubscriptionFactory(**defaults)
    # Real data always carries a reference price window (the API refuses
    # subscription creation without an active price), and the renewal price
    # ONLY resolves from windows — never from the predecessor's stored
    # (possibly solidarity/custom) figure. Seed one for the factory-made
    # variation; tests that pass their own variation manage windows themselves.
    if "share_type_variation" not in kwargs:
        ShareTypeVariationGrossPriceFactory(
            share_type_variation=subscription.share_type_variation,
            valid_from=_VALID_FROM,
            price_per_delivery=Decimal("10.00"),
        )
    return subscription


def _make_settings(tenant, **kwargs) -> TenantSettings:
    """Materialise a current TenantSettings row (overrides via kwargs)."""
    return TenantSettings.objects.create(
        tenant=tenant,
        valid_from=timezone.now() - datetime.timedelta(seconds=1),
        **kwargs,
    )


@pytest.mark.django_db
class TestRenewalTermAnchoring:
    """The renewal RE-ANCHORS its term end to the tenant's configured ISO week
    (so the yearly restart week doesn't drift across 52-/53-week ISO years),
    falling back to the predecessor's term length only when neither end rule is
    configured."""

    def test_reanchors_to_iso_week_for_end_after_one_year(self, tenant):
        _make_settings(
            tenant,
            subscriptions_end_after_one_year=True,
            subscriptions_end_at_end_of_season=False,
        )
        sub = _renewable_sub(
            valid_from=datetime.date(2026, 1, 5),  # Monday
            valid_until=datetime.date(2026, 6, 21),  # Sunday
        )
        renewal = create_renewal_draft(sub)
        # new_valid_from = 2026-06-22 (Monday, ISO 2026-W26); the anchored end is
        # the day before Monday of W26 2027 = 2027-06-27 — NOT the raw
        # +term_length, and the term after it restarts on ISO week 26 again.
        assert renewal.valid_from == datetime.date(2026, 6, 22)
        assert renewal.valid_until == datetime.date(2027, 6, 27)
        next_start = renewal.valid_until + datetime.timedelta(days=1)
        assert next_start.isocalendar()[1] == 26

    def test_a_late_joiner_renews_on_the_season_monday(self, tenant):
        _make_settings(
            tenant,
            subscriptions_end_after_one_year=False,
            subscriptions_end_at_end_of_season=True,
            season_start_week=26,
        )
        # Joined in ISO 2026-W10, before the season week 26: the term ends the
        # day before W26, so the renewal starts on the season Monday and ends
        # the day before W26 2027.
        sub = _renewable_sub(
            valid_from=datetime.date(2026, 3, 2),
            valid_until=datetime.date(2026, 6, 21),
        )
        renewal = create_renewal_draft(sub)
        assert renewal.valid_from == datetime.date(2026, 6, 22)
        assert renewal.valid_until == datetime.date(2027, 6, 27)

    def test_preserves_term_length_when_neither_mode_configured(self, tenant):
        _make_settings(
            tenant,
            subscriptions_end_after_one_year=False,
            subscriptions_end_at_end_of_season=False,
        )
        sub = _renewable_sub()
        renewal = create_renewal_draft(sub)
        # Backward-compatible fallback: keep the predecessor's exact term length.
        assert renewal.valid_until == renewal.valid_from + (
            sub.valid_until - sub.valid_from
        )


@pytest.mark.django_db
class TestRunRenewals:
    def test_a_station_move_saved_since_the_row_was_loaded_counts(self, tenant):
        sub = _renewable_sub()
        moved_to = DeliveryStationDayFactory(
            delivery_day=sub.default_delivery_station_day.delivery_day
        )
        Subscription.objects.filter(pk=sub.pk).update(
            default_delivery_station_day=moved_to
        )

        draft = create_renewal_draft(sub)

        assert draft.default_delivery_station_day_id == moved_to.pk

    def test_creates_draft_for_subscription_past_deadline(self, tenant):
        sub = _renewable_sub()

        result = run_renewals(_TODAY, _MIN_WEEKS)

        assert result == {"created": 1, "failed": [], "without_slot": []}
        renewal = Subscription.objects.get(previous_subscription=sub)
        # An UNCONFIRMED draft — the office confirms it downstream.
        assert renewal.admin_confirmed is False
        assert renewal.member_id == sub.member_id
        assert renewal.share_type_variation_id == sub.share_type_variation_id
        assert renewal.quantity == sub.quantity
        assert renewal.payment_cycle_id == sub.payment_cycle_id
        assert renewal.default_delivery_station_day_id == (
            sub.default_delivery_station_day_id
        )
        # Term immediately follows the predecessor, same length.
        assert renewal.valid_from == sub.valid_until + datetime.timedelta(days=1)
        assert renewal.valid_until == renewal.valid_from + (
            sub.valid_until - sub.valid_from
        )
        # Chain identifier inherited; generation bumped.
        assert renewal.subscription_number == sub.subscription_number
        assert renewal.renewal_generation == sub.renewal_generation + 1

    def test_skips_trial(self, tenant):
        _renewable_sub(is_trial=True)
        assert run_renewals(_TODAY, _MIN_WEEKS) == {
            "created": 0,
            "failed": [],
            "without_slot": [],
        }

    def test_skips_unconfirmed(self, tenant):
        _renewable_sub(admin_confirmed=False)
        assert run_renewals(_TODAY, _MIN_WEEKS) == {
            "created": 0,
            "failed": [],
            "without_slot": [],
        }

    def test_skips_cancelled_subscription(self, tenant):
        sub = _renewable_sub()
        Subscription.objects.filter(pk=sub.pk).update(
            cancelled_at=datetime.datetime(2026, 11, 1, tzinfo=datetime.UTC)
        )
        assert run_renewals(_TODAY, _MIN_WEEKS) == {
            "created": 0,
            "failed": [],
            "without_slot": [],
        }

    def test_skips_cancelled_member(self, tenant):
        member = MemberFactory()
        Member.objects.filter(pk=member.pk).update(
            cancelled_at=datetime.datetime(2026, 11, 1, tzinfo=datetime.UTC)
        )
        _renewable_sub(member=member)
        assert run_renewals(_TODAY, _MIN_WEEKS) == {
            "created": 0,
            "failed": [],
            "without_slot": [],
        }

    def test_skips_before_deadline(self, tenant):
        # Term ends well beyond ``today + min_weeks`` — deadline not reached.
        _renewable_sub(valid_until=datetime.date(2027, 6, 27))
        assert run_renewals(_TODAY, _MIN_WEEKS) == {
            "created": 0,
            "failed": [],
            "without_slot": [],
        }

    def test_skips_already_renewed(self, tenant):
        sub = _renewable_sub()
        run_renewals(_TODAY, _MIN_WEEKS)  # first run creates the renewal

        result = run_renewals(_TODAY, _MIN_WEEKS)  # second run is a no-op

        assert result == {"created": 0, "failed": [], "without_slot": []}
        assert Subscription.objects.filter(previous_subscription=sub).count() == 1

    def test_uses_same_size_successor_when_variation_ended(self, tenant):
        old_variation = ShareTypeVariationFactory(
            size="M", valid_from=_VALID_FROM, valid_until=_VALID_UNTIL
        )
        successor = ShareTypeVariationFactory(
            share_type=old_variation.share_type,
            size="M",
            valid_from=_VALID_UNTIL + datetime.timedelta(days=1),
        )
        ShareTypeVariationGrossPriceFactory(
            share_type_variation=successor,
            valid_from=successor.valid_from,
            price_per_delivery=Decimal("10.00"),
        )
        sub = _renewable_sub(share_type_variation=old_variation)

        run_renewals(_TODAY, _MIN_WEEKS)

        renewal = Subscription.objects.get(previous_subscription=sub)
        assert renewal.share_type_variation_id == successor.pk

    def test_no_successor_skips_and_counts_failure(self, tenant):
        ended_variation = ShareTypeVariationFactory(
            size="L", valid_from=_VALID_FROM, valid_until=_VALID_UNTIL
        )
        sub = _renewable_sub(share_type_variation=ended_variation)

        result = run_renewals(_TODAY, _MIN_WEEKS)

        # No draft is created; the source stays renewable for the next run.
        assert result["created"] == 0
        assert len(result["failed"]) == 1
        assert result["failed"][0]["reason"] == "no_variation"
        assert result["failed"][0]["member_id"] == str(sub.member_id)
        assert not Subscription.objects.filter(previous_subscription=sub).exists()

    def test_resolves_new_price(self, tenant):
        variation = ShareTypeVariationFactory(valid_from=_VALID_FROM)
        ShareTypeVariationGrossPriceFactory(
            share_type_variation=variation,
            valid_from=_VALID_FROM,
            price_per_delivery=Decimal("42.00"),
        )
        sub = _renewable_sub(
            share_type_variation=variation, price_per_delivery=Decimal("10.00")
        )

        run_renewals(_TODAY, _MIN_WEEKS)

        renewal = Subscription.objects.get(previous_subscription=sub)
        assert renewal.price_per_delivery == Decimal("42.00")

    def test_falls_back_to_most_recent_reference_window(self, tenant):
        # No window ACTIVE at the renewal start → the fallback is the
        # variation's most recent reference window — NOT the predecessor's
        # stored price, which can be a member-chosen solidarity figure that
        # must not silently carry into the new term.
        variation = ShareTypeVariationFactory(valid_from=_VALID_FROM)
        ShareTypeVariationGrossPriceFactory(
            share_type_variation=variation,
            valid_from=_VALID_FROM,
            valid_until=_VALID_UNTIL,  # closed — ends with the old term
            price_per_delivery=Decimal("20.00"),
        )
        sub = _renewable_sub(
            share_type_variation=variation,
            price_per_delivery=Decimal("13.00"),  # solidarity — must NOT carry
        )

        run_renewals(_TODAY, _MIN_WEEKS)

        renewal = Subscription.objects.get(previous_subscription=sub)
        assert renewal.price_per_delivery == Decimal("20.00")

    def test_predecessor_solidarity_price_never_carries_without_window(self, tenant):
        # Variation has NO price window at all: even though the predecessor
        # carries a price, the renewal refuses (no_price) instead of
        # perpetuating a per-subscription figure the office never re-approved.
        from apps.commissioning.services.renewal import FAIL_NO_PRICE

        variation = ShareTypeVariationFactory(valid_from=_VALID_FROM)
        sub = _renewable_sub(
            share_type_variation=variation, price_per_delivery=Decimal("13.00")
        )

        result = run_renewals(_TODAY, _MIN_WEEKS)

        assert result["created"] == 0
        assert result["failed"][0]["reason"] == FAIL_NO_PRICE
        assert not Subscription.objects.filter(previous_subscription=sub).exists()

    def test_no_price_anywhere_fails_with_no_price_reason(self, tenant):
        # No gross-price window at the new start AND the predecessor
        # carried no price → creating the draft would bill a €0 term on
        # confirm. Refuse it (FAIL_NO_PRICE), leave the source renewable.
        from apps.commissioning.services.renewal import FAIL_NO_PRICE

        variation = ShareTypeVariationFactory(valid_from=_VALID_FROM)
        sub = _renewable_sub(share_type_variation=variation, price_per_delivery=None)

        result = run_renewals(_TODAY, _MIN_WEEKS)

        assert result["created"] == 0
        assert len(result["failed"]) == 1
        assert result["failed"][0]["id"] == str(sub.pk)
        assert result["failed"][0]["reason"] == FAIL_NO_PRICE
        assert not Subscription.objects.filter(previous_subscription=sub).exists()

    def test_one_failure_does_not_abort_others(self, tenant):
        # Share one delivery station-day so the two subs don't each spin up a
        # day_number=2 SharesDeliveryDay (global one-open-per-day_number scope).
        dsd = DeliveryStationDayFactory()
        good = _renewable_sub(default_delivery_station_day=dsd)
        # Isolate this variation on its OWN share type: ``good``'s auto-created
        # variation uses the factory's global size Iterator, which can land on
        # "L" and collide with an explicit ``size="L"`` here on the shared
        # (get_or_create) HARVEST_SHARE type — an order-dependent one-open-per-
        # type-size flake surfaced by other tests' factory calls.
        ended_variation = ShareTypeVariationFactory(
            share_type=ShareTypeFactory(share_option="HARVEST_SHARE_FRUIT"),
            size="L",
            valid_from=_VALID_FROM,
            valid_until=_VALID_UNTIL,
        )
        bad = _renewable_sub(
            share_type_variation=ended_variation, default_delivery_station_day=dsd
        )

        result = run_renewals(_TODAY, _MIN_WEEKS)

        assert result["created"] == 1
        assert len(result["failed"]) == 1
        assert result["failed"][0]["id"] == str(bad.pk)
        assert Subscription.objects.filter(previous_subscription=good).exists()
        assert not Subscription.objects.filter(previous_subscription=bad).exists()

    def test_chain_display_id(self, tenant):
        sub = _renewable_sub()
        run_renewals(_TODAY, _MIN_WEEKS)
        renewal = Subscription.objects.get(previous_subscription=sub)

        assert sub.renewal_display_id == str(sub.subscription_number)
        assert renewal.renewal_display_id == f"{sub.subscription_number}a"


@pytest.mark.django_db
class TestResolveVariationForTerm:
    def test_returns_open_variation_covering_term(self, tenant):
        variation = ShareTypeVariationFactory(valid_from=_VALID_FROM)
        resolved = resolve_variation_for_term(
            variation, datetime.date(2027, 1, 4), datetime.date(2027, 12, 26)
        )
        assert resolved is not None
        assert resolved.pk == variation.pk

    def test_returns_none_on_gap(self, tenant):
        ended = ShareTypeVariationFactory(
            size="S", valid_from=_VALID_FROM, valid_until=_VALID_UNTIL
        )
        resolved = resolve_variation_for_term(
            ended,
            _VALID_UNTIL + datetime.timedelta(days=1),
            datetime.date(2027, 12, 26),
        )
        assert resolved is None


@pytest.mark.django_db
class TestCreateRenewalDraft:
    def test_links_predecessor_and_inherits_chain_number(self, tenant):
        sub = _renewable_sub()
        renewal = create_renewal_draft(sub)
        assert renewal.previous_subscription_id == sub.pk
        assert renewal.subscription_number == sub.subscription_number
        assert renewal.renewal_generation == 1
        assert renewal.admin_confirmed is False

    def test_only_one_renewal_per_predecessor(self, tenant):
        # A duplicate/forked renewal is rejected. The normal path catches
        # it early via full_clean() (ValidationError); the DB partial-unique
        # index is the race backstop (a concurrent insert slipping past
        # full_clean → IntegrityError), proven here by bypassing full_clean with
        # bulk_create. Both are caught by ``_renewal_business_errors``.
        from django.core.exceptions import ValidationError as DjangoValidationError
        from django.db import IntegrityError, transaction

        sub = _renewable_sub()
        first = create_renewal_draft(sub)

        with pytest.raises(DjangoValidationError):
            create_renewal_draft(sub)

        dup = Subscription(
            member=sub.member,
            share_type_variation=sub.share_type_variation,
            previous_subscription=sub,
            valid_from=first.valid_from,
            valid_until=first.valid_until,
            quantity=1,
            payment_cycle=sub.payment_cycle,
            subscription_number=sub.subscription_number,
            renewal_generation=2,
        )
        with pytest.raises(IntegrityError), transaction.atomic():
            Subscription.objects.bulk_create([dup])


@pytest.mark.django_db
class TestBulkRenew:
    def test_renews_eligible_skips_ineligible_with_reason(self, tenant):
        from apps.commissioning.services.renewal import bulk_renew

        dsd = DeliveryStationDayFactory()
        eligible = _renewable_sub(default_delivery_station_day=dsd)
        trial = _renewable_sub(is_trial=True, default_delivery_station_day=dsd)

        result = bulk_renew([eligible.pk, trial.pk])

        assert result["created"] == 1
        assert result["failed"] == []
        assert len(result["skipped"]) == 1
        assert result["skipped"][0]["id"] == trial.pk
        assert result["skipped"][0]["reason"] == "trial"
        assert Subscription.objects.filter(previous_subscription=eligible).exists()
        assert not Subscription.objects.filter(previous_subscription=trial).exists()

    def test_skips_already_renewed_with_reason(self, tenant):
        from apps.commissioning.services.renewal import bulk_renew

        sub = _renewable_sub()
        bulk_renew([sub.pk])  # first renewal
        result = bulk_renew([sub.pk])  # already renewed → skipped
        assert result["created"] == 0
        assert len(result["skipped"]) == 1
        assert result["skipped"][0]["reason"] == "already_renewed"
        assert Subscription.objects.filter(previous_subscription=sub).count() == 1

    def test_failed_carries_no_variation_reason(self, tenant):
        from apps.commissioning.services.renewal import bulk_renew

        ended = ShareTypeVariationFactory(
            size="L", valid_from=_VALID_FROM, valid_until=_VALID_UNTIL
        )
        sub = _renewable_sub(share_type_variation=ended)

        result = bulk_renew([sub.pk])

        assert result["created"] == 0
        assert result["skipped"] == []
        assert len(result["failed"]) == 1
        assert result["failed"][0]["reason"] == "no_variation"
        assert result["failed"][0]["member_name"] == sub.member.display_name
        assert not Subscription.objects.filter(previous_subscription=sub).exists()

    def test_endpoint_renews_selected(self, api_client, tenant):
        from django.urls import reverse

        sub = _renewable_sub()
        resp = api_client.post(
            reverse("abos-bulk-renew"),
            {"subscription_ids": [sub.pk]},
            format="json",
        )
        assert resp.status_code == 200
        assert resp.json()["created"] == 1
        assert Subscription.objects.filter(previous_subscription=sub).exists()

    def test_endpoint_rejects_empty_list(self, api_client, tenant):
        from django.urls import reverse

        resp = api_client.post(
            reverse("abos-bulk-renew"), {"subscription_ids": []}, format="json"
        )
        assert resp.status_code == 400


class TestRenewalFailureDigest:
    """The daily sweep emails the office a digest of who could NOT be
    renewed and why — so failures aren't invisible in a log counter."""

    def _tenant_stub(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock

        tenant = MagicMock()
        tenant.email = "office@example.com"
        tenant.name = "Demo-Solawi"
        tenant.tenant_language = "de"
        tenant.schema_name = "test_pytest"
        tenant.domains.filter.return_value.first.return_value = SimpleNamespace(
            domain="demo.example"
        )
        return tenant

    def test_digest_sent_with_member_and_reason(self, monkeypatch):
        import apps.commissioning.tasks as tasks

        sent: dict = {}

        class FakeEmailService:
            def __init__(self, schema_name=None):
                sent["schema"] = schema_name

            def send_email(self, **kwargs):
                sent["kwargs"] = kwargs
                return True

        monkeypatch.setattr(
            "apps.shared.tenants.email_service.EmailService", FakeEmailService
        )
        failed = [
            {
                "id": "abc",
                "label": "17",
                "reason": "no_variation",
                "member_id": "m1",
                "member_name": "Lukas Meyer",
                "member_number": "204",
            }
        ]

        tasks._notify_office_of_renewal_failures(
            self._tenant_stub(), failed, _VALID_UNTIL
        )

        kwargs = sent["kwargs"]
        assert kwargs["slug"] == "commissioning.subscription_renewal_failures_office"
        assert kwargs["to_emails"] == ["office@example.com"]
        ctx = kwargs["context"]
        assert ctx["failure_count"] == "1"
        assert "Lukas Meyer" in ctx["renewal_failures_html"]
        assert "Lukas Meyer" in ctx["renewal_failures_text"]
        # the reason renders as human text, not the bare code
        assert "no_variation" not in ctx["renewal_failures_text"]

    @pytest.mark.parametrize("language", ["de", "en"])
    def test_every_failure_reason_has_its_own_text(self, language):
        import apps.commissioning.tasks as tasks
        from apps.commissioning.services import renewal

        generic = tasks._renewal_reason_text(renewal.FAIL_INVALID, language)
        reasons = [
            value
            for name, value in vars(renewal).items()
            if name.startswith("FAIL_") and value != renewal.FAIL_INVALID
        ]

        assert renewal.FAIL_NO_PRICE in reasons
        for reason in [*reasons, renewal.STATION_FULL]:
            assert tasks._renewal_reason_text(reason, language) != generic

    def test_digest_skipped_without_office_email(self, monkeypatch):
        import apps.commissioning.tasks as tasks

        called = {"sent": False}

        class FakeEmailService:
            def __init__(self, schema_name=None):
                pass

            def send_email(self, **kwargs):
                called["sent"] = True
                return True

        monkeypatch.setattr(
            "apps.shared.tenants.email_service.EmailService", FakeEmailService
        )
        tenant = self._tenant_stub()
        tenant.email = None

        tasks._notify_office_of_renewal_failures(
            tenant, [{"reason": "invalid"}], _TODAY
        )

        assert called["sent"] is False


@pytest.mark.django_db
class TestRenewalEligibilityGuards:
    def test_inactive_member_not_swept_and_skipped_manually(self, tenant):
        # is_active=False is currently only set by GDPR anonymisation — such a
        # member must never be renewed, by the sweep OR the office button.
        from apps.commissioning.services.renewal import (
            SKIP_MEMBER_INACTIVE,
            bulk_renew,
        )

        member = MemberFactory(is_active=False)
        sub = _renewable_sub(member=member)

        assert run_renewals(_TODAY, _MIN_WEEKS) == {
            "created": 0,
            "failed": [],
            "without_slot": [],
        }

        result = bulk_renew([sub.pk])
        assert result["created"] == 0
        assert result["skipped"][0]["reason"] == SKIP_MEMBER_INACTIVE
        assert not Subscription.objects.filter(previous_subscription=sub).exists()

    def test_short_term_not_renewed_before_it_starts(self, tenant):
        # A term SHORTER than the notice period has its cancellation deadline
        # before its own start — without the valid_from guard it would
        # auto-renew on day one, before the member ever received a delivery.
        sub = _renewable_sub(
            valid_from=datetime.date(2026, 12, 7),  # Monday, AFTER _TODAY
            valid_until=datetime.date(2026, 12, 27),  # Sunday — inside window
        )

        assert run_renewals(_TODAY, _MIN_WEEKS) == {
            "created": 0,
            "failed": [],
            "without_slot": [],
        }

        # Once the term has started, the sweep picks it up.
        result = run_renewals(datetime.date(2026, 12, 7), _MIN_WEEKS)
        assert result["created"] == 1
        assert Subscription.objects.filter(previous_subscription=sub).exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("names", "shown"),
    [
        ({"first_name": None, "last_name": "Müller"}, "Müller"),
        (
            {"first_name": None, "last_name": None, "company_name": "Hofladen"},
            "Hofladen",
        ),
    ],
)
def test_a_failed_renewal_names_the_member_without_blanks(tenant, names, shown):
    from apps.commissioning.services.renewal import bulk_renew

    sub = _renewable_sub(is_trial=True)
    Member.objects.filter(pk=sub.member_id).update(**names)

    assert bulk_renew([sub.pk])["skipped"][0]["member_name"] == shown


@pytest.mark.django_db
class TestRenewalChainNumberGuard:
    def test_null_predecessor_number_refuses_instead_of_forking(self, tenant):
        # A renewal must never become a chain root: if the predecessor has no
        # subscription_number (created bypassing save() — bulk_create/import),
        # renewal refuses loudly instead of assigning a fresh number at
        # generation=0 and silently splitting the chain.
        from apps.commissioning.errors import RenewalChainNumberMissing

        sub = _renewable_sub()
        Subscription.objects.filter(pk=sub.pk).update(subscription_number=None)
        sub.refresh_from_db()

        with pytest.raises(RenewalChainNumberMissing):
            create_renewal_draft(sub)

        assert not Subscription.objects.filter(previous_subscription=sub).exists()

    def test_bulk_renew_counts_missing_chain_number_as_failed_row(self, tenant):
        from apps.commissioning.services.renewal import FAIL_INVALID, bulk_renew

        sub = _renewable_sub()
        Subscription.objects.filter(pk=sub.pk).update(subscription_number=None)

        result = bulk_renew([sub.pk])

        assert result["created"] == 0
        assert result["failed"][0]["reason"] == FAIL_INVALID


@pytest.mark.django_db
class TestBulkRenewCap:
    def test_endpoint_rejects_more_than_500_ids(self, api_client, tenant):
        from django.urls import reverse

        resp = api_client.post(
            reverse("abos-bulk-renew"),
            {"subscription_ids": [str(i) for i in range(501)]},
            format="json",
        )

        assert resp.status_code == 400
        assert resp.data["code"] == "subscription.bulk_renew.too_many_ids"


@pytest.mark.django_db
class TestBulkRenewIdValidation:
    """The endpoint parses ``subscription_ids`` with the shared bulk-ids parser,
    so a missing list and a non-string entry are refused the same way as on
    every other bulk-by-ids endpoint."""

    def test_endpoint_rejects_a_missing_id_list(self, api_client, tenant):
        from django.urls import reverse

        resp = api_client.post(reverse("abos-bulk-renew"), {}, format="json")

        assert resp.status_code == 400, resp.data
        assert resp.data["code"] == "required_field.missing"
        assert resp.data["field"] == "subscription_ids"


@pytest.mark.django_db
class TestGrossPriceOverlapExclusion:
    def test_overlapping_windows_rejected_by_db(self, tenant):
        # The Python overlap check in TimeBoundMixin is TOCTOU-racy; the GiST
        # exclusion constraint is the DB backstop. bulk_create bypasses
        # full_clean, so the IntegrityError here proves the DB layer holds.
        from django.db import IntegrityError, transaction

        from apps.commissioning.models import ShareTypeVariationGrossPrice

        variation = ShareTypeVariationFactory(valid_from=_VALID_FROM)
        ShareTypeVariationGrossPriceFactory(
            share_type_variation=variation,
            valid_from=_VALID_FROM,
            valid_until=_VALID_UNTIL,
            price_per_delivery=Decimal("20.00"),
        )

        overlapping = ShareTypeVariationGrossPrice(
            share_type_variation=variation,
            # starts inside the existing window
            valid_from=datetime.date(2026, 6, 1),
            valid_until=None,
            price_per_delivery=Decimal("21.00"),
            tax_rate=Decimal("10.00"),
        )
        with pytest.raises(IntegrityError), transaction.atomic():
            ShareTypeVariationGrossPrice.objects.bulk_create([overlapping])

    def test_adjacent_windows_allowed(self, tenant):
        # Inclusive [valid_from, valid_until] semantics: a window starting the
        # day after another ends must NOT conflict.
        from apps.commissioning.models import ShareTypeVariationGrossPrice

        variation = ShareTypeVariationFactory(valid_from=_VALID_FROM)
        ShareTypeVariationGrossPriceFactory(
            share_type_variation=variation,
            valid_from=_VALID_FROM,
            valid_until=_VALID_UNTIL,
            price_per_delivery=Decimal("20.00"),
        )

        adjacent = ShareTypeVariationGrossPrice(
            share_type_variation=variation,
            valid_from=_VALID_UNTIL + datetime.timedelta(days=1),
            valid_until=None,
            price_per_delivery=Decimal("21.00"),
            tax_rate=Decimal("10.00"),
        )
        ShareTypeVariationGrossPrice.objects.bulk_create([adjacent])
        assert (
            ShareTypeVariationGrossPrice.objects.filter(
                share_type_variation=variation
            ).count()
            == 2
        )


@pytest.mark.django_db
class TestRenewalValidUntilOverride:
    """The office bulk-renew modal can set ONE common end date for the batch.
    Omitted, the farm's end rule decides; these farms have none, so each
    renewal keeps its predecessor's term length."""

    def test_create_renewal_draft_honours_override(self, tenant):
        from isoweek import Week

        sub = _renewable_sub()
        override = Week(2028, 26).sunday()  # a Sunday past the default term end
        renewal = create_renewal_draft(sub, new_valid_until=override)
        assert renewal.valid_from == sub.valid_until + datetime.timedelta(days=1)
        assert renewal.valid_until == override

    def test_create_renewal_draft_default_keeps_term_length(self, tenant):
        sub = _renewable_sub()
        renewal = create_renewal_draft(sub)
        assert renewal.valid_until == renewal.valid_from + (
            sub.valid_until - sub.valid_from
        )

    def test_bulk_renew_applies_override_to_all(self, tenant):
        from isoweek import Week

        from apps.commissioning.services.renewal import bulk_renew

        sub = _renewable_sub()
        override = Week(2028, 26).sunday()
        result = bulk_renew([str(sub.pk)], new_valid_until=override)
        assert result["created"] == 1
        renewal = Subscription.objects.get(previous_subscription=sub)
        assert renewal.valid_until == override

    @pytest.mark.parametrize(
        "too_late_from",
        [datetime.date(2026, 1, 5), datetime.date(2026, 1, 19)],
        ids=["good-row-first", "good-row-last"],
    )
    def test_an_end_before_one_rows_new_start_fails_only_that_row(
        self, tenant, too_late_from
    ):
        """The batch runs by start date, latest first."""
        from apps.commissioning.services.renewal import (
            FAIL_END_BEFORE_START,
            bulk_renew,
        )

        common_end = datetime.date(2027, 12, 26)
        dsd = DeliveryStationDayFactory()
        good = _renewable_sub(
            valid_from=datetime.date(2026, 1, 12), default_delivery_station_day=dsd
        )
        too_late = _renewable_sub(
            valid_from=too_late_from,
            valid_until=common_end,
            default_delivery_station_day=dsd,
        )

        result = bulk_renew([good.pk, too_late.pk], new_valid_until=common_end)

        assert result["created"] == 1
        assert [(row["id"], row["reason"]) for row in result["failed"]] == [
            (too_late.pk, FAIL_END_BEFORE_START)
        ]
        renewal = Subscription.objects.get(previous_subscription=good)
        assert renewal.valid_until == common_end
        assert not Subscription.objects.filter(previous_subscription=too_late).exists()


@pytest.mark.django_db
class TestTermPredecessor:
    """``term_predecessor``: the term a new subscription starting the day after
    it ends continues, so it is linked as that term's renewal."""

    _NEXT_FROM = _VALID_UNTIL + datetime.timedelta(days=1)

    @pytest.fixture(autouse=True)
    def _freeze(self):
        with time_machine.travel(datetime.datetime(2026, 1, 5, 12, 0), tick=False):
            yield

    @pytest.fixture()
    def term(self, tenant) -> Subscription:
        return SubscriptionFactory(valid_from=_VALID_FROM, valid_until=_VALID_UNTIL)

    @staticmethod
    def _sibling(term: Subscription, **kwargs) -> Subscription:
        """Another subscription of the same member, variation and station day."""
        defaults = dict(
            member=term.member,
            share_type_variation=term.share_type_variation,
            default_delivery_station_day=term.default_delivery_station_day,
            valid_from=_VALID_FROM,
            valid_until=_VALID_UNTIL,
        )
        defaults.update(kwargs)
        return SubscriptionFactory(**defaults)

    def _find(self, term: Subscription, **kwargs) -> Subscription | None:
        return term_predecessor(
            member_id=term.member_id,
            share_type_id=term.share_type_variation.share_type_id,
            valid_from=self._NEXT_FROM,
            **kwargs,
        )

    def test_finds_the_term_ending_the_day_before(self, term):
        assert self._find(term) == term

    @pytest.mark.parametrize(
        "change",
        [
            pytest.param(
                {"cancelled_at": "now", "cancelled_effective_at": _VALID_UNTIL},
                id="cancelled",
            ),
            pytest.param({"admin_rejected_at": "now"}, id="rejected"),
            pytest.param({"is_trial": True}, id="trial"),
        ],
    )
    def test_a_cancelled_rejected_or_trial_term_is_none(self, term, change):
        now = timezone.now()
        Subscription.objects.filter(pk=term.pk).update(
            **{key: now if value == "now" else value for key, value in change.items()}
        )

        assert self._find(term) is None

    def test_a_term_whose_renewal_was_deleted_can_continue(self, term):
        Subscription.objects.filter(pk=term.pk).update(
            renewal_declined_at=timezone.now()
        )

        assert self._find(term) == term

    def test_a_term_whose_renewal_was_rejected_can_continue(self, term):
        rejected = self._sibling(
            term,
            previous_subscription=term,
            valid_from=self._NEXT_FROM,
            valid_until=datetime.date(2027, 12, 26),
        )
        Subscription.objects.filter(pk=rejected.pk).update(
            admin_rejected_at=timezone.now()
        )

        assert self._find(term) == term

    def test_a_term_of_another_share_type_is_none(self, term):
        other_type = ShareTypeFactory(share_option="HONEY_SHARE")

        assert (
            term_predecessor(
                member_id=term.member_id,
                share_type_id=other_type.pk,
                valid_from=self._NEXT_FROM,
            )
            is None
        )

    def test_a_term_with_its_next_term_already_is_refused(self, term):
        renewal = self._sibling(
            term,
            previous_subscription=term,
            valid_from=self._NEXT_FROM,
            valid_until=datetime.date(2027, 12, 26),
        )

        with pytest.raises(SubscriptionTermAlreadyRenewed) as raised:
            self._find(term)

        assert raised.value.details == {
            "predecessor": term.renewal_display_id,
            "renewal": renewal.renewal_display_id,
            "renewal_valid_from": "2026-12-28",
        }

    def test_two_terms_ending_the_same_day_need_the_number(self, term):
        other = self._sibling(term)

        with pytest.raises(SubscriptionTermPredecessorAmbiguous):
            self._find(term)
        assert self._find(term, subscription_number=other.subscription_number) == other


@pytest.mark.django_db
class TestRenewalHoldsAStationSlot:
    @pytest.fixture(autouse=True)
    def _frozen_clock(self):
        with time_machine.travel(datetime.datetime(2026, 11, 30, 12, 0), tick=False):
            yield

    def _sub_at_station_with(self, capacity: int) -> Subscription:
        return _renewable_sub(
            default_delivery_station_day=DeliveryStationDayFactory(
                capacity=capacity, valid_from=_VALID_FROM, valid_until=None
            )
        )

    def test_the_draft_reserves_every_week_of_the_new_term(self, tenant):
        sub = self._sub_at_station_with(capacity=1)

        result = run_renewals(_TODAY, _MIN_WEEKS)

        assert result == {"created": 1, "failed": [], "without_slot": []}
        draft = Subscription.objects.get(previous_subscription=sub)
        weeks = SubscriptionService.resolve_station_days_by_week(draft)
        assert len(weeks) > 1
        reservations = CapacityReservation.objects.filter(subscription=draft)
        assert set(
            reservations.values_list("year", "week", "delivery_station_day")
        ) == {(year, week, sub.default_delivery_station_day_id) for year, week in weeks}

    @pytest.mark.parametrize("by_button", [False, True])
    def test_a_full_station_keeps_the_draft_and_reports_it(self, tenant, by_button):
        from apps.commissioning.services.renewal import bulk_renew

        sub = self._sub_at_station_with(capacity=0)

        result = bulk_renew([sub.pk]) if by_button else run_renewals(_TODAY, _MIN_WEEKS)

        assert result["created"] == 1
        assert result["failed"] == []
        assert [(item["id"], item["reason"]) for item in result["without_slot"]] == [
            (sub.pk, "station_full")
        ]
        draft = Subscription.objects.get(previous_subscription=sub)
        assert not CapacityReservation.objects.filter(subscription=draft).exists()


@pytest.mark.django_db
class TestADeletedRenewalDraft:
    """Deleting a renewal draft counts as "no renewal": the sweep leaves the
    term alone, and only the office renews it after all."""

    @pytest.fixture(autouse=True)
    def _frozen_clock(self):
        with time_machine.travel(datetime.datetime(2026, 11, 30, 12, 0), tick=False):
            yield

    @pytest.fixture()
    def sub(self, tenant) -> Subscription:
        return _renewable_sub(
            default_delivery_station_day=DeliveryStationDayFactory(
                capacity=1, valid_from=_VALID_FROM, valid_until=None
            )
        )

    @pytest.fixture()
    def draft(self, sub) -> Subscription:
        run_renewals(_TODAY, _MIN_WEEKS)
        return Subscription.objects.get(previous_subscription=sub)

    @staticmethod
    def _delete(api_client, draft: Subscription):
        from django.urls import reverse

        return api_client.delete(reverse("abos-detail", kwargs={"pk": draft.pk}))

    def test_the_sweep_does_not_create_it_again(self, api_client, sub, draft):
        assert CapacityReservation.objects.filter(subscription=draft).exists()

        resp = self._delete(api_client, draft)

        assert resp.status_code == 204, resp.data
        assert run_renewals(_TODAY, _MIN_WEEKS) == {
            "created": 0,
            "failed": [],
            "without_slot": [],
        }
        assert not Subscription.objects.filter(previous_subscription=sub).exists()
        assert not CapacityReservation.objects.filter(
            delivery_station_day=sub.default_delivery_station_day
        ).exists()
        sub.refresh_from_db()
        assert sub.renewal_declined_at is not None

    def test_the_office_can_renew_the_term_after_all(self, api_client, sub, draft):
        from apps.commissioning.services.renewal import bulk_renew

        self._delete(api_client, draft)

        result = bulk_renew([sub.pk])

        assert result["created"] == 1
        assert result["skipped"] == []
        new_draft = Subscription.objects.get(previous_subscription=sub)
        assert CapacityReservation.objects.filter(subscription=new_draft).exists()
        sub.refresh_from_db()
        assert sub.renewal_declined_at is None

    def test_deleting_it_a_second_time_counts_again(self, api_client, sub, draft):
        from apps.commissioning.services.renewal import bulk_renew

        self._delete(api_client, draft)
        bulk_renew([sub.pk])

        self._delete(api_client, Subscription.objects.get(previous_subscription=sub))

        assert run_renewals(_TODAY, _MIN_WEEKS)["created"] == 0
        sub.refresh_from_db()
        assert sub.renewal_declined_at is not None

    def test_a_confirmed_renewal_is_kept_and_declines_nothing(self, api_client, sub):
        renewal = SubscriptionFactory(
            member=sub.member,
            share_type_variation=sub.share_type_variation,
            default_delivery_station_day=sub.default_delivery_station_day,
            previous_subscription=sub,
            valid_from=_VALID_UNTIL + datetime.timedelta(days=1),
            valid_until=datetime.date(2027, 12, 26),
            admin_confirmed=True,
        )

        resp = self._delete(api_client, renewal)

        assert resp.status_code == 409, resp.data
        assert resp.data["code"] == "subscription.confirmed_immutable"
        assert Subscription.objects.filter(pk=renewal.pk).exists()
        sub.refresh_from_db()
        assert sub.renewal_declined_at is None

    def test_the_decision_reaches_the_audit_log(self, api_client, sub, draft):
        self._delete(api_client, draft)

        entries = LogEntry.objects.get_for_object(sub).filter(
            action=LogEntry.Action.UPDATE
        )
        assert any("renewal_declined_at" in entry.changes_dict for entry in entries)

    def test_renewing_after_all_reaches_the_audit_log(self, api_client, sub, draft):
        from apps.commissioning.services.renewal import bulk_renew

        self._delete(api_client, draft)
        bulk_renew([sub.pk])

        changes = [
            entry.changes_dict["renewal_declined_at"]
            for entry in LogEntry.objects.get_for_object(sub)
            if "renewal_declined_at" in entry.changes_dict
        ]
        assert any(old != "None" and new == "None" for old, new in changes)


@pytest.mark.django_db
class TestARejectedRenewalDraft:
    """Rejecting a renewal draft counts as "no renewal" too, and the rejected
    row doesn't keep the office from renewing the term after all."""

    _NEXT_FROM = _VALID_UNTIL + datetime.timedelta(days=1)

    @pytest.fixture(autouse=True)
    def _frozen_clock(self):
        with time_machine.travel(datetime.datetime(2026, 11, 30, 12, 0), tick=False):
            yield

    @pytest.fixture()
    def sub(self, tenant) -> Subscription:
        return _renewable_sub()

    @pytest.fixture()
    def draft(self, sub) -> Subscription:
        run_renewals(_TODAY, _MIN_WEEKS)
        return Subscription.objects.get(previous_subscription=sub)

    @staticmethod
    def _reject(api_client, draft: Subscription) -> None:
        from django.urls import reverse

        resp = api_client.post(
            reverse("abos-reject", kwargs={"pk": draft.pk}), {}, format="json"
        )
        assert resp.status_code == 200, resp.data

    def test_the_sweep_does_not_create_another(self, api_client, sub, draft):
        self._reject(api_client, draft)

        assert run_renewals(_TODAY, _MIN_WEEKS)["created"] == 0
        assert Subscription.objects.get(previous_subscription=sub) == draft
        sub.refresh_from_db()
        assert sub.renewal_declined_at is not None

    def test_the_office_can_renew_the_term_after_all(self, api_client, sub, draft):
        from apps.commissioning.services.renewal import bulk_renew

        self._reject(api_client, draft)

        result = bulk_renew([sub.pk])

        assert result["created"] == 1
        assert result["skipped"] == []
        new_draft = Subscription.objects.get(previous_subscription=sub)
        assert new_draft != draft
        sub.refresh_from_db()
        assert sub.renewal_declined_at is None
        draft.refresh_from_db()
        assert draft.admin_rejected_at is not None
        assert draft.previous_subscription is None
        assert any(
            "previous_subscription" in entry.changes_dict
            for entry in LogEntry.objects.get_for_object(draft).filter(
                action=LogEntry.Action.UPDATE
            )
        )
        # The new draft counts as the renewal again.
        assert bulk_renew([sub.pk])["skipped"][0]["reason"] == "already_renewed"

    def test_a_rejection_without_a_declined_renewal_can_be_renewed(self, sub, draft):
        """A member's reject, for one, stamps the draft alone."""
        from apps.commissioning.services.renewal import (
            bulk_renew,
            manual_renewal_skip_reason,
        )

        Subscription.objects.filter(pk=draft.pk).update(
            admin_rejected_at=timezone.now()
        )

        assert run_renewals(_TODAY, _MIN_WEEKS)["created"] == 0
        assert manual_renewal_skip_reason(sub) is None
        assert bulk_renew([sub.pk])["created"] == 1

    def test_a_refused_new_draft_leaves_the_rejected_one_linked(
        self, api_client, sub, draft
    ):
        self._reject(api_client, draft)

        with pytest.raises(TimeBoundInvalidRange):
            SubscriptionFactory(
                member=sub.member,
                share_type_variation=sub.share_type_variation,
                default_delivery_station_day=sub.default_delivery_station_day,
                previous_subscription=sub,
                valid_from=self._NEXT_FROM,
                valid_until=_VALID_UNTIL,
            )

        draft.refresh_from_db()
        assert draft.previous_subscription_id == sub.pk


@pytest.mark.django_db
class TestCancellingATermEndsItsRenewal:
    """The office's cancel deletes the unconfirmed renewal and withdraws a
    confirmed one with ``cancel_renewal``."""

    # The Sunday of the frozen Monday's week, and the renewal's first day.
    _LAST_DAY = datetime.date(2026, 12, 6)
    _RENEWAL_FROM = _VALID_UNTIL + datetime.timedelta(days=1)
    # A Sunday inside the renewal's term.
    _NOTICE_END = datetime.date(2027, 6, 27)

    @pytest.fixture(autouse=True)
    def _frozen_clock(self):
        with time_machine.travel(datetime.datetime(2026, 11, 30, 12, 0), tick=False):
            yield

    @pytest.fixture()
    def sub(self, tenant) -> Subscription:
        return _renewable_sub(
            default_delivery_station_day=DeliveryStationDayFactory(
                capacity=1, valid_from=_VALID_FROM, valid_until=None
            )
        )

    @pytest.fixture()
    def honey(self, sub) -> Subscription:
        """An additional share of the same member, over the same term."""
        variation = ShareTypeVariationFactory(
            share_type=ShareTypeFactory(
                share_option="HONEY_SHARE", is_additional_share_type=True
            )
        )
        ShareTypeVariationGrossPriceFactory(share_type_variation=variation)
        return _renewable_sub(
            member=sub.member,
            share_type_variation=variation,
            default_delivery_station_day=sub.default_delivery_station_day,
        )

    @staticmethod
    def _renewal_of(term: Subscription) -> Subscription:
        return Subscription.objects.get(previous_subscription=term)

    @staticmethod
    def _post(api_client, action: str, subscription: Subscription, payload=None):
        from django.urls import reverse

        return api_client.post(
            reverse(f"abos-{action}", kwargs={"pk": subscription.pk}),
            payload or {},
            format="json",
        )

    def _cancel(self, api_client, term, effective_at=_LAST_DAY, **fields) -> None:
        resp = self._post(
            api_client,
            "cancel",
            term,
            {"effective_at": effective_at.isoformat(), **fields},
        )
        assert resp.status_code == 200, resp.data
        term.refresh_from_db()
        assert term.cancelled_effective_at == effective_at

    def _confirm(self, api_client, draft: Subscription) -> Subscription:
        resp = self._post(api_client, "confirm", draft)
        assert resp.status_code == 200, resp.data
        draft.refresh_from_db()
        return draft

    @pytest.mark.parametrize("effective_at", [_LAST_DAY, _VALID_UNTIL])
    def test_an_unconfirmed_renewal_is_deleted(self, api_client, sub, effective_at):
        run_renewals(_TODAY, _MIN_WEEKS)
        draft = self._renewal_of(sub)
        assert CapacityReservation.objects.filter(subscription=draft).exists()

        self._cancel(api_client, sub, effective_at)

        assert not Subscription.objects.filter(pk=draft.pk).exists()
        assert not CapacityReservation.objects.filter(
            delivery_station_day=sub.default_delivery_station_day
        ).exists()
        assert sub.renewal_declined_at is not None

    def test_a_chain_of_drafts_goes_whole(self, api_client, sub):
        draft = create_renewal_draft(sub)
        create_renewal_draft(draft)

        self._cancel(api_client, sub)

        assert list(Subscription.objects.filter(member=sub.member)) == [sub]

    @pytest.mark.parametrize(
        "fields",
        [{}, {"cancel_renewal": False}, {"cancel_renewal": "false"}],
        ids=["absent", "false", "false-as-text"],
    )
    def test_a_confirmed_renewal_runs_on_without_the_flag(
        self, api_client, sub, fields
    ):
        renewal = self._confirm(api_client, create_renewal_draft(sub))
        deliveries = ShareDelivery.objects.filter(subscription=renewal).count()
        assert deliveries > 0

        self._cancel(api_client, sub, **fields)

        renewal.refresh_from_db()
        assert renewal.cancelled_at is None
        assert ShareDelivery.objects.filter(subscription=renewal).count() == deliveries

    def test_a_confirmed_renewal_never_starts_with_the_flag(self, api_client, sub):
        renewal = self._confirm(api_client, create_renewal_draft(sub))
        term_end = renewal.valid_until
        first = (
            ShareDelivery.objects.filter(subscription=renewal)
            .order_by("share__year", "share__delivery_week")
            .first()
        )
        ShareDelivery.objects.filter(pk=first.pk).update(joker_taken=True)
        week = (2027, 2)
        variation_id = renewal.share_type_variation_id
        station_day_id = renewal.default_delivery_station_day_id

        def occupied() -> tuple[int, int]:
            by_variation = VariationCapacityService.capacity_counts_by_week(
                variation_ids=[variation_id], year_weeks=[week]
            )
            by_station_day = ShareDemandService.capacity_counts_by_week(
                station_day_ids=[station_day_id], year_weeks=[week]
            )
            return (
                by_variation.get((variation_id, *week), 0),
                by_station_day.get((station_day_id, *week), 0),
            )

        assert occupied() == (1, 1)

        self._cancel(api_client, sub, cancel_renewal=True, reason="Umzug")

        renewal.refresh_from_db()
        assert renewal.cancelled_at is not None
        assert renewal.cancelled_effective_at == _VALID_UNTIL
        assert renewal.valid_until == term_end
        assert renewal.cancellation_reason == "Umzug"
        assert not ShareDelivery.objects.filter(subscription=renewal).exists()
        assert occupied() == (0, 0)

    def test_the_draft_behind_a_withdrawn_renewal_goes_too(self, api_client, sub):
        renewal = self._confirm(api_client, create_renewal_draft(sub))
        draft = create_renewal_draft(renewal)

        self._cancel(api_client, sub, cancel_renewal=True)

        renewal.refresh_from_db()
        assert renewal.cancelled_at is not None
        assert not Subscription.objects.filter(pk=draft.pk).exists()

    def test_a_renewal_moved_into_the_term_ends_with_it(self, api_client, sub):
        renewal = self._confirm(
            api_client,
            SubscriptionFactory(
                member=sub.member,
                share_type_variation=sub.share_type_variation,
                default_delivery_station_day=sub.default_delivery_station_day,
                previous_subscription=sub,
                valid_from=datetime.date(2026, 12, 21),
                valid_until=datetime.date(2027, 12, 26),
                price_per_delivery=Decimal("10.00"),
            ),
        )

        self._cancel(api_client, sub, _VALID_UNTIL, cancel_renewal=True)

        renewal.refresh_from_db()
        assert renewal.cancelled_effective_at == _VALID_UNTIL
        assert renewal.valid_until == _VALID_UNTIL
        assert ShareDelivery.objects.filter(subscription=renewal).count() == 1

    def _confirmed_under_notice(self, api_client, sub) -> Subscription:
        """The confirmed renewal, already cancelled to ``_NOTICE_END``."""
        renewal = self._confirm(api_client, create_renewal_draft(sub))
        self._cancel(api_client, renewal, self._NOTICE_END, reason="Umzug")
        assert ShareDelivery.objects.filter(subscription=renewal).exists()
        return renewal

    def test_a_renewal_under_notice_never_starts_with_the_flag(self, api_client, sub):
        renewal = self._confirmed_under_notice(api_client, sub)
        charges = ChargeSchedule.objects.filter(
            subscription=renewal, expected_amount__gt=0
        )
        assert charges.exists()

        self._cancel(api_client, sub, cancel_renewal=True, reason="Todesfall")

        renewal.refresh_from_db()
        assert renewal.cancelled_effective_at == _VALID_UNTIL
        assert renewal.cancellation_reason == "Umzug"
        assert not ShareDelivery.objects.filter(subscription=renewal).exists()
        assert not charges.exists()

    def test_a_renewal_under_notice_runs_on_without_the_flag(self, api_client, sub):
        renewal = self._confirmed_under_notice(api_client, sub)
        deliveries = ShareDelivery.objects.filter(subscription=renewal).count()

        self._cancel(api_client, sub)

        renewal.refresh_from_db()
        assert renewal.cancelled_effective_at == self._NOTICE_END
        assert ShareDelivery.objects.filter(subscription=renewal).count() == deliveries

    def test_a_renewal_withdrawn_before_stays_as_it_is(self, api_client, sub):
        renewal = self._confirm(api_client, create_renewal_draft(sub))
        self._cancel(api_client, renewal, _VALID_UNTIL)
        withdrawn_at = datetime.datetime(2026, 11, 2, 12, 0, tzinfo=datetime.UTC)
        Subscription.objects.filter(pk=renewal.pk).update(cancelled_at=withdrawn_at)

        self._cancel(api_client, sub, cancel_renewal=True)

        renewal.refresh_from_db()
        assert renewal.cancelled_at == withdrawn_at
        assert renewal.cancelled_effective_at == _VALID_UNTIL

    def test_a_renewal_that_ends_before_its_term_stays_as_it_is(self, api_client, sub):
        """Moved into the term, its notice can run out before the term does."""
        renewal = self._confirm(
            api_client,
            SubscriptionFactory(
                member=sub.member,
                share_type_variation=sub.share_type_variation,
                default_delivery_station_day=sub.default_delivery_station_day,
                previous_subscription=sub,
                valid_from=datetime.date(2026, 12, 7),
                valid_until=datetime.date(2027, 12, 26),
                price_per_delivery=Decimal("10.00"),
            ),
        )
        notice_end = datetime.date(2026, 12, 13)
        self._cancel(api_client, renewal, notice_end)

        self._cancel(api_client, sub, datetime.date(2026, 12, 20), cancel_renewal=True)

        renewal.refresh_from_db()
        assert renewal.cancelled_effective_at == notice_end
        assert ShareDelivery.objects.filter(subscription=renewal).count() == 1

    def test_an_additional_share_ends_with_the_renewal_under_notice(
        self, api_client, sub, honey
    ):
        renewal = self._confirm(api_client, create_renewal_draft(sub))
        honey_renewal = self._confirm(api_client, create_renewal_draft(honey))
        self._cancel(api_client, renewal, self._NOTICE_END)
        honey_renewal.refresh_from_db()
        assert honey_renewal.cancelled_effective_at == self._NOTICE_END

        self._cancel(api_client, sub, cancel_renewal=True)

        honey_renewal.refresh_from_db()
        assert honey_renewal.cancelled_effective_at == _VALID_UNTIL
        assert not ShareDelivery.objects.filter(subscription=honey_renewal).exists()

    def test_a_draft_cancelled_by_a_member_exit_is_kept(self, api_client, sub):
        draft = create_renewal_draft(sub)
        Subscription.objects.filter(pk=draft.pk).update(
            cancelled_at=timezone.now(), cancelled_effective_at=self._NOTICE_END
        )

        self._cancel(api_client, sub, cancel_renewal=True)

        draft.refresh_from_db()
        assert draft.cancelled_effective_at == self._NOTICE_END

    def test_a_rejected_renewal_is_kept_as_it_is(self, api_client, sub):
        draft = create_renewal_draft(sub)
        Subscription.objects.filter(pk=draft.pk).update(
            admin_rejected_at=timezone.now()
        )

        self._cancel(api_client, sub, cancel_renewal=True)

        draft.refresh_from_db()
        assert draft.cancelled_at is None
        assert sub.renewal_declined_at is None

    @pytest.mark.parametrize("fields", [{}, {"cancel_renewal": True}])
    def test_a_term_without_a_renewal_is_just_cancelled(self, api_client, sub, fields):
        self._cancel(api_client, sub, **fields)

        assert list(Subscription.objects.filter(member=sub.member)) == [sub]

    def test_a_draft_moved_to_another_member_stays_confirmable(self, api_client, sub):
        draft = create_renewal_draft(sub)
        Subscription.objects.filter(pk=draft.pk).update(member=MemberFactory())

        self._cancel(api_client, sub, cancel_renewal=True)

        draft.refresh_from_db()
        assert self._confirm(api_client, draft).admin_confirmed

    def test_a_confirmed_renewal_of_another_member_runs_on(self, api_client, sub):
        draft = create_renewal_draft(sub)
        Subscription.objects.filter(pk=draft.pk).update(member=MemberFactory())
        renewal = self._confirm(api_client, draft)

        self._cancel(api_client, sub, cancel_renewal=True)

        renewal.refresh_from_db()
        assert renewal.cancelled_at is None

    def test_a_forced_member_exit_keeps_the_draft_as_cancelled(self, sub):
        draft = create_renewal_draft(sub)

        cancel_member_with_coop_shares(
            sub.member,
            cancelled_by=JasminUserFactory(),
            cancelled_effective_at=self._LAST_DAY,
            force=True,
        )

        draft.refresh_from_db()
        assert draft.cancelled_at is not None

    def test_an_additional_share_cancelled_alone_loses_only_its_own_draft(
        self, api_client, sub, honey
    ):
        draft = create_renewal_draft(sub)
        create_renewal_draft(honey)

        self._cancel(api_client, honey)

        assert set(Subscription.objects.filter(member=sub.member)) == {
            sub,
            honey,
            draft,
        }

    def test_an_additional_draft_goes_when_its_share_runs_out_with_the_base(
        self, api_client, sub, honey
    ):
        run_renewals(_TODAY, _MIN_WEEKS)
        assert Subscription.objects.filter(member=sub.member).count() == 4

        self._cancel(api_client, sub, _VALID_UNTIL)

        assert set(Subscription.objects.filter(member=sub.member)) == {sub, honey}
        honey.refresh_from_db()
        assert honey.cancelled_at is None
        assert run_renewals(_TODAY, _MIN_WEEKS)["created"] == 0

    def test_an_additional_draft_stays_while_the_base_renewal_does(
        self, api_client, sub, honey
    ):
        self._confirm(api_client, create_renewal_draft(sub))
        honey_draft = create_renewal_draft(honey)

        self._cancel(api_client, sub)

        honey.refresh_from_db()
        assert honey.cancelled_at is not None
        honey_draft.refresh_from_db()
        assert self._confirm(api_client, honey_draft).admin_confirmed

    def test_an_additional_draft_stays_on_a_new_base_still_a_draft(
        self, api_client, sub, honey
    ):
        run_renewals(_TODAY, _MIN_WEEKS)
        honey_draft = self._renewal_of(honey)
        new_base = SubscriptionFactory(
            member=sub.member,
            share_type_variation=ShareTypeVariationFactory(
                share_type=sub.share_type_variation.share_type
            ),
            default_delivery_station_day=sub.default_delivery_station_day,
            valid_from=self._RENEWAL_FROM,
            valid_until=datetime.date(2027, 12, 26),
        )

        self._cancel(api_client, sub, _VALID_UNTIL)

        assert set(Subscription.objects.filter(member=sub.member)) == {
            sub,
            honey,
            new_base,
            honey_draft,
        }

    def test_an_additional_draft_goes_with_the_withdrawn_base_renewal(
        self, api_client, sub, honey
    ):
        renewal = self._confirm(api_client, create_renewal_draft(sub))
        create_renewal_draft(honey)

        self._cancel(api_client, sub, cancel_renewal=True)

        assert set(Subscription.objects.filter(member=sub.member)) == {
            sub,
            honey,
            renewal,
        }

    def test_base_and_additional_share_end_with_both_confirmed_renewals(
        self, api_client, sub, honey
    ):
        self._confirm(api_client, create_renewal_draft(sub))
        self._confirm(api_client, create_renewal_draft(honey))

        self._cancel(api_client, sub, cancel_renewal=True)

        subscriptions = Subscription.objects.filter(member=sub.member)
        assert subscriptions.count() == 4
        assert not subscriptions.filter(cancelled_at__isnull=True).exists()
        assert not ShareDelivery.objects.filter(
            subscription__previous_subscription__isnull=False
        ).exists()


@pytest.mark.django_db
class TestConfirmingARenewalOfACancelledTerm:
    """The renewal of a cancelled term can't be confirmed."""

    @pytest.fixture(autouse=True)
    def _frozen_clock(self):
        with time_machine.travel(datetime.datetime(2026, 11, 30, 12, 0), tick=False):
            yield

    @staticmethod
    def _confirm(api_client, draft: Subscription):
        from django.urls import reverse

        return api_client.post(reverse("abos-confirm", kwargs={"pk": draft.pk}))

    def test_it_is_refused(self, api_client, tenant):
        sub = _renewable_sub()
        draft = create_renewal_draft(sub)
        # The service alone leaves the renewal to its caller.
        SubscriptionService().cancel_subscription(
            sub,
            cancelled_by=JasminUserFactory(),
            effective_at=datetime.date(2026, 12, 6),
        )

        resp = self._confirm(api_client, draft)

        assert resp.status_code == 409, resp.data
        assert resp.data["code"] == "subscription.predecessor_cancelled"
        assert resp.data["details"] == {"predecessor": sub.renewal_display_id}
        draft.refresh_from_db()
        assert not draft.admin_confirmed
        assert not ShareDelivery.objects.filter(subscription=draft).exists()

    def test_it_is_confirmed_while_the_term_runs(self, api_client, tenant):
        draft = create_renewal_draft(_renewable_sub())

        resp = self._confirm(api_client, draft)

        assert resp.status_code == 200, resp.data

    def test_linked_terms_of_a_departed_member_are_both_confirmed(
        self, api_client, tenant
    ):
        """Onboarding records terms that already ran, which the member's exit
        has stamped cancelled as drafts."""
        _make_settings(tenant, onboarding_mode=True)
        exit_date = datetime.date(2026, 11, 29)
        member = MemberFactory(
            admin_confirmed=True, entry_date=datetime.date(2020, 3, 2)
        )
        first = _renewable_sub(
            member=member,
            admin_confirmed=False,
            valid_until=datetime.date(2026, 6, 28),
        )
        second = _renewable_sub(
            member=member,
            admin_confirmed=False,
            share_type_variation=first.share_type_variation,
            default_delivery_station_day=first.default_delivery_station_day,
            previous_subscription=first,
            valid_from=datetime.date(2026, 6, 29),
            valid_until=exit_date,
        )
        Member.objects.filter(pk=member.pk).update(
            cancelled_at=timezone.now(), cancelled_effective_at=exit_date
        )
        Subscription.objects.filter(member=member).update(
            cancelled_at=timezone.now(), cancelled_effective_at=F("valid_until")
        )

        for draft in (first, second):
            resp = self._confirm(api_client, draft)
            assert resp.status_code == 200, resp.data
