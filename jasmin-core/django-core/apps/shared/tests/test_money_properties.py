"""Properties of the shared ``Decimal`` money primitives, over generated input.

Hypothesis draws the values and shrinks a failure to the smallest one, so a
property here reads as a rule over every amount rather than a chosen example.
"""

from __future__ import annotations

from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from apps.shared.money import CENT, fits_decimal_column, round_money, to_decimal

# Bounded so the suite's runtime barely moves; no example database on disk.
_PROPERTY = settings(max_examples=200, deadline=None, database=None)

_HALF_CENT = Decimal("0.005")

# Amounts as large as the money columns get, with any number of decimals.
_AMOUNTS = st.decimals(
    min_value=Decimal("-1e12"),
    max_value=Decimal("1e12"),
    allow_nan=False,
    allow_infinity=False,
)

# At most 15 significant digits: the range a float carries without changing
# the decimal value its shortest repr prints.
_FLOAT_SAFE_AMOUNTS = st.decimals(
    min_value=Decimal("-999999999.999"),
    max_value=Decimal("999999999.999"),
    places=3,
)


class TestToDecimal:
    @_PROPERTY
    @given(st.floats(allow_nan=False, allow_infinity=False))
    def test_a_float_becomes_the_decimal_its_repr_prints(self, value):
        assert to_decimal(value) == Decimal(str(value))

    @_PROPERTY
    @given(_AMOUNTS)
    def test_a_decimal_passes_through_unchanged(self, value):
        assert to_decimal(value) is value

    @_PROPERTY
    @given(_AMOUNTS)
    def test_a_string_and_its_decimal_agree(self, value):
        assert to_decimal(str(value)) == value

    @_PROPERTY
    @given(st.integers(min_value=-(10**15), max_value=10**15))
    def test_an_int_is_exact(self, value):
        assert to_decimal(value) == Decimal(value)

    def test_none_counts_as_zero(self):
        assert to_decimal(None) == Decimal("0")


class TestRoundMoney:
    @_PROPERTY
    @given(_AMOUNTS)
    def test_the_result_is_whole_cents(self, value):
        assert round_money(value).as_tuple().exponent == CENT.as_tuple().exponent

    @_PROPERTY
    @given(_AMOUNTS)
    def test_the_result_is_within_half_a_cent(self, value):
        assert abs(round_money(value) - value) <= _HALF_CENT

    @_PROPERTY
    @given(_AMOUNTS)
    def test_rounding_twice_changes_nothing(self, value):
        once = round_money(value)
        assert round_money(once) == once

    @_PROPERTY
    @given(_AMOUNTS)
    def test_a_negative_amount_rounds_like_its_positive(self, value):
        assert round_money(-value) == -round_money(value)

    @_PROPERTY
    @given(st.integers(min_value=0, max_value=10**12))
    def test_half_a_cent_rounds_up(self, cents):
        exact_half = Decimal(cents).scaleb(-2) + _HALF_CENT
        assert round_money(exact_half) == Decimal(cents + 1).scaleb(-2)

    @_PROPERTY
    @given(_FLOAT_SAFE_AMOUNTS)
    def test_a_float_rounds_like_the_decimal_it_was_made_from(self, value):
        assert round_money(float(value)) == round_money(value)

    @_PROPERTY
    @given(_FLOAT_SAFE_AMOUNTS)
    def test_a_string_rounds_like_its_decimal(self, value):
        assert round_money(str(value)) == round_money(value)


# Column shapes Postgres keeps exactly within the default 28-digit context.
_COLUMNS = st.integers(min_value=1, max_value=28).flatmap(
    lambda max_digits: st.tuples(
        st.just(max_digits), st.integers(min_value=0, max_value=max_digits)
    )
)


class TestFitsDecimalColumn:
    @_PROPERTY
    @given(
        _COLUMNS,
        st.one_of(
            st.decimals(),
            st.integers(min_value=-999999, max_value=999999).map(
                lambda exponent: Decimal(f"1E{exponent}")
            ),
        ),
    )
    def test_every_amount_is_answered_rather_than_raised(self, column, amount):
        max_digits, decimal_places = column
        assert fits_decimal_column(
            amount, max_digits=max_digits, decimal_places=decimal_places
        ) in (True, False)

    @_PROPERTY
    @given(_COLUMNS, st.data())
    def test_an_amount_the_column_stores_as_written_fits(self, column, data):
        max_digits, decimal_places = column
        bound = 10**max_digits - 1
        unscaled = data.draw(st.integers(min_value=-bound, max_value=bound))
        amount = Decimal(f"{unscaled}E{-decimal_places}")
        assert fits_decimal_column(
            amount, max_digits=max_digits, decimal_places=decimal_places
        )

    @_PROPERTY
    @given(_COLUMNS, st.data())
    def test_one_decimal_too_many_does_not_fit(self, column, data):
        max_digits, decimal_places = column
        bound = 10 ** (max_digits + 1) - 1
        unscaled = data.draw(
            st.integers(min_value=-bound, max_value=bound).filter(
                lambda number: number % 10 != 0
            )
        )
        # The string form is exact; ``scaleb`` would round to the context.
        amount = Decimal(f"{unscaled}E{-(decimal_places + 1)}")
        assert not fits_decimal_column(
            amount, max_digits=max_digits, decimal_places=decimal_places
        )

    def test_a_decimal_that_rounds_past_the_precision_does_not_fit(self):
        amount = Decimal("9999999999999999999999999999.5")
        assert not fits_decimal_column(amount, max_digits=28, decimal_places=0)

    @_PROPERTY
    @given(_COLUMNS, st.integers(min_value=0, max_value=10**6))
    def test_an_integer_part_too_wide_does_not_fit(self, column, beyond):
        max_digits, decimal_places = column
        amount = Decimal(10 ** (max_digits - decimal_places) + beyond)
        assert not fits_decimal_column(
            amount, max_digits=max_digits, decimal_places=decimal_places
        )
        assert not fits_decimal_column(
            -amount, max_digits=max_digits, decimal_places=decimal_places
        )
