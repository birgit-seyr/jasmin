"""Tests for apps.commissioning.utils.sort_order."""

from __future__ import annotations

from django.db.models import IntegerField

from apps.commissioning.models import ShareType
from apps.commissioning.models.choices import (
    ShareTypeVariationSizeOptions,
    UnitOptions,
    VegetableSizeOptions,
)
from apps.commissioning.utils.sort_order import (
    create_share_article_sorter,
    share_type_ranks,
    size_order_annotation,
    size_rank,
    sort_share_articles,
)


# ---------------------------------------------------------------------------
# share_type_ranks
# ---------------------------------------------------------------------------
class TestShareTypeRanks:
    def test_equal_share_types_stand_by_the_letters_of_their_names(self):
        onions = ShareType(name="Zwiebeln", is_additional_share_type=False)
        apples = ShareType(name="Äpfel", is_additional_share_type=False)

        ranks = share_type_ranks([(onions, 0, 0), (apples, 0, 0)])

        assert ranks == {apples.id: 0, onions.id: 1}

    def test_with_equal_sort_orders_the_type_with_the_smaller_size_is_first(self):
        fruit = ShareType(name="Obst", is_additional_share_type=False)
        vegetables = ShareType(name="Gemüse", is_additional_share_type=False)

        ranks = share_type_ranks(
            [(vegetables, 0, size_rank("L")), (fruit, 0, size_rank("S"))]
        )

        assert ranks == {fruit.id: 0, vegetables.id: 1}


# ---------------------------------------------------------------------------
# size_rank
# ---------------------------------------------------------------------------
class TestSizeRank:
    def test_follows_the_order_of_the_sizes(self):
        sizes = ShareTypeVariationSizeOptions.values

        assert sorted(reversed(sizes), key=size_rank) == sizes

    def test_no_size_or_an_unknown_one_comes_last(self):
        last_known = size_rank(ShareTypeVariationSizeOptions.values[-1])

        assert size_rank(None) > last_known
        assert size_rank("HUGE") > last_known


# ---------------------------------------------------------------------------
# size_order_annotation
# ---------------------------------------------------------------------------
class TestSizeOrderAnnotation:
    def test_returns_case_expression(self):
        annotation = size_order_annotation()
        # Should be a Django Case expression with IntegerField output
        assert annotation.output_field.__class__ == IntegerField

    def test_maps_all_size_options(self):
        annotation = size_order_annotation()
        # Should have one When clause per ShareTypeVariationSizeOptions choice
        assert len(annotation.cases) == len(ShareTypeVariationSizeOptions.choices)

    def test_ordering_matches_enum_order(self):
        annotation = size_order_annotation()
        for idx, when_clause in enumerate(annotation.cases):
            # Each When should map to its enum index
            assert when_clause.result.value == idx


# ---------------------------------------------------------------------------
# create_share_article_sorter / sort_share_articles
# ---------------------------------------------------------------------------
class TestCreateShareArticleSorter:
    def test_sorts_by_name_first(self):
        articles = [
            {"share_article_name": "Tomato", "unit": "KG", "size": "M"},
            {"share_article_name": "Apple", "unit": "KG", "size": "M"},
        ]
        result = sort_share_articles(articles)
        assert result[0]["share_article_name"] == "Apple"
        assert result[1]["share_article_name"] == "Tomato"

    def test_names_sort_by_their_letters_whatever_case_and_accents(self):
        names = ["Zwiebeln", "apfel", "Äpfel", "Straße", "Strasse", "Birnen", "Öl"]
        articles = [
            {"share_article_name": name, "unit": "KG", "size": "M"} for name in names
        ]

        assert [row["share_article_name"] for row in sort_share_articles(articles)] == [
            "apfel",
            "Äpfel",
            "Birnen",
            "Öl",
            "Strasse",
            "Straße",
            "Zwiebeln",
        ]

    def test_sorts_by_unit_within_same_name(self):
        unit_order = [c[0] for c in UnitOptions.choices]
        articles = [
            {"share_article_name": "Carrot", "unit": unit_order[-1], "size": "M"},
            {"share_article_name": "Carrot", "unit": unit_order[0], "size": "M"},
        ]
        result = sort_share_articles(articles)
        assert result[0]["unit"] == unit_order[0]
        assert result[1]["unit"] == unit_order[-1]

    def test_sorts_by_size_within_same_name_and_unit(self):
        size_order = [c[0] for c in VegetableSizeOptions.choices]
        articles = [
            {"share_article_name": "Carrot", "unit": "KG", "size": size_order[-1]},
            {"share_article_name": "Carrot", "unit": "KG", "size": size_order[0]},
        ]
        result = sort_share_articles(articles)
        assert result[0]["size"] == size_order[0]
        assert result[1]["size"] == size_order[-1]

    def test_unknown_unit_sorts_last(self):
        articles = [
            {"share_article_name": "Carrot", "unit": "UNKNOWN_UNIT", "size": "M"},
            {"share_article_name": "Carrot", "unit": "KG", "size": "M"},
        ]
        result = sort_share_articles(articles)
        assert result[0]["unit"] == "KG"
        assert result[1]["unit"] == "UNKNOWN_UNIT"

    def test_missing_fields_default_to_empty_string(self):
        articles = [
            {"share_article_name": "Tomato"},
            {"share_article_name": "Apple", "unit": "KG", "size": "M"},
        ]
        sorter = create_share_article_sorter()
        # Should not raise — missing keys default to empty string
        result = sorted(articles, key=sorter)
        assert result[0]["share_article_name"] == "Apple"

    def test_accepts_custom_choices(self):
        sorter = create_share_article_sorter(
            unit_choices=UnitOptions,
            size_choices=VegetableSizeOptions,
        )
        key = sorter({"share_article_name": "X", "unit": "KG", "size": "M"})
        assert isinstance(key, tuple)
        assert len(key) == 3

    def test_empty_list(self):
        assert sort_share_articles([]) == []
