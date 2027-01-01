"""Tests for basics_viewsets.py — Season, Storage, ShareArticle and Crate CRUD
and filtering, and the active-name rule they share with plots."""

from __future__ import annotations

import datetime
from decimal import Decimal

import pytest
import time_machine
from django.db import IntegrityError, transaction
from django.urls import reverse
from rest_framework import status

from apps.commissioning.models import (
    CrateOrderContent,
    DefaultShareArticleInShare,
    Season,
    ShareArticle,
    ShareArticleNetPrice,
)
from apps.commissioning.tests.factories import (
    CrateFactory,
    CrateNetPriceFactory,
    OrderFactory,
    PlotFactory,
    ResellerFactory,
    SeasonFactory,
    ShareArticleFactory,
    ShareArticleNetPriceFactory,
    ShareContentFactory,
    ShareTypeFactory,
    ShareTypeVariationFactory,
    StorageFactory,
)


# ---------------------------------------------------------------------------
# SeasonViewSet
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestSeasonViewSet:
    URL = reverse("season-list")

    def test_list_empty(self, api_client, tenant):
        resp = api_client.get(self.URL)
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data == []

    def test_list_returns_seasons(self, api_client, tenant):
        SeasonFactory()
        resp = api_client.get(self.URL)
        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 1

    def test_create_season(self, api_client, tenant):
        resp = api_client.post(
            self.URL,
            {
                "valid_from": "2027-01-04",
                "valid_until": "2027-06-27",
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED


@pytest.mark.django_db
class TestSeasonOneOpenConstraint:
    """A partial unique index backstops the global one-open invariant.
    handle_succession closes the predecessor on the normal save() path, so a
    duplicate OPEN season only arises through a bulk path that bypasses it."""

    def test_db_blocks_a_second_open_season(self, tenant):
        SeasonFactory(valid_from=datetime.date(2026, 1, 5), valid_until=None)
        # bulk_create bypasses save()/handle_succession → the DB index must
        # reject the second open (valid_until IS NULL) season.
        with pytest.raises(IntegrityError), transaction.atomic():
            Season.objects.bulk_create(
                [Season(valid_from=datetime.date(2027, 1, 4), valid_until=None)]
            )

    def test_db_allows_open_plus_closed_season(self, tenant):
        # A closed predecessor + one open successor is the normal shape and must
        # stay allowed (the index is partial on valid_until IS NULL).
        SeasonFactory(
            valid_from=datetime.date(2026, 1, 5),
            valid_until=datetime.date(2026, 12, 27),
        )
        SeasonFactory(valid_from=datetime.date(2027, 1, 4), valid_until=None)
        assert Season.objects.filter(valid_until__isnull=True).count() == 1


# ---------------------------------------------------------------------------
# StorageViewSet
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestStorageViewSet:
    URL = reverse("storages-list")

    @pytest.fixture(autouse=True)
    def _clear_seeded_storages(self, tenant):
        # commissioning/migrations/0002 seeds "Kurz" + "Lang" into every
        # tenant schema. These tests assert exact counts, so wipe the
        # seed before each case (rolled back with the test transaction).
        from apps.commissioning.models import Storage

        Storage.objects.all().delete()

    def test_list_empty(self, api_client, tenant):
        resp = api_client.get(self.URL)
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data == []

    def test_list_returns_storages(self, api_client, tenant):
        StorageFactory(is_active=True)
        resp = api_client.get(self.URL)
        assert len(resp.data) == 1

    def test_filter_is_active_true(self, api_client, tenant):
        StorageFactory(is_active=True, name="Active")
        StorageFactory(is_active=False, name="Inactive")
        resp = api_client.get(self.URL, {"is_active": "true"})
        assert len(resp.data) == 1
        assert resp.data[0]["name"] == "Active"

    def test_filter_is_active_false(self, api_client, tenant):
        StorageFactory(is_active=True, name="Active")
        StorageFactory(is_active=False, name="Inactive")
        resp = api_client.get(self.URL, {"is_active": "false"})
        assert len(resp.data) == 1
        assert resp.data[0]["name"] == "Inactive"

    def test_ordered_by_name(self, api_client, tenant):
        StorageFactory(name="Zeta")
        StorageFactory(name="Alpha")
        resp = api_client.get(self.URL)
        names = [s["name"] for s in resp.data]
        assert names == sorted(names)


# ---------------------------------------------------------------------------
# ShareArticleViewSet
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestShareArticleViewSet:
    URL = reverse("share_article-list")

    def test_list_empty(self, api_client, tenant):
        resp = api_client.get(self.URL)
        assert resp.status_code == status.HTTP_200_OK

    def test_list_returns_articles(self, api_client, tenant):
        ShareArticleFactory()
        resp = api_client.get(self.URL)
        assert len(resp.data) >= 1

    def test_filter_is_active(self, api_client, tenant):
        active = ShareArticleFactory(is_active=True)
        inactive = ShareArticleFactory(is_active=False)
        resp = api_client.get(self.URL, {"is_active": "true"})
        ids = {row["id"] for row in resp.data}
        assert str(active.id) in ids
        assert str(inactive.id) not in ids

    def test_is_harvest_share_article_false_does_not_filter(self, api_client, tenant):
        """Flag, not a value filter: ``=true`` narrows to the complexly-planned
        articles, ``=false`` (and absent) leaves the list unrestricted."""
        ShareTypeFactory(share_option="HARVEST_SHARE", needs_complex_planning=True)
        ShareTypeFactory(share_option="HONEY_SHARE", needs_complex_planning=False)
        harvest = ShareArticleFactory(share_option="HARVEST_SHARE")
        honey = ShareArticleFactory(share_option="HONEY_SHARE")

        for raw in ("false", "0"):
            resp = api_client.get(self.URL, {"is_harvest_share_article": raw})
            names = {a["name"] for a in resp.data}
            assert {harvest.name, honey.name} <= names, raw

        resp = api_client.get(self.URL)
        assert {harvest.name, honey.name} <= {a["name"] for a in resp.data}

        resp = api_client.get(self.URL, {"is_harvest_share_article": "true"})
        names = {a["name"] for a in resp.data}
        assert harvest.name in names
        assert honey.name not in names

    def test_get_price_info_false_skips_the_price_annotation(self, api_client, tenant):
        """The price columns are a subquery annotation, so without it they come
        back null — an explicit false must not switch the annotation on."""
        article = ShareArticleFactory()
        ShareArticleNetPriceFactory(
            share_article=article,
            valid_from=datetime.date(2026, 1, 5),
            net_price_for_boxes_kg=Decimal("2.50"),
        )

        for raw in ("false", "0"):
            resp = api_client.get(
                self.URL, {"get_price_info": raw, "price_date": "2026-06-01"}
            )
            row = next(a for a in resp.data if a["id"] == article.id)
            assert row["net_price_for_boxes_kg"] is None, raw

        resp = api_client.get(
            self.URL, {"get_price_info": "true", "price_date": "2026-06-01"}
        )
        row = next(a for a in resp.data if a["id"] == article.id)
        assert Decimal(str(row["net_price_for_boxes_kg"])) == Decimal("2.50")

    def test_is_data_list_false_skips_the_extra_columns(self, api_client, tenant):
        """The per-share-option booleans only exist under the ``is_data_list``
        annotation, so they are absent unless it actually ran."""
        article = ShareArticleFactory(share_option="HARVEST_SHARE")

        for raw in ("false", "0"):
            resp = api_client.get(self.URL, {"is_data_list": raw})
            row = next(a for a in resp.data if a["id"] == article.id)
            assert "harvest_share" not in row, raw

        resp = api_client.get(self.URL, {"is_data_list": "true"})
        row = next(a for a in resp.data if a["id"] == article.id)
        assert row["harvest_share"] is True

    def test_retrieve_returns_article(self, api_client, tenant):
        article = ShareArticleFactory(name="Carrots")
        url = reverse("share_article-detail", kwargs={"pk": article.pk})
        resp = api_client.get(url)
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["name"] == "Carrots"

    def test_retrieve_carries_the_share_option_flags(self, api_client, tenant):
        """A single article's edit form ticks its share options from these, and
        saves the unticked ones as removed."""
        article = ShareArticleFactory(share_option="HARVEST_SHARE")
        url = reverse("share_article-detail", kwargs={"pk": article.pk})
        resp = api_client.get(url)
        assert resp.data["harvest_share"] is True

    @pytest.mark.parametrize(
        ("contact", "name"),
        [
            ({"company_name": "Orchard Co", "first_name": "Ada"}, "Orchard Co"),
            (
                {"company_name": "", "first_name": "Ada", "last_name": "Field"},
                "Ada Field",
            ),
            (
                {"company_name": None, "first_name": None, "last_name": "Field"},
                "Field",
            ),
            (
                {"company_name": None, "first_name": None, "last_name": None},
                None,
            ),
        ],
    )
    def test_the_supplier_is_listed_by_the_contacts_name(
        self, api_client, tenant, contact, name
    ):
        seller = ResellerFactory(
            is_seller=True,
            **{f"contact__{field}": value for field, value in contact.items()},
            contact__email="supplier@example.com",
        )
        article = ShareArticleFactory(is_purchased=True, seller_1=seller)

        resp = api_client.get(self.URL, {"is_data_list": "true"})

        row = next(a for a in resp.data if a["id"] == article.id)
        assert row["seller_1"] == seller.pk
        assert row["seller_1_name"] == name == seller.contact.name

    def test_the_supplier_can_be_set_and_cleared(self, api_client, tenant):
        seller = ResellerFactory(is_seller=True, contact__company_name="Orchard Co")
        article = ShareArticleFactory(is_purchased=True)
        url = reverse("share_article-detail", kwargs={"pk": article.pk})

        resp = api_client.patch(url, {"seller_1": seller.pk}, format="json")
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["seller_1_name"] == "Orchard Co"

        resp = api_client.patch(url, {"seller_1": None}, format="json")
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["seller_1"] is None
        assert resp.data["seller_1_name"] is None

    def test_partial_update_changes_name(self, api_client, tenant):
        """ShareArticleViewSet has a custom ``update`` method that splits
        share_option_list assignment off — the field-set update path needs
        a happy-path test."""
        article = ShareArticleFactory(name="OldName")
        url = reverse("share_article-detail", kwargs={"pk": article.pk})
        resp = api_client.patch(url, {"name": "NewName"}, format="json")
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["name"] == "NewName"
        article.refresh_from_db()
        assert article.name == "NewName"

    def test_patch_without_share_option_list_keeps_the_options(
        self, api_client, tenant
    ):
        """The option assignment blanks all three columns before writing the
        list back, so a PATCH that never mentions ``share_option_list`` must
        leave the stored options alone."""
        article = ShareArticleFactory(
            share_option="HARVEST_SHARE", share_option2="HONEY_SHARE"
        )
        url = reverse("share_article-detail", kwargs={"pk": article.pk})

        resp = api_client.patch(url, {"name": "Renamed"}, format="json")

        assert resp.status_code == status.HTTP_200_OK
        article.refresh_from_db()
        assert article.name == "Renamed"
        assert article.share_option == "HARVEST_SHARE"
        assert article.share_option2 == "HONEY_SHARE"

    def test_patch_with_share_option_list_replaces_the_options(
        self, api_client, tenant
    ):
        article = ShareArticleFactory(
            share_option="HARVEST_SHARE", share_option2="HONEY_SHARE"
        )
        url = reverse("share_article-detail", kwargs={"pk": article.pk})

        resp = api_client.patch(
            url, {"share_option_list": ["CHICKEN_SHARE"]}, format="json"
        )

        assert resp.status_code == status.HTTP_200_OK
        article.refresh_from_db()
        assert article.share_option == "CHICKEN_SHARE"
        assert article.share_option2 is None

    def test_patch_with_empty_share_option_list_clears_the_options(
        self, api_client, tenant
    ):
        """An explicit empty list still clears — only an ABSENT key is spared."""
        article = ShareArticleFactory(share_option="HARVEST_SHARE")
        url = reverse("share_article-detail", kwargs={"pk": article.pk})

        resp = api_client.patch(url, {"share_option_list": []}, format="json")

        assert resp.status_code == status.HTTP_200_OK
        article.refresh_from_db()
        assert article.share_option is None

    def test_create_article(self, api_client, tenant):
        """Custom ``create`` writes the row + reads it back through the
        get_queryset-annotated form — exercises the round-trip."""
        resp = api_client.post(
            self.URL,
            {
                "name": "Beets",
                "default_movement_unit": "KG",
                "is_active": True,
                "share_option": "HARVEST_SHARE",
                "share_option_list": ["HARVEST_SHARE"],
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED
        assert resp.data["name"] == "Beets"

    def test_a_null_packing_station_keeps_the_stored_one(self, api_client, tenant):
        """A tab of an older release sends null for an article it loaded without
        a packing station; the update goes through and the station stays."""
        article = ShareArticleFactory(name="OldName", default_packing_station=2)
        url = reverse("share_article-detail", kwargs={"pk": article.pk})

        resp = api_client.patch(
            url, {"name": "NewName", "default_packing_station": None}, format="json"
        )

        assert resp.status_code == status.HTTP_200_OK
        article.refresh_from_db()
        assert article.name == "NewName"
        assert article.default_packing_station == 2

    def test_a_new_article_with_a_null_packing_station_starts_at_the_first(
        self, api_client, tenant
    ):
        resp = api_client.post(
            self.URL,
            {
                "name": "Chard",
                "default_movement_unit": "KG",
                "is_active": True,
                "share_option": "HARVEST_SHARE",
                "share_option_list": ["HARVEST_SHARE"],
                "default_packing_station": None,
            },
            format="json",
        )

        assert resp.status_code == status.HTTP_201_CREATED
        assert resp.data["default_packing_station"] == 1

    def test_delete_article(self, api_client, tenant):
        article = ShareArticleFactory()
        url = reverse("share_article-detail", kwargs={"pk": article.pk})
        resp = api_client.delete(url)
        assert resp.status_code == status.HTTP_204_NO_CONTENT
        from apps.commissioning.models import ShareArticle

        assert not ShareArticle.objects.filter(pk=article.pk).exists()

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("name", "Renamed"),
            ("default_movement_unit", "PCS"),
            ("is_purchased", True),
            ("organic_status", "organic"),
        ],
    )
    def test_a_used_article_keeps_what_its_rows_read_from_it(
        self, api_client, tenant, field, value
    ):
        article = ShareArticleFactory(
            name="Carrots",
            default_movement_unit="KG",
            is_purchased=False,
            organic_status="conventional",
        )
        ShareContentFactory(share_article=article)
        url = reverse("share_article-detail", kwargs={"pk": article.pk})

        resp = api_client.patch(url, {field: value}, format="json")

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "share_article.field_locked"
        assert resp.data["field"] == field
        article.refresh_from_db()
        assert getattr(article, field) != value

    def test_a_used_article_takes_other_changes_beside_its_unchanged_name(
        self, api_client, tenant
    ):
        article = ShareArticleFactory(name="Carrots", description="")
        ShareContentFactory(share_article=article)
        url = reverse("share_article-detail", kwargs={"pk": article.pk})

        resp = api_client.patch(
            url, {"name": "Carrots", "description": "Orange"}, format="json"
        )

        assert resp.status_code == status.HTTP_200_OK
        article.refresh_from_db()
        assert article.description == "Orange"

    def test_the_list_lets_delete_exactly_what_the_lock_leaves_free(
        self, api_client, tenant
    ):
        used = ShareArticleFactory()
        ShareContentFactory(share_article=used)
        priced = ShareArticleNetPriceFactory().share_article

        resp = api_client.get(self.URL)

        rows = {row["id"]: row for row in resp.data}
        assert rows[used.pk]["in_use"] is True
        assert rows[used.pk]["can_be_deleted"] is False
        assert rows[priced.pk]["in_use"] is False
        assert rows[priced.pk]["can_be_deleted"] is True


@pytest.mark.django_db
class TestShareArticleTwins:
    """Two active articles may not share a name, ignoring upper and lower case,
    a movement unit and the bought-in flag, nor an article number; inactive
    ones may."""

    URL = reverse("share_article-list")

    def _post(self, api_client, **fields):
        return api_client.post(
            self.URL,
            {"default_movement_unit": "KG", "is_active": True, **fields},
            format="json",
        )

    def test_a_new_article_with_another_articles_name_in_other_case_is_refused(
        self, api_client, tenant
    ):
        ShareArticleFactory(name="Carrots", default_movement_unit="KG")

        resp = self._post(api_client, name="carrots")

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "share_article.already_exists"
        assert ShareArticle.objects.filter(name__iexact="carrots").count() == 1

    @pytest.mark.parametrize(
        "fields",
        [
            {"default_movement_unit": "PCS"},
            {"is_purchased": True},
        ],
    )
    def test_the_same_name_in_another_unit_or_bought_in_is_another_article(
        self, api_client, tenant, fields
    ):
        ShareArticleFactory(name="Carrots", default_movement_unit="KG")

        resp = self._post(api_client, name="Carrots", **fields)

        assert resp.status_code == status.HTTP_201_CREATED

    def test_a_change_that_makes_an_article_another_ones_twin_is_refused(
        self, api_client, tenant
    ):
        ShareArticleFactory(name="Carrots", is_purchased=False)
        bought = ShareArticleFactory(name="Carrots", is_purchased=True)
        url = reverse("share_article-detail", kwargs={"pk": bought.pk})

        resp = api_client.patch(url, {"is_purchased": False}, format="json")

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "share_article.already_exists"
        bought.refresh_from_db()
        assert bought.is_purchased is True

    def test_a_successor_takes_the_name_of_a_deactivated_article(
        self, api_client, tenant
    ):
        ShareArticleFactory(name="Salad", default_movement_unit="PCS", is_active=False)

        resp = self._post(api_client, name="Salad", default_movement_unit="PCS")

        assert resp.status_code == status.HTTP_201_CREATED

    def test_a_successor_takes_the_number_of_a_deactivated_article(
        self, api_client, tenant
    ):
        ShareArticleFactory(name="Salad", article_number="SA-1", is_active=False)

        resp = self._post(api_client, name="Salad", article_number="SA-1")

        assert resp.status_code == status.HTTP_201_CREATED

    def test_two_active_articles_never_share_a_number(self, api_client, tenant):
        ShareArticleFactory(name="Salad", article_number="SA-1")

        resp = self._post(api_client, name="Carrots", article_number="SA-1")

        assert resp.status_code == status.HTTP_400_BAD_REQUEST, resp.data
        assert resp.data["code"] == "data.value_taken"
        assert resp.data["field"] == "article_number"
        assert ShareArticle.objects.filter(article_number="SA-1").count() == 1

    def test_reactivating_an_article_waits_for_its_successor_to_go(
        self, api_client, tenant
    ):
        old = ShareArticleFactory(
            name="Salad", default_movement_unit="PCS", is_active=False
        )
        successor = ShareArticleFactory(name="Salad", default_movement_unit="PCS")
        old_url = reverse("share_article-detail", kwargs={"pk": old.pk})

        refused = api_client.patch(old_url, {"is_active": True}, format="json")

        assert refused.status_code == status.HTTP_409_CONFLICT
        assert refused.data["code"] == "share_article.already_exists"
        old.refresh_from_db()
        assert old.is_active is False

        successor_url = reverse("share_article-detail", kwargs={"pk": successor.pk})
        api_client.patch(successor_url, {"is_active": False}, format="json")
        resp = api_client.patch(old_url, {"is_active": True}, format="json")

        assert resp.status_code == status.HTTP_200_OK
        old.refresh_from_db()
        assert old.is_active is True

    def test_an_inactive_twin_of_an_active_article_stays_editable(
        self, api_client, tenant
    ):
        old = ShareArticleFactory(
            name="Salad", default_movement_unit="PCS", is_active=False
        )
        ShareArticleFactory(name="Salad", default_movement_unit="PCS")
        url = reverse("share_article-detail", kwargs={"pk": old.pk})

        resp = api_client.patch(url, {"description": "Last year's"}, format="json")

        assert resp.status_code == status.HTTP_200_OK

    def test_the_database_refuses_an_active_twin_written_past_the_serializer(
        self, tenant
    ):
        ShareArticleFactory(name="Carrots", default_movement_unit="KG")

        with pytest.raises(IntegrityError), transaction.atomic():
            ShareArticle.objects.create(name="CARROTS", default_movement_unit="KG")

    def test_the_database_keeps_inactive_twins(self, tenant):
        ShareArticleFactory(name="Carrots", default_movement_unit="KG", is_active=False)
        ShareArticleFactory(name="carrots", default_movement_unit="KG", is_active=False)

        ShareArticle.objects.create(name="CARROTS", default_movement_unit="KG")

        assert ShareArticle.objects.filter(name__iexact="carrots").count() == 3


# ---------------------------------------------------------------------------
# StorageViewSet — edit/delete CRUD
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestStorageViewSetEditDelete:
    def test_retrieve(self, api_client, tenant):
        storage = StorageFactory(name="Cold Room A")
        url = reverse("storages-detail", kwargs={"pk": storage.pk})
        resp = api_client.get(url)
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["name"] == "Cold Room A"

    def test_partial_update(self, api_client, tenant):
        storage = StorageFactory(name="Initial")
        url = reverse("storages-detail", kwargs={"pk": storage.pk})
        resp = api_client.patch(url, {"name": "Renamed"}, format="json")
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["name"] == "Renamed"

    def test_delete(self, api_client, tenant):
        from apps.commissioning.models import Storage

        storage = StorageFactory()
        url = reverse("storages-detail", kwargs={"pk": storage.pk})
        resp = api_client.delete(url)
        assert resp.status_code == status.HTTP_204_NO_CONTENT
        assert not Storage.objects.filter(pk=storage.pk).exists()


# ---------------------------------------------------------------------------
# CrateViewSet — list / edit / delete CRUD
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestCrateViewSet:
    URL = reverse("crates-list")

    def test_list_empty(self, api_client, tenant):
        from apps.commissioning.models import Crate

        Crate.objects.all().delete()
        resp = api_client.get(self.URL)
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data == []

    def test_list_returns_crates(self, api_client, tenant):
        from apps.commissioning.tests.factories import CrateFactory

        CrateFactory(name="EuroBox")
        resp = api_client.get(self.URL)
        names = [c["name"] for c in resp.data]
        assert "EuroBox" in names

    @time_machine.travel(datetime.datetime(2026, 12, 30, 12, 0), tick=False)
    def test_prices_at_the_given_date(self, api_client, tenant):
        """A document of a past week takes the crate price of its own date;
        without a date the list prices at today."""
        from apps.commissioning.tests.factories import CrateNetPriceFactory

        old_price = CrateNetPriceFactory(price=Decimal("1.50"), tax_rate=Decimal("19"))
        CrateNetPriceFactory(
            crate=old_price.crate,
            price=Decimal("2.00"),
            tax_rate=Decimal("20"),
            valid_from=datetime.date(2026, 12, 28),
        )

        def priced(**params):
            resp = api_client.get(self.URL, {"get_price_info": "true", **params})
            [row] = [c for c in resp.data if c["id"] == old_price.crate_id]
            return row["price"], row["tax_rate"]

        assert priced(price_date="2026-12-17") == ("1.50", "19.00")
        assert priced() == ("2.00", "20.00")

    def test_partial_update(self, api_client, tenant):
        from apps.commissioning.tests.factories import CrateFactory

        crate = CrateFactory(name="OldCrate")
        url = reverse("crates-detail", kwargs={"pk": crate.pk})
        resp = api_client.patch(url, {"name": "NewCrate"}, format="json")
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["name"] == "NewCrate"

    def test_delete(self, api_client, tenant):
        from apps.commissioning.models import Crate
        from apps.commissioning.tests.factories import CrateFactory

        crate = CrateFactory()
        url = reverse("crates-detail", kwargs={"pk": crate.pk})
        resp = api_client.delete(url)
        assert resp.status_code == status.HTTP_204_NO_CONTENT
        assert not Crate.objects.filter(pk=crate.pk).exists()


@pytest.mark.django_db
class TestCrateNameLock:
    """A crate's name stays once rows use it: delivery notes and invoices read
    it from the crate."""

    def _put_in_use(self, crate):
        CrateOrderContent.objects.create(
            order=OrderFactory(),
            crate_type=crate,
            amount=1,
            price_per_unit=Decimal("2.50"),
            tax_rate=Decimal("19.00"),
        )

    def test_a_used_crate_keeps_its_name(self, api_client, tenant):
        crate = CrateFactory(name="Euro box")
        self._put_in_use(crate)
        url = reverse("crates-detail", kwargs={"pk": crate.pk})

        resp = api_client.patch(url, {"name": "Euro crate"}, format="json")

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "crate.field_locked"
        assert resp.data["field"] == "name"
        crate.refresh_from_db()
        assert crate.name == "Euro box"

    def test_a_used_crate_takes_other_changes_beside_its_unchanged_name(
        self, api_client, tenant
    ):
        crate = CrateFactory(name="Euro box")
        self._put_in_use(crate)
        url = reverse("crates-detail", kwargs={"pk": crate.pk})

        resp = api_client.patch(
            url, {"name": "Euro box", "short_name": "EB"}, format="json"
        )

        assert resp.status_code == status.HTTP_200_OK
        crate.refresh_from_db()
        assert crate.short_name == "EB"

    def test_a_crate_with_only_its_prices_can_be_renamed(self, api_client, tenant):
        crate = CrateNetPriceFactory().crate
        url = reverse("crates-detail", kwargs={"pk": crate.pk})

        resp = api_client.patch(url, {"name": "Euro crate"}, format="json")

        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["in_use"] is False

    def test_the_list_lets_delete_exactly_the_crates_not_in_use(
        self, api_client, tenant
    ):
        used = CrateFactory()
        self._put_in_use(used)
        priced = CrateNetPriceFactory().crate

        resp = api_client.get(reverse("crates-list"))

        rows = {row["id"]: row for row in resp.data}
        assert rows[used.pk]["in_use"] is True
        assert rows[used.pk]["can_be_deleted"] is False
        assert rows[priced.pk]["in_use"] is False
        assert rows[priced.pk]["can_be_deleted"] is True


# The lists whose active records the office tells apart by name alone.
NAMED_LISTS = [
    pytest.param(CrateFactory, "crates", "crate.already_exists", id="crates"),
    pytest.param(StorageFactory, "storages", "storage.already_exists", id="storages"),
    pytest.param(PlotFactory, "plots", "plot.already_exists", id="plots"),
]


@pytest.mark.django_db
@pytest.mark.parametrize(("factory", "basename", "code"), NAMED_LISTS)
class TestActiveNameTwins:
    """Two active crates, storages or plots may not share a name, ignoring
    upper and lower case; inactive ones may."""

    def test_a_new_one_named_like_an_active_one_in_other_case_is_refused(
        self, api_client, tenant, factory, basename, code
    ):
        factory(name="North")

        resp = api_client.post(
            reverse(f"{basename}-list"),
            {"name": "NORTH", "is_active": True},
            format="json",
        )

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == code
        model = factory._meta.model
        assert model.objects.filter(name__iexact="north").count() == 1

    def test_a_rename_onto_an_active_ones_name_is_refused(
        self, api_client, tenant, factory, basename, code
    ):
        factory(name="North")
        other = factory(name="South")
        url = reverse(f"{basename}-detail", kwargs={"pk": other.pk})

        resp = api_client.patch(url, {"name": "north"}, format="json")

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == code
        other.refresh_from_db()
        assert other.name == "South"

    def test_a_successor_takes_the_name_of_a_deactivated_one(
        self, api_client, tenant, factory, basename, code
    ):
        factory(name="North", is_active=False)

        resp = api_client.post(
            reverse(f"{basename}-list"),
            {"name": "North", "is_active": True},
            format="json",
        )

        assert resp.status_code == status.HTTP_201_CREATED

    def test_reactivating_one_waits_for_its_successor_to_go(
        self, api_client, tenant, factory, basename, code
    ):
        old = factory(name="North", is_active=False)
        successor = factory(name="North")
        old_url = reverse(f"{basename}-detail", kwargs={"pk": old.pk})

        refused = api_client.patch(old_url, {"is_active": True}, format="json")

        assert refused.status_code == status.HTTP_409_CONFLICT
        assert refused.data["code"] == code
        old.refresh_from_db()
        assert old.is_active is False

        successor_url = reverse(f"{basename}-detail", kwargs={"pk": successor.pk})
        api_client.patch(successor_url, {"is_active": False}, format="json")
        resp = api_client.patch(old_url, {"is_active": True}, format="json")

        assert resp.status_code == status.HTTP_200_OK

    def test_the_database_refuses_an_active_twin_written_past_the_serializer(
        self, tenant, factory, basename, code
    ):
        factory(name="North")

        with pytest.raises(IntegrityError), transaction.atomic():
            factory._meta.model.objects.create(name="NORTH")

    def test_the_database_keeps_inactive_twins(self, tenant, factory, basename, code):
        factory(name="North", is_active=False)
        factory(name="north", is_active=False)

        factory._meta.model.objects.create(name="NORTH")

        assert factory._meta.model.objects.filter(name__iexact="north").count() == 3


# ---------------------------------------------------------------------------
# DefaultShareArticleInShareViewSet
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestDefaultShareArticleInShareViewSet:
    URL = reverse("default_share_articles_in_share-list")
    BULK_URL = reverse("default_share_articles_in_share-bulk-upsert")

    # ---- list / filter ---------------------------------------------------
    def test_list_empty(self, api_client, tenant):
        resp = api_client.get(self.URL)
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data == []

    def test_list_returns_rows(self, api_client, tenant):
        DefaultShareArticleInShare.objects.create(
            share_article=ShareArticleFactory(),
            share_type_variation=ShareTypeVariationFactory(),
            quantity=Decimal("1.500"),
            unit="KG",
        )
        resp = api_client.get(self.URL)
        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 1
        row = resp.data[0]
        # read-only annotations from the serializer
        assert "share_article_name" in row
        assert "share_type_variation_size" in row
        assert "share_type_id" in row

    def test_filter_by_share_article(self, api_client, tenant):
        wanted_article = ShareArticleFactory()
        other_article = ShareArticleFactory()
        DefaultShareArticleInShare.objects.create(
            share_article=wanted_article,
            share_type_variation=ShareTypeVariationFactory(),
            quantity=Decimal("1.000"),
            unit="KG",
        )
        DefaultShareArticleInShare.objects.create(
            share_article=other_article,
            share_type_variation=ShareTypeVariationFactory(),
            quantity=Decimal("2.000"),
            unit="KG",
        )
        resp = api_client.get(self.URL, {"share_article": wanted_article.pk})
        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 1
        assert resp.data[0]["share_article"] == wanted_article.pk

    def test_filter_by_share_type_variation(self, api_client, tenant):
        wanted_variation = ShareTypeVariationFactory()
        other_variation = ShareTypeVariationFactory()
        article = ShareArticleFactory()
        DefaultShareArticleInShare.objects.create(
            share_article=article,
            share_type_variation=wanted_variation,
            quantity=Decimal("1.000"),
            unit="KG",
        )
        DefaultShareArticleInShare.objects.create(
            share_article=ShareArticleFactory(),
            share_type_variation=other_variation,
            quantity=Decimal("2.000"),
            unit="KG",
        )
        resp = api_client.get(self.URL, {"share_type_variation": wanted_variation.pk})
        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 1
        assert resp.data[0]["share_type_variation"] == wanted_variation.pk

    def test_filter_by_share_type(self, api_client, tenant):
        wanted_type = ShareTypeFactory()
        other_type = ShareTypeFactory(share_option="CHICKEN_SHARE")
        wanted_variation = ShareTypeVariationFactory(share_type=wanted_type)
        other_variation = ShareTypeVariationFactory(share_type=other_type)
        DefaultShareArticleInShare.objects.create(
            share_article=ShareArticleFactory(),
            share_type_variation=wanted_variation,
            quantity=Decimal("1.000"),
            unit="KG",
        )
        DefaultShareArticleInShare.objects.create(
            share_article=ShareArticleFactory(),
            share_type_variation=other_variation,
            quantity=Decimal("2.000"),
            unit="KG",
        )
        resp = api_client.get(self.URL, {"share_type": wanted_type.pk})
        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 1
        assert resp.data[0]["share_type_id"] == wanted_type.pk

    # ---- CRUD -----------------------------------------------------------
    def test_create_stores_the_article_unit(self, api_client, tenant):
        article = ShareArticleFactory(default_movement_unit="KG")
        variation = ShareTypeVariationFactory()
        resp = api_client.post(
            self.URL,
            {
                "share_article": article.pk,
                "share_type_variation": variation.pk,
                "quantity": "2.500",
                "unit": "PCS",
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED
        assert DefaultShareArticleInShare.objects.count() == 1
        row = DefaultShareArticleInShare.objects.first()
        assert row.share_article_id == article.pk
        assert row.share_type_variation_id == variation.pk
        assert row.quantity == Decimal("2.500")
        assert row.unit == "KG"

    def test_update(self, api_client, tenant):
        row = DefaultShareArticleInShare.objects.create(
            share_article=ShareArticleFactory(),
            share_type_variation=ShareTypeVariationFactory(),
            quantity=Decimal("1.000"),
            unit="KG",
        )
        url = reverse("default_share_articles_in_share-detail", kwargs={"pk": row.pk})
        resp = api_client.patch(url, {"quantity": "9.999"}, format="json")
        assert resp.status_code == status.HTTP_200_OK
        row.refresh_from_db()
        assert row.quantity == Decimal("9.999")

    def test_a_new_article_unit_clears_its_default_amounts(self, api_client, tenant):
        article = ShareArticleFactory(default_movement_unit="KG")
        other = ShareArticleFactory(default_movement_unit="KG")
        for share_article in (article, other):
            DefaultShareArticleInShare.objects.create(
                share_article=share_article,
                share_type_variation=ShareTypeVariationFactory(),
                quantity=Decimal("1.000"),
                unit="KG",
            )

        resp = api_client.patch(
            reverse("share_article-detail", args=[article.pk]),
            {"default_movement_unit": "PCS"},
            format="json",
        )

        assert resp.status_code == status.HTTP_200_OK
        assert not DefaultShareArticleInShare.objects.filter(
            share_article=article
        ).exists()
        assert DefaultShareArticleInShare.objects.filter(share_article=other).exists()

    def test_the_same_article_unit_keeps_its_default_amounts(self, api_client, tenant):
        article = ShareArticleFactory(default_movement_unit="KG")
        DefaultShareArticleInShare.objects.create(
            share_article=article,
            share_type_variation=ShareTypeVariationFactory(),
            quantity=Decimal("1.000"),
            unit="KG",
        )

        resp = api_client.patch(
            reverse("share_article-detail", args=[article.pk]),
            {"default_movement_unit": "KG", "kg_per_piece_M": "0.200"},
            format="json",
        )

        assert resp.status_code == status.HTTP_200_OK
        assert DefaultShareArticleInShare.objects.filter(share_article=article).exists()

    def test_delete(self, api_client, tenant):
        row = DefaultShareArticleInShare.objects.create(
            share_article=ShareArticleFactory(),
            share_type_variation=ShareTypeVariationFactory(),
            quantity=Decimal("1.000"),
            unit="KG",
        )
        url = reverse("default_share_articles_in_share-detail", kwargs={"pk": row.pk})
        resp = api_client.delete(url)
        assert resp.status_code == status.HTTP_204_NO_CONTENT
        assert not DefaultShareArticleInShare.objects.filter(pk=row.pk).exists()

    # ---- bulk_upsert ----------------------------------------------------
    def test_bulk_upsert_creates_new_entries(self, api_client, tenant):
        article = ShareArticleFactory(default_movement_unit="KG")
        v1 = ShareTypeVariationFactory()
        v2 = ShareTypeVariationFactory()
        resp = api_client.post(
            self.BULK_URL,
            {
                "share_article": article.pk,
                "entries": [
                    {"share_type_variation": v1.pk, "quantity": "1.500"},
                    {"share_type_variation": v2.pk, "quantity": "0.250"},
                ],
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        assert (
            DefaultShareArticleInShare.objects.filter(share_article=article).count()
            == 2
        )
        assert len(resp.data) == 2

    def test_bulk_upsert_updates_existing(self, api_client, tenant):
        article = ShareArticleFactory(default_movement_unit="KG")
        variation = ShareTypeVariationFactory()
        DefaultShareArticleInShare.objects.create(
            share_article=article,
            share_type_variation=variation,
            quantity=Decimal("1.000"),
            unit="KG",
        )
        resp = api_client.post(
            self.BULK_URL,
            {
                "share_article": article.pk,
                "entries": [
                    {"share_type_variation": variation.pk, "quantity": "5.000"},
                ],
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        rows = DefaultShareArticleInShare.objects.filter(share_article=article)
        assert rows.count() == 1
        assert rows.first().quantity == Decimal("5.000")

    def test_bulk_upsert_deletes_when_quantity_null(self, api_client, tenant):
        article = ShareArticleFactory(default_movement_unit="KG")
        variation = ShareTypeVariationFactory()
        DefaultShareArticleInShare.objects.create(
            share_article=article,
            share_type_variation=variation,
            quantity=Decimal("1.000"),
            unit="KG",
        )
        resp = api_client.post(
            self.BULK_URL,
            {
                "share_article": article.pk,
                "entries": [
                    {"share_type_variation": variation.pk, "quantity": None},
                ],
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        assert not DefaultShareArticleInShare.objects.filter(
            share_article=article
        ).exists()

    def test_bulk_upsert_deletes_when_quantity_zero(self, api_client, tenant):
        article = ShareArticleFactory(default_movement_unit="KG")
        variation = ShareTypeVariationFactory()
        DefaultShareArticleInShare.objects.create(
            share_article=article,
            share_type_variation=variation,
            quantity=Decimal("1.000"),
            unit="KG",
        )
        resp = api_client.post(
            self.BULK_URL,
            {
                "share_article": article.pk,
                "entries": [
                    {"share_type_variation": variation.pk, "quantity": "0"},
                ],
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        assert not DefaultShareArticleInShare.objects.filter(
            share_article=article
        ).exists()

    @pytest.mark.parametrize("sent_unit", [None, "", "PCS", "PIECE"])
    def test_bulk_upsert_stores_the_article_unit(self, api_client, tenant, sent_unit):
        """An older client may still send a unit; the amount is always meant in
        the article's own unit, so it is ignored."""
        article = ShareArticleFactory(default_movement_unit="KG")
        variation = ShareTypeVariationFactory()
        entry = {"share_type_variation": variation.pk, "quantity": "1.000"}
        if sent_unit is not None:
            entry["unit"] = sent_unit
        resp = api_client.post(
            self.BULK_URL,
            {"share_article": article.pk, "entries": [entry]},
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        row = DefaultShareArticleInShare.objects.get(share_article=article)
        assert row.unit == "KG"

    def test_bulk_upsert_moves_an_amount_into_the_article_unit(
        self, api_client, tenant
    ):
        article = ShareArticleFactory(default_movement_unit="KG")
        variation = ShareTypeVariationFactory()
        DefaultShareArticleInShare.objects.create(
            share_article=article,
            share_type_variation=variation,
            quantity=Decimal("4.000"),
            unit="PCS",
        )
        resp = api_client.post(
            self.BULK_URL,
            {
                "share_article": article.pk,
                "entries": [
                    {"share_type_variation": variation.pk, "quantity": "1.000"},
                ],
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        row = DefaultShareArticleInShare.objects.get(share_article=article)
        assert (row.quantity, row.unit) == (Decimal("1.000"), "KG")

    def test_bulk_upsert_returns_only_rows_for_share_article(self, api_client, tenant):
        article = ShareArticleFactory(default_movement_unit="KG")
        other_article = ShareArticleFactory(default_movement_unit="KG")
        variation = ShareTypeVariationFactory()
        # pre-existing row for a different article should not appear
        DefaultShareArticleInShare.objects.create(
            share_article=other_article,
            share_type_variation=variation,
            quantity=Decimal("3.000"),
            unit="KG",
        )
        resp = api_client.post(
            self.BULK_URL,
            {
                "share_article": article.pk,
                "entries": [
                    {"share_type_variation": variation.pk, "quantity": "1.000"},
                ],
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK
        assert len(resp.data) == 1
        assert resp.data[0]["share_article"] == article.pk

    def test_bulk_upsert_share_article_not_found_returns_404(self, api_client, tenant):
        resp = api_client.post(
            self.BULK_URL,
            {
                "share_article": "does-not-exist",
                "entries": [],
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND

    def test_bulk_upsert_validation_error_for_missing_entries(self, api_client, tenant):
        article = ShareArticleFactory()
        resp = api_client.post(
            self.BULK_URL,
            {"share_article": article.pk},
            format="json",
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_bulk_upsert_unknown_variation_returns_404(self, api_client, tenant):
        article = ShareArticleFactory(default_movement_unit="KG")
        resp = api_client.post(
            self.BULK_URL,
            {
                "share_article": article.pk,
                "entries": [
                    {
                        "share_type_variation": "does-not-exist",
                        "quantity": "1.000",
                    },
                ],
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND
        assert resp.data["code"] == "share_type_variation.not_found"
        assert not DefaultShareArticleInShare.objects.filter(
            share_article=article
        ).exists()

    def test_bulk_upsert_tolerates_an_unknown_variation_on_the_delete_branch(
        self, api_client, tenant
    ):
        """A null quantity means "remove this cell", and removing a cell whose
        variation is gone is a no-op. The grid sends one entry per variation it
        has loaded, so a stale id among the cleared cells must still leave the
        rest of the row saved."""
        article = ShareArticleFactory(default_movement_unit="KG")
        variation = ShareTypeVariationFactory()
        resp = api_client.post(
            self.BULK_URL,
            {
                "share_article": article.pk,
                "entries": [
                    {"share_type_variation": "does-not-exist", "quantity": None},
                    {"share_type_variation": variation.pk, "quantity": "2.000"},
                ],
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_200_OK, resp.data
        row = DefaultShareArticleInShare.objects.get(share_article=article)
        assert row.share_type_variation_id == variation.pk
        assert row.quantity == Decimal("2.000")

    def test_bulk_upsert_names_every_unknown_variation(self, api_client, tenant):
        """The existence check is batched, so one round-trip reports them all."""
        article = ShareArticleFactory(default_movement_unit="KG")
        known = ShareTypeVariationFactory()
        resp = api_client.post(
            self.BULK_URL,
            {
                "share_article": article.pk,
                "entries": [
                    {"share_type_variation": known.pk, "quantity": "1.000"},
                    {"share_type_variation": "missing-a", "quantity": "1.000"},
                    {"share_type_variation": "missing-b", "quantity": "1.000"},
                ],
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND
        assert resp.data["details"]["share_type_variation"] == [
            "missing-a",
            "missing-b",
        ]

    # ---- permissions ----------------------------------------------------
    def test_member_user_cannot_write(self, anon_client, member_user, tenant):
        anon_client.force_authenticate(user=member_user)
        resp = anon_client.post(
            self.URL,
            {
                "share_article": ShareArticleFactory().pk,
                "share_type_variation": ShareTypeVariationFactory().pk,
                "quantity": "1.000",
                "unit": "KG",
            },
            format="json",
        )
        assert resp.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )
        assert DefaultShareArticleInShare.objects.count() == 0

    def test_anonymous_cannot_list(self, anon_client, tenant):
        resp = anon_client.get(self.URL)
        assert resp.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )


# ---------------------------------------------------------------------------
# ShareArticleNetPriceViewSet — deletability
# ---------------------------------------------------------------------------
URL_SHARE_ARTICLE_NET_PRICE = reverse("share_article_net_price-list")


@pytest.mark.django_db
class TestShareArticleNetPriceFiltering:
    """``share_article`` / ``current`` / ``active_at_date`` on the list."""

    @staticmethod
    def _price_window(article):
        closed = ShareArticleNetPriceFactory(
            share_article=article,
            valid_from=datetime.date(2026, 1, 5),
            valid_until=datetime.date(2026, 5, 31),
        )
        open_ended = ShareArticleNetPriceFactory(
            share_article=article,
            valid_from=datetime.date(2026, 6, 1),
            valid_until=None,
        )
        return closed, open_ended

    def test_filter_by_share_article(self, api_client, tenant):
        wanted = ShareArticleNetPriceFactory()
        other = ShareArticleNetPriceFactory()

        resp = api_client.get(
            URL_SHARE_ARTICLE_NET_PRICE,
            {"share_article": str(wanted.share_article_id)},
        )

        assert resp.status_code == status.HTTP_200_OK
        returned = {row["id"] for row in resp.data}
        assert wanted.id in returned
        assert other.id not in returned

    def test_current_returns_only_the_open_ended_price(self, api_client, tenant):
        article = ShareArticleFactory()
        closed, open_ended = self._price_window(article)

        resp = api_client.get(
            URL_SHARE_ARTICLE_NET_PRICE,
            {"share_article": str(article.id), "current": "true"},
        )

        assert [row["id"] for row in resp.data] == [open_ended.id]
        assert closed.id not in {row["id"] for row in resp.data}

    def test_active_at_date_supersedes_current(self, api_client, tenant):
        """``active_at_date`` already selects a point in time, so the
        open-ended-only filter does not narrow it further."""
        article = ShareArticleFactory()
        closed, open_ended = self._price_window(article)

        resp = api_client.get(
            URL_SHARE_ARTICLE_NET_PRICE,
            {
                "share_article": str(article.id),
                "current": "true",
                "active_at_date": "2026-03-02",
            },
        )

        assert [row["id"] for row in resp.data] == [closed.id]
        assert open_ended.id not in {row["id"] for row in resp.data}

    def test_is_extra_narrows_to_the_prices_of_one_kind_of_article(
        self, api_client, tenant
    ):
        regular = ShareArticleNetPriceFactory()
        extra = ShareArticleNetPriceFactory(
            share_article=ShareArticleFactory(
                is_extra=True, default_movement_unit="PCS"
            )
        )

        only_extras = api_client.get(URL_SHARE_ARTICLE_NET_PRICE, {"is_extra": "true"})
        only_regular = api_client.get(
            URL_SHARE_ARTICLE_NET_PRICE, {"is_extra": "false"}
        )
        unfiltered = api_client.get(URL_SHARE_ARTICLE_NET_PRICE)

        assert only_extras.status_code == status.HTTP_200_OK
        extra_ids = {row["id"] for row in only_extras.data}
        assert extra.id in extra_ids
        assert regular.id not in extra_ids
        regular_ids = {row["id"] for row in only_regular.data}
        assert regular.id in regular_ids
        assert extra.id not in regular_ids
        assert {regular.id, extra.id} <= {row["id"] for row in unfiltered.data}


@pytest.mark.django_db
class TestShareArticleNetPriceViewSet:
    def _can_delete(self, api_client, price_id) -> bool:
        resp = api_client.get(URL_SHARE_ARTICLE_NET_PRICE)
        return next(r for r in resp.data if r["id"] == str(price_id))["can_be_deleted"]

    def test_active_price_not_deletable_when_article_in_use(self, api_client, tenant):
        # An ACTIVE price becomes non-deletable once the article is in use — here
        # via a member-share ShareContent, a HIDDEN ``related_name="+"`` relation.
        price = ShareArticleNetPriceFactory()  # active 2026-01-05..2026-12-27
        assert self._can_delete(api_client, price.id) is True
        ShareContentFactory(share_article=price.share_article)
        assert self._can_delete(api_client, price.id) is False

    @time_machine.travel(datetime.date(2026, 6, 1), tick=False)
    def test_future_price_deletable_even_when_article_in_use(self, api_client, tenant):
        # Future (and past) prices stay deletable regardless of usage.
        article = ShareArticleFactory()
        ShareContentFactory(share_article=article)
        future = ShareArticleNetPriceFactory(
            share_article=article,
            valid_from=datetime.date(2027, 1, 4),  # Monday, future
            valid_until=None,
        )
        assert self._can_delete(api_client, future.id) is True


# ---------------------------------------------------------------------------
# ShareArticleNetPriceViewSet — DELETE enforces can_be_deleted
# ---------------------------------------------------------------------------
@pytest.mark.django_db
class TestShareArticleNetPriceDestroyGuard:
    @pytest.fixture(autouse=True)
    def _frozen_clock(self):
        # "Active" is judged against today: pin it inside the factory's default
        # 2026-01-05..2026-12-27 validity so the default price stays active.
        with time_machine.travel(datetime.datetime(2026, 6, 1, 12, 0), tick=False):
            yield

    @staticmethod
    def _url(price) -> str:
        return reverse("share_article_net_price-detail", args=[price.id])

    def test_active_price_of_article_in_use_is_409_and_kept(self, api_client, tenant):
        price = ShareArticleNetPriceFactory()
        ShareContentFactory(share_article=price.share_article)

        resp = api_client.delete(self._url(price))

        assert resp.status_code == status.HTTP_409_CONFLICT
        assert resp.data["code"] == "share_article.net_price_in_use"
        assert ShareArticleNetPrice.objects.filter(pk=price.pk).exists()

    def test_active_price_of_unused_article_is_deleted(self, api_client, tenant):
        price = ShareArticleNetPriceFactory()

        resp = api_client.delete(self._url(price))

        assert resp.status_code == status.HTTP_204_NO_CONTENT
        assert not ShareArticleNetPrice.objects.filter(pk=price.pk).exists()

    @staticmethod
    def _ended_price() -> ShareArticleNetPrice:
        return ShareArticleNetPriceFactory(
            valid_from=datetime.date(2026, 1, 5),
            valid_until=datetime.date(2026, 3, 1),  # Sunday, before today
        )

    def test_ended_price_of_article_in_use_stays_as_it_was(self, api_client, tenant):
        price = self._ended_price()
        ShareContentFactory(share_article=price.share_article)

        shown = api_client.get(self._url(price))
        changed = api_client.patch(
            self._url(price), {"tax_rate": "19.00"}, format="json"
        )
        deleted = api_client.delete(self._url(price))

        assert shown.data["can_be_edited"] is False
        assert shown.data["can_be_deleted"] is False
        assert changed.status_code == status.HTTP_409_CONFLICT
        assert changed.data["code"] == "share_article.net_price_ended"
        assert deleted.status_code == status.HTTP_409_CONFLICT
        price.refresh_from_db()
        assert price.tax_rate == Decimal("7.00")

    def test_ended_price_of_unused_article_can_be_changed_and_deleted(
        self, api_client, tenant
    ):
        price = self._ended_price()

        changed = api_client.patch(
            self._url(price), {"tax_rate": "19.00"}, format="json"
        )
        deleted = api_client.delete(self._url(price))

        assert changed.status_code == status.HTTP_200_OK
        assert deleted.status_code == status.HTTP_204_NO_CONTENT

    def test_active_price_of_article_in_use_can_still_be_corrected(
        self, api_client, tenant
    ):
        price = ShareArticleNetPriceFactory()
        ShareContentFactory(share_article=price.share_article)

        resp = api_client.patch(self._url(price), {"tax_rate": "19.00"}, format="json")

        assert resp.status_code == status.HTTP_200_OK
        assert resp.data["can_be_edited"] is True
        price.refresh_from_db()
        assert price.tax_rate == Decimal("19.00")

    @time_machine.travel(datetime.datetime(2026, 6, 1, 12, 0), tick=False)
    def test_future_price_of_article_in_use_is_deleted(self, api_client, tenant):
        article = ShareArticleFactory()
        ShareContentFactory(share_article=article)
        future = ShareArticleNetPriceFactory(
            share_article=article,
            valid_from=datetime.date(2027, 1, 4),  # Monday, future
            valid_until=None,
        )

        resp = api_client.delete(self._url(future))

        assert resp.status_code == status.HTTP_204_NO_CONTENT
        assert not ShareArticleNetPrice.objects.filter(pk=future.pk).exists()
