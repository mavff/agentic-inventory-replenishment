"""Testes dos valores trocados pelas portas da simulação (sem banco)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from mercearia.simulation.demand import Customer
from mercearia.simulation.ports import DemandOutcome, PriceBook

NOON = datetime(2026, 1, 5, 15, 0, tzinfo=UTC)
COKE = "SIM-COCA-350"


def test_price_book_uses_the_price_in_force_at_each_instant() -> None:
    raise_day = NOON + timedelta(days=7)
    book = PriceBook({COKE: ((NOON, Decimal("4.99")), (raise_day, Decimal("5.29")))})

    assert book.price_at(COKE, NOON) == Decimal("4.99")
    assert book.price_at(COKE, raise_day - timedelta(seconds=1)) == Decimal("4.99")
    assert book.price_at(COKE, raise_day) == Decimal("5.29")
    with pytest.raises(LookupError, match="sem preço vigente"):
        book.price_at(COKE, NOON - timedelta(seconds=1))


def test_outcome_counts_what_was_lost() -> None:
    customer = Customer(NOON, COKE, qty=3)

    assert DemandOutcome(customer, 2, NOON + timedelta(minutes=4)).lost_qty == 1
    assert DemandOutcome(customer, 0, None).lost_qty == 3


@pytest.mark.parametrize(
    ("fulfilled", "recorded_at", "message"),
    [
        (2, NOON, "fora do pedido"),
        (1, None, "só a procura atendida"),
        (0, NOON, "só a procura atendida"),
        (1, NOON - timedelta(minutes=1), "antes de acontecer"),
    ],
)
def test_outcome_refuses_impossible_combinations(
    fulfilled: int, recorded_at: datetime | None, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        DemandOutcome(Customer(NOON, COKE), fulfilled, recorded_at)
