"""Properties of the line pricing helpers, over generated lines.

Every net is checked against an exact reference in ``Fraction`` arithmetic,
rounded half up to the cent, over the ranges the line columns hold: an amount
with up to three decimals, a price and a rabatt with up to two.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from math import floor

from hypothesis import given, settings
from hypothesis import strategies as st

from apps.commissioning.models.mixin import (
    LinePricingMixin,
    _calc_line_brutto,
    _calc_line_netto,
    sum_brutto,
    sum_netto,
    tax_breakdown,
)

# Bounded so the suite's runtime barely moves; no example database on disk.
_PROPERTY = settings(max_examples=200, deadline=None, database=None)

_AMOUNTS = st.decimals(min_value=-10000, max_value=100000, places=3)
_PRICES = st.decimals(min_value=0, max_value=10000, places=2)
_RABATTS = st.decimals(min_value=0, max_value=100, places=2)
_TAX_RATES = st.one_of(
    st.sampled_from([Decimal("0"), Decimal("7"), Decimal("19"), Decimal("10.7")]),
    st.decimals(min_value=0, max_value=100, places=2),
)


def _cents_half_up(exact: Fraction) -> Decimal:
    """``exact`` rounded to the cent, a half away from zero."""
    cents = floor(abs(exact) * 100 + Fraction(1, 2))
    return Decimal(cents if exact >= 0 else -cents).scaleb(-2)


def _exact_netto(amount: Decimal, price: Decimal, rabatt: Decimal) -> Fraction:
    return Fraction(amount) * Fraction(price) * (1 - Fraction(rabatt) / 100)


@dataclass
class _Line(LinePricingMixin):
    amount: Decimal | float | None
    price_per_unit: Decimal | float | None
    rabatt: Decimal | float | None
    tax_rate: Decimal | float | int | str | None


_LINES = st.builds(_Line, _AMOUNTS, _PRICES, _RABATTS, _TAX_RATES)


class TestLineNetto:
    @_PROPERTY
    @given(_AMOUNTS, _PRICES, _RABATTS)
    def test_the_net_is_the_exact_product_rounded_half_up(self, amount, price, rabatt):
        netto = _calc_line_netto(amount=amount, price_per_unit=price, rabatt=rabatt)
        assert netto == _cents_half_up(_exact_netto(amount, price, rabatt))
        assert netto.as_tuple().exponent == -2

    @_PROPERTY
    @given(_AMOUNTS, _PRICES, _RABATTS)
    def test_floats_price_like_the_decimals_they_were_made_from(
        self, amount, price, rabatt
    ):
        assert _calc_line_netto(
            amount=float(amount), price_per_unit=float(price), rabatt=float(rabatt)
        ) == _calc_line_netto(amount=amount, price_per_unit=price, rabatt=rabatt)

    @_PROPERTY
    @given(_AMOUNTS, _PRICES)
    def test_no_rabatt_and_a_zero_rabatt_agree(self, amount, price):
        assert _calc_line_netto(
            amount=amount, price_per_unit=price, rabatt=None
        ) == _calc_line_netto(amount=amount, price_per_unit=price, rabatt=0)

    @_PROPERTY
    @given(_AMOUNTS, _PRICES)
    def test_a_full_rabatt_leaves_nothing(self, amount, price):
        assert _calc_line_netto(amount=amount, price_per_unit=price, rabatt=100) == 0

    @_PROPERTY
    @given(st.one_of(st.none(), _AMOUNTS), _RABATTS)
    def test_a_missing_amount_or_price_costs_nothing(self, value, rabatt):
        """Written "0.00" on the wire, never "-0.00" beside a negative amount."""
        assert (
            str(_calc_line_netto(amount=None, price_per_unit=value, rabatt=rabatt))
            == "0.00"
        )
        assert (
            str(_calc_line_netto(amount=value, price_per_unit=None, rabatt=rabatt))
            == "0.00"
        )


class TestLineBrutto:
    @_PROPERTY
    @given(_AMOUNTS, _PRICES, _RABATTS, _TAX_RATES)
    def test_the_gross_is_the_net_with_tax_rounded_half_up(
        self, amount, price, rabatt, tax_rate
    ):
        netto = _calc_line_netto(amount=amount, price_per_unit=price, rabatt=rabatt)
        brutto = _calc_line_brutto(netto, tax_rate=tax_rate)
        assert brutto == _cents_half_up(
            Fraction(netto) * (1 + Fraction(tax_rate) / 100)
        )

    @_PROPERTY
    @given(_AMOUNTS, _PRICES, _RABATTS)
    def test_no_tax_leaves_the_net(self, amount, price, rabatt):
        netto = _calc_line_netto(amount=amount, price_per_unit=price, rabatt=rabatt)
        assert _calc_line_brutto(netto, tax_rate=None) == netto
        assert _calc_line_brutto(netto, tax_rate=0) == netto


class TestTaxBreakdown:
    @_PROPERTY
    @given(st.lists(_LINES, max_size=30))
    def test_each_group_adds_up(self, lines):
        breakdown = tax_breakdown(lines)
        rates = [group["rate"] for group in breakdown]
        assert rates == sorted(set(rates))
        for group in breakdown:
            assert group["tax"] == _cents_half_up(
                Fraction(group["netto"]) * Fraction(group["rate"]) / 100
            )
            assert group["brutto"] == group["netto"] + group["tax"]

    def test_half_a_cent_of_tax_rounds_up(self):
        """7 % of 1.50 is 0.105: the tax is 0.11, where rounding half to even
        would give 0.10."""
        (group,) = tax_breakdown([_Line(Decimal("1"), Decimal("1.50"), None, 7)])
        assert group["tax"] == Decimal("0.11")
        assert group["brutto"] == Decimal("1.61")

    @_PROPERTY
    @given(st.lists(_LINES, max_size=30))
    def test_the_groups_add_up_to_the_document_totals(self, lines):
        breakdown = tax_breakdown(lines)
        assert sum(group["netto"] for group in breakdown) == sum_netto(lines)
        assert sum(group["brutto"] for group in breakdown) == sum_brutto(lines)
        assert sum_netto(lines) == sum(line.line_netto for line in lines)

    @_PROPERTY
    @given(st.lists(_LINES, max_size=30).flatmap(lambda lines: st.permutations(lines)))
    def test_the_order_of_the_lines_does_not_matter(self, lines):
        assert tax_breakdown(lines) == tax_breakdown(sorted(lines, key=repr))

    @_PROPERTY
    @given(st.lists(_LINES, max_size=30), st.data())
    def test_splitting_the_lines_across_iterables_does_not_matter(self, lines, data):
        split = data.draw(st.integers(min_value=0, max_value=len(lines)))
        assert tax_breakdown(lines[:split], lines[split:]) == tax_breakdown(lines)

    @_PROPERTY
    @given(
        st.lists(
            st.builds(
                _Line,
                _AMOUNTS,
                _PRICES,
                _RABATTS,
                st.sampled_from([7, 7.0, "7", "7.00", Decimal("7"), Decimal("7.0")]),
            ),
            min_size=1,
            max_size=10,
        )
    )
    def test_one_rate_written_differently_is_one_group(self, lines):
        breakdown = tax_breakdown(lines)
        assert len(breakdown) == 1
        assert breakdown[0]["rate"] == 7
