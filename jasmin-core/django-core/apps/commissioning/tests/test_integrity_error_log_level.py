"""``core.exception_handler`` logs a missing value or a broken CHECK constraint
as an error, which Sentry turns into an event, and every other write the
database refuses as a warning. The answer is a 409 either way.

The refusals are real ones: the driver names the violated constraint only on an
error Postgres raised.
"""

from __future__ import annotations

import logging

import pytest
from django.db import IntegrityError, connection, transaction

from apps.commissioning.models import Order, OrderContent
from apps.commissioning.tests.factories import OrderContentFactory, OrderFactory
from core import exception_handler
from core.exception_handler import jasmin_exception_handler
from core.sentry_scrub import RowValueFormatter


def _raw_update(table, pk, column, value):
    with connection.cursor() as cursor:
        cursor.execute(f"UPDATE {table} SET {column} = %s WHERE id = %s", [value, pk])


def _finalized_order(**fields):
    order = OrderFactory(**fields)
    Order.objects.filter(pk=order.pk).update(is_finalized=True)
    return order


def _wash_and_clean_a_line():
    line = OrderContentFactory(note="Ring at the Miller farm")
    OrderContent.objects.filter(pk=line.pk).update(washing=True, cleaning=True)


def _empty_a_required_column():
    line = OrderContentFactory(note="Ring at the Miller farm")
    _raw_update("commissioning_ordercontent", line.pk, "tax_rate", None)


def _change_a_finalized_order():
    _raw_update("commissioning_order", _finalized_order().pk, "year", 2027)


def _move_a_line_onto_a_finalized_order():
    line = OrderContentFactory()
    target = _finalized_order(delivery_week=16)
    _raw_update("commissioning_ordercontent", line.pk, "order_id", target.pk)


def _take_another_orders_slot():
    order = OrderFactory(delivery_week=15)
    other = OrderFactory(reseller=order.reseller, delivery_week=16)
    _raw_update("commissioning_order", other.pk, "delivery_week", 15)


@pytest.fixture
def records(monkeypatch):
    """The records the handler logs, whatever the logging setup does with
    them."""
    logged: list[logging.LogRecord] = []
    monkeypatch.setattr(exception_handler.logger, "handle", logged.append)
    return logged


def _answer_to(write):
    with pytest.raises(IntegrityError) as refused, transaction.atomic():
        write()
    return jasmin_exception_handler(refused.value, {})


@pytest.mark.django_db
class TestIntegrityErrorLogLevel:
    @pytest.mark.parametrize(
        "write", [_wash_and_clean_a_line, _empty_a_required_column]
    )
    def test_a_broken_column_rule_is_an_error_without_the_row(
        self, tenant, records, write
    ):
        response = _answer_to(write)

        assert response.status_code == 409
        (record,) = records
        assert record.levelno == logging.ERROR
        assert record.exc_info
        assert "Miller" not in record.getMessage()
        assert "Miller" not in RowValueFormatter().format(record)

    @pytest.mark.parametrize(
        ("write", "code"),
        [
            (_change_a_finalized_order, "finalize.protected"),
            (_move_a_line_onto_a_finalized_order, "conflict"),
            (_take_another_orders_slot, "conflict"),
        ],
    )
    def test_any_other_refusal_is_a_warning(self, tenant, records, write, code):
        response = _answer_to(write)

        assert response.status_code == 409
        assert response.data["code"] == code
        (record,) = records
        assert record.levelno == logging.WARNING
        assert not record.exc_info
