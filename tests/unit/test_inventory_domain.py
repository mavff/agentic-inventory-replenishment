"""Testes do domínio de estoque (comandos e regras, sem banco)."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from mercearia.inventory.domain import (
    AdjustmentReason,
    CorrectMovement,
    OpenStock,
    RecordAdjustment,
    RecordCount,
    RecordSale,
    SaleChannel,
    SaleLine,
)
from mercearia.shared.types import (
    CountId,
    FactTime,
    LocationId,
    MovementId,
    ProductId,
)

TIMES = FactTime.at(datetime(2026, 1, 5, 10, 0, tzinfo=UTC))
LOCATION = LocationId(1)
WATER = ProductId(1)


def make_adjustment(
    reason: AdjustmentReason,
    qty_delta: int,
    count_id: CountId | None = None,
) -> RecordAdjustment:
    return RecordAdjustment(
        location_id=LOCATION,
        product_id=WATER,
        qty_delta=qty_delta,
        reason=reason,
        authorized_by="operation",
        external_ref="ADJ-0001",
        times=TIMES,
        physical_count_id=count_id,
    )


def test_open_stock_accepts_zero_and_builds_key() -> None:
    opening = OpenStock(LOCATION, WATER, qty=0, unit_cost=Decimal("2.00"), times=TIMES)

    assert opening.idempotency_key == "opening:1:1"


def test_open_stock_rejects_negative_qty() -> None:
    with pytest.raises(ValueError, match="negativa"):
        OpenStock(LOCATION, WATER, qty=-1, unit_cost=Decimal("2.00"), times=TIMES)


def test_open_stock_rejects_cost_with_five_places() -> None:
    with pytest.raises(ValueError, match="4 casas"):
        OpenStock(LOCATION, WATER, qty=10, unit_cost=Decimal("2.00001"), times=TIMES)


@pytest.mark.parametrize(
    ("qty", "price", "message"),
    [
        (0, Decimal("3.49"), "positiva"),
        (1, Decimal("-0.01"), "negativo"),
        (1, Decimal("3.499"), "2 casas"),
    ],
)
def test_sale_line_rejects_invalid_values(
    qty: int, price: Decimal, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        SaleLine(WATER, qty=qty, unit_price=price)


def test_sale_numbers_lines_and_builds_movement_keys() -> None:
    sale = RecordSale(
        location_id=LOCATION,
        external_ref="SALE-0001",
        channel=SaleChannel.SIMULATED,
        times=TIMES,
        lines=(
            SaleLine(WATER, qty=3, unit_price=Decimal("3.49")),
            SaleLine(ProductId(2), qty=1, unit_price=Decimal("4.99")),
        ),
    )

    assert [line_no for line_no, _ in sale.numbered_lines()] == [1, 2]
    assert sale.movement_key(2) == "sale:SALE-0001:2"


def test_sale_requires_at_least_one_line() -> None:
    with pytest.raises(ValueError, match="pelo menos um item"):
        RecordSale(LOCATION, "SALE-0001", SaleChannel.SIMULATED, TIMES, lines=())


def test_sale_rejects_blank_reference() -> None:
    line = SaleLine(WATER, qty=1, unit_price=Decimal("3.49"))

    with pytest.raises(ValueError, match="external_ref"):
        RecordSale(LOCATION, "  ", SaleChannel.SIMULATED, TIMES, lines=(line,))


def test_count_rejects_negative_qty() -> None:
    with pytest.raises(ValueError, match="negativa"):
        RecordCount(LOCATION, WATER, -1, "clerk-sim", "COUNT-0001", TIMES)


@pytest.mark.parametrize(
    ("reason", "qty_delta", "accepted"),
    [
        (AdjustmentReason.DAMAGE, -1, True),
        (AdjustmentReason.DAMAGE, 1, False),
        (AdjustmentReason.EXPIRY, -2, True),
        (AdjustmentReason.LOSS, 3, False),
        (AdjustmentReason.FOUND, 1, True),
        (AdjustmentReason.FOUND, -1, False),
        (AdjustmentReason.COUNT_DIFFERENCE, -5, True),
        (AdjustmentReason.COUNT_DIFFERENCE, 5, True),
        (AdjustmentReason.FOUND, 0, False),
    ],
)
def test_reason_accepts_only_the_expected_sign(
    reason: AdjustmentReason, qty_delta: int, accepted: bool
) -> None:
    assert reason.accepts(qty_delta) is accepted


def test_adjustment_rejects_wrong_sign() -> None:
    with pytest.raises(ValueError, match="incompatível"):
        make_adjustment(AdjustmentReason.DAMAGE, qty_delta=1)


def test_count_difference_requires_the_count() -> None:
    with pytest.raises(ValueError, match="contagem"):
        make_adjustment(AdjustmentReason.COUNT_DIFFERENCE, qty_delta=-2)

    adjustment = make_adjustment(
        AdjustmentReason.COUNT_DIFFERENCE, qty_delta=-2, count_id=CountId(7)
    )
    assert adjustment.idempotency_key == "adjustment:ADJ-0001"


def test_correction_must_change_quantity() -> None:
    with pytest.raises(ValueError, match="mudar a quantidade"):
        CorrectMovement(MovementId(1), qty_delta=0, external_ref="FIX-1", times=TIMES)

    correction = CorrectMovement(MovementId(1), 1, "FIX-1", TIMES)
    assert correction.idempotency_key == "correction:FIX-1"


def test_commands_are_immutable() -> None:
    opening = OpenStock(LOCATION, WATER, qty=1, unit_cost=Decimal("2.00"), times=TIMES)

    with pytest.raises(AttributeError):
        opening.qty = 5  # type: ignore[misc]
