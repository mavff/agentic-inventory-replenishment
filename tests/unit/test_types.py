"""Testes dos tipos compartilhados."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from mercearia.shared.types import FactTime, as_money, as_unit_cost

NOON = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)


def test_fact_time_requires_timezone() -> None:
    with pytest.raises(ValueError, match="fuso horário"):
        FactTime(occurred_at=datetime(2026, 1, 5, 12, 0), recorded_at=NOON)


def test_fact_time_rejects_record_before_fact() -> None:
    with pytest.raises(ValueError, match="anterior"):
        FactTime(occurred_at=NOON, recorded_at=NOON - timedelta(minutes=1))


def test_fact_time_accepts_delayed_record() -> None:
    times = FactTime(occurred_at=NOON, recorded_at=NOON + timedelta(hours=14))

    assert times.recorded_at - times.occurred_at == timedelta(hours=14)


def test_fact_time_at_uses_the_same_instant_for_both() -> None:
    times = FactTime.at(NOON)

    assert times.occurred_at == times.recorded_at == NOON


@pytest.mark.parametrize("value", ["3.49", Decimal("3.49"), 3])
def test_as_money_accepts_exact_values(value: Decimal | int | str) -> None:
    assert as_money(value) == Decimal(value)


def test_as_money_rejects_float() -> None:
    with pytest.raises(TypeError, match="float"):
        as_money(3.49)  # type: ignore[arg-type]


def test_as_money_rejects_more_than_two_places() -> None:
    with pytest.raises(ValueError, match="2 casas"):
        as_money("3.499")


def test_as_money_rejects_not_a_number() -> None:
    with pytest.raises(ValueError, match="não finito"):
        as_money("NaN")


def test_as_unit_cost_keeps_four_places() -> None:
    assert as_unit_cost("2.1286") == Decimal("2.1286")

    with pytest.raises(ValueError, match="4 casas"):
        as_unit_cost("2.12857")
