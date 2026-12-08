"""Testes do adaptador PostgreSQL do estoque, sempre com o papel merc_domain."""

import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import psycopg
import pytest
from psycopg.rows import TupleRow

from mercearia.infrastructure.db.inventory_repository import (
    PostgresInventoryRepository,
)
from mercearia.infrastructure.db.unit_of_work import DatabaseRole, UnitOfWork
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
from mercearia.inventory.ports import (
    AdjustmentRecorded,
    IdempotencyConflict,
    MovementRecorded,
    SaleRecorded,
)
from mercearia.shared.types import CountId, FactTime, MovementId
from tests.integration.helpers import Repository, Shelf, in_transaction, on_hand

pytestmark = pytest.mark.integration

# Horários em UTC; a loja fica em São Paulo (UTC-3).
MORNING = datetime(2026, 1, 5, 11, 0, tzinfo=UTC)  # 08:00 na loja
LATE_SALE_AT = datetime(2026, 1, 5, 21, 50, tzinfo=UTC)  # 18:50 na loja
COUNT_AT = datetime(2026, 1, 5, 22, 0, tzinfo=UTC)  # 19:00 na loja
NEXT_MORNING = datetime(2026, 1, 6, 11, 0, tzinfo=UTC)  # 08:00 do dia seguinte


def opening(shelf: Shelf, qty: int = 10) -> OpenStock:
    return OpenStock(
        shelf.location_id, shelf.product_id, qty, Decimal("2.00"), FactTime.at(MORNING)
    )


def sale(shelf: Shelf, ref: str, qty: int, times: FactTime | None = None) -> RecordSale:
    return RecordSale(
        location_id=shelf.location_id,
        external_ref=ref,
        channel=SaleChannel.SIMULATED,
        times=times or FactTime.at(MORNING + timedelta(hours=2)),
        lines=(SaleLine(shelf.product_id, qty, Decimal("3.49")),),
    )


def test_opening_creates_the_balance_and_replays(
    database_conninfo: str, shelf: Shelf
) -> None:
    first = in_transaction(database_conninfo, lambda r: r.open_stock(opening(shelf)))
    again = in_transaction(database_conninfo, lambda r: r.open_stock(opening(shelf)))

    assert first.replayed is False
    assert again == MovementRecorded(first.movement_id, replayed=True)
    assert on_hand(database_conninfo, shelf) == 10


def test_opening_with_other_content_is_a_conflict(
    database_conninfo: str, shelf: Shelf
) -> None:
    in_transaction(database_conninfo, lambda r: r.open_stock(opening(shelf)))

    with pytest.raises(IdempotencyConflict):
        in_transaction(
            database_conninfo, lambda r: r.open_stock(opening(shelf, qty=12))
        )


def test_sale_debits_once_and_replays(database_conninfo: str, shelf: Shelf) -> None:
    in_transaction(database_conninfo, lambda r: r.open_stock(opening(shelf)))
    command = sale(shelf, f"SALE-{shelf.tag}", qty=3)

    first = in_transaction(database_conninfo, lambda r: r.record_sale(command))
    again = in_transaction(database_conninfo, lambda r: r.record_sale(command))

    assert again == SaleRecorded(first.sale_id, first.movement_ids, replayed=True)
    assert on_hand(database_conninfo, shelf) == 7


def test_sale_resent_with_other_content_is_a_conflict(
    database_conninfo: str, shelf: Shelf
) -> None:
    in_transaction(database_conninfo, lambda r: r.open_stock(opening(shelf)))
    ref = f"SALE-{shelf.tag}"
    in_transaction(database_conninfo, lambda r: r.record_sale(sale(shelf, ref, 3)))

    with pytest.raises(IdempotencyConflict):
        in_transaction(database_conninfo, lambda r: r.record_sale(sale(shelf, ref, 4)))

    assert on_hand(database_conninfo, shelf) == 7


def test_sale_cost_is_filled_by_the_database(
    database_conninfo: str, admin: psycopg.Connection[TupleRow], shelf: Shelf
) -> None:
    in_transaction(database_conninfo, lambda r: r.open_stock(opening(shelf)))
    command = sale(shelf, f"SALE-{shelf.tag}", qty=3)

    recorded = in_transaction(database_conninfo, lambda r: r.record_sale(command))

    row = admin.execute(
        "SELECT unit_cost FROM core.stock_movements WHERE id = %s",
        (recorded.movement_ids[0],),
    ).fetchone()
    assert row == (Decimal("2.0000"),)


def test_divergence_separates_a_late_sale_from_a_real_gap(
    database_conninfo: str, shelf: Shelf
) -> None:
    late_sale = sale(
        shelf,
        f"SALE-{shelf.tag}",
        qty=2,
        times=FactTime(occurred_at=LATE_SALE_AT, recorded_at=NEXT_MORNING),
    )
    count = RecordCount(
        shelf.location_id,
        shelf.product_id,
        counted_qty=7,
        counted_by="clerk-sim",
        external_ref=f"COUNT-{shelf.tag}",
        times=FactTime.at(COUNT_AT),
    )

    def record(repo: Repository) -> CountId:
        repo.open_stock(opening(shelf))
        repo.record_sale(late_sale)
        return repo.record_count(count).count_id

    count_id = in_transaction(database_conninfo, record)
    divergence = in_transaction(
        database_conninfo, lambda r: r.count_divergence(count_id)
    )

    assert (divergence.known_at_count, divergence.fact_at_count) == (10, 8)
    assert (divergence.late_records, divergence.unexplained) == (-2, -1)


def test_count_difference_adjustment_and_replay(
    database_conninfo: str, shelf: Shelf
) -> None:
    count = RecordCount(
        shelf.location_id,
        shelf.product_id,
        counted_qty=9,
        counted_by="clerk-sim",
        external_ref=f"COUNT-{shelf.tag}",
        times=FactTime.at(COUNT_AT),
    )

    def prepare(repo: Repository) -> CountId:
        repo.open_stock(opening(shelf))
        return repo.record_count(count).count_id

    count_id = in_transaction(database_conninfo, prepare)
    adjustment = RecordAdjustment(
        location_id=shelf.location_id,
        product_id=shelf.product_id,
        qty_delta=-1,
        reason=AdjustmentReason.COUNT_DIFFERENCE,
        authorized_by="owner",
        external_ref=f"ADJ-{shelf.tag}",
        times=FactTime.at(COUNT_AT + timedelta(minutes=5)),
        physical_count_id=count_id,
        note="contagem abaixo do saldo",
    )

    first = in_transaction(database_conninfo, lambda r: r.record_adjustment(adjustment))
    again = in_transaction(database_conninfo, lambda r: r.record_adjustment(adjustment))

    assert again == AdjustmentRecorded(
        first.adjustment_id, first.movement_id, replayed=True
    )
    assert on_hand(database_conninfo, shelf) == 9
    with pytest.raises(IdempotencyConflict):
        in_transaction(
            database_conninfo,
            lambda r: r.record_adjustment(replace(adjustment, note="outra nota")),
        )


def test_correction_is_linked_to_the_original(
    database_conninfo: str, admin: psycopg.Connection[TupleRow], shelf: Shelf
) -> None:
    in_transaction(database_conninfo, lambda r: r.open_stock(opening(shelf)))
    command = sale(shelf, f"SALE-{shelf.tag}", qty=3)
    sold = in_transaction(database_conninfo, lambda r: r.record_sale(command))
    original = sold.movement_ids[0]
    fix = CorrectMovement(
        original_id=original,
        qty_delta=1,
        external_ref=f"FIX-{shelf.tag}",
        times=FactTime.at(MORNING + timedelta(hours=3)),
    )

    first = in_transaction(database_conninfo, lambda r: r.correct_movement(fix))
    again = in_transaction(database_conninfo, lambda r: r.correct_movement(fix))

    assert again == MovementRecorded(first.movement_id, replayed=True)
    row = admin.execute(
        "SELECT corrects_movement_id, unit_cost FROM core.stock_movements"
        " WHERE id = %s",
        (first.movement_id,),
    ).fetchone()
    assert row == (original, Decimal("2.0000"))
    assert on_hand(database_conninfo, shelf) == 8


def test_correction_of_a_missing_movement(database_conninfo: str) -> None:
    fix = CorrectMovement(
        MovementId(999_999_999), 1, "FIX-missing", FactTime.at(MORNING)
    )

    with pytest.raises(LookupError, match="não existe"):
        in_transaction(database_conninfo, lambda r: r.correct_movement(fix))


def test_concurrent_identical_sales_debit_once(
    database_conninfo: str, shelf: Shelf
) -> None:
    in_transaction(database_conninfo, lambda r: r.open_stock(opening(shelf)))
    command = sale(shelf, f"SALE-{shelf.tag}-race", qty=3)
    barrier = threading.Barrier(2)
    results: list[SaleRecorded] = []
    errors: list[Exception] = []

    def record_concurrently() -> None:
        try:
            with UnitOfWork(database_conninfo, DatabaseRole.DOMAIN) as uow:
                repo = PostgresInventoryRepository(uow.connection)
                barrier.wait(timeout=5)
                results.append(repo.record_sale(command))
                uow.commit()
        except Exception as error:
            errors.append(error)

    threads = [threading.Thread(target=record_concurrently) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)

    assert not any(thread.is_alive() for thread in threads)
    assert errors == []
    assert sorted(result.replayed for result in results) == [False, True]
    assert on_hand(database_conninfo, shelf) == 7
