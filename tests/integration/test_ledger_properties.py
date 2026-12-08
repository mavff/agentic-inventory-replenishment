"""Propriedades do ledger, verificadas com sequências geradas pelo Hypothesis.

Em vez de poucos exemplos escritos à mão, o Hypothesis gera dezenas de
sequências de vendas, ajustes, correções e reenvios, e reduz qualquer falha à
menor sequência que a reproduz. Para toda sequência, valem:

1. o saldo é a abertura mais a soma dos lançamentos novos;
2. o saldo guardado é igual à soma do ledger (a projeção nunca diverge);
3. um reenvio é reconhecido como reenvio e não muda nada;
4. sem recebimento, o custo médio continua o da abertura.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import partial
from itertools import count
from typing import Protocol

import psycopg
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from mercearia.infrastructure.db.inventory_transaction import (
    postgres_inventory_transactions,
)
from mercearia.inventory.domain import (
    AdjustmentReason,
    CorrectMovement,
    OpenStock,
    RecordAdjustment,
    RecordSale,
    SaleChannel,
    SaleLine,
)
from mercearia.inventory.service import InventoryService
from mercearia.shared.types import FactTime, MovementId
from tests.integration.helpers import create_shelf

pytestmark = pytest.mark.integration

START = datetime(2026, 1, 5, 8, 0, tzinfo=UTC)
OPENING_COST = Decimal("2.0000")
LOSSES = (AdjustmentReason.DAMAGE, AdjustmentReason.EXPIRY, AdjustmentReason.LOSS)

# Cada passo é (operação, quantidade, escolha). A escolha indica qual motivo de
# perda usar, qual lançamento corrigir ou qual registro reenviar.
Step = tuple[str, int, int]
STEPS = st.lists(
    st.one_of(
        st.tuples(st.just("sale"), st.integers(1, 5), st.just(0)),
        st.tuples(st.just("loss"), st.integers(-3, -1), st.integers(0, 2)),
        st.tuples(st.just("found"), st.integers(1, 3), st.just(0)),
        st.tuples(
            st.just("correct"), st.integers(-3, 3).filter(bool), st.integers(0, 99)
        ),
        st.tuples(st.just("replay"), st.just(0), st.integers(0, 99)),
    ),
    max_size=12,
)


class Recorded(Protocol):
    @property
    def replayed(self) -> bool: ...


@settings(max_examples=40, deadline=None)
@given(opening_qty=st.integers(0, 20), steps=STEPS)
def test_balance_always_matches_the_ledger(
    database_conninfo: str, opening_qty: int, steps: list[Step]
) -> None:
    with psycopg.connect(database_conninfo, autocommit=True) as admin:
        shelf = create_shelf(admin)
    service = InventoryService(postgres_inventory_transactions(database_conninfo))
    minutes, numbers = count(), count(1)
    replays: list[Callable[[], Recorded]] = []

    def times() -> FactTime:
        return FactTime.at(START + timedelta(minutes=next(minutes)))

    def ref(prefix: str) -> str:
        return f"{prefix}-{shelf.tag}-{next(numbers)}"

    def record[R: Recorded](action: Callable[[], R]) -> R:
        result = action()
        assert not result.replayed
        replays.append(action)
        return result

    opening = OpenStock(
        shelf.location_id, shelf.product_id, opening_qty, OPENING_COST, times()
    )
    movements: list[MovementId] = [
        record(partial(service.open_stock, opening)).movement_id
    ]
    expected = opening_qty

    for operation, qty, choice in steps:
        if operation == "replay":
            assert replays[choice % len(replays)]().replayed
            continue
        if operation == "sale":
            line = SaleLine(shelf.product_id, qty, Decimal("3.49"))
            sale = RecordSale(
                shelf.location_id, ref("SALE"), SaleChannel.SIMULATED, times(), (line,)
            )
            movements += record(partial(service.record_sale, sale)).movement_ids
            expected -= qty
        elif operation == "correct":
            original = movements[choice % len(movements)]
            fix = CorrectMovement(original, qty, ref("FIX"), times())
            movements.append(record(partial(service.correct_movement, fix)).movement_id)
            expected += qty
        else:
            reason = LOSSES[choice] if operation == "loss" else AdjustmentReason.FOUND
            adjustment = RecordAdjustment(
                shelf.location_id,
                shelf.product_id,
                qty,
                reason,
                "operation",
                ref("ADJ"),
                times(),
            )
            result = record(partial(service.record_adjustment, adjustment))
            movements.append(result.movement_id)
            expected += qty

    balance = service.balance(shelf.location_id, shelf.product_id)
    assert balance is not None
    assert balance.on_hand_qty == expected
    assert balance.avg_unit_cost == OPENING_COST
    with psycopg.connect(database_conninfo) as admin:
        ledger_sum = admin.execute(
            "SELECT sum(qty_delta) FROM core.stock_movements"
            " WHERE location_id = %s AND product_id = %s",
            (shelf.location_id, shelf.product_id),
        ).fetchone()
    assert ledger_sum == (expected,)
