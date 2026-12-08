"""Schema sim: a verdade do mundo, suas regras e quem pode vê-la."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import psycopg
import pytest
from psycopg import errors
from psycopg.rows import TupleRow

from mercearia.infrastructure.db.unit_of_work import DatabaseRole, UnitOfWork
from mercearia.inventory.domain import OpenStock, RecordSale, SaleChannel, SaleLine
from mercearia.shared.types import FactTime, SaleId
from tests.integration.helpers import Shelf, in_transaction

pytestmark = pytest.mark.integration

Admin = psycopg.Connection[TupleRow]
Connection = psycopg.Connection[TupleRow]

MORNING = datetime(2026, 1, 5, 10, 0, tzinfo=UTC)


def open_physical(connection: Connection, shelf: Shelf, qty: int) -> None:
    connection.execute(
        "INSERT INTO sim.physical_movements"
        " (location_id, product_id, kind, qty_delta, occurred_at)"
        " VALUES (%s, %s, 'OPENING', %s, %s)",
        (shelf.location_id, shelf.product_id, qty, MORNING),
    )


def demand(
    connection: Connection,
    shelf: Shelf,
    requested: int,
    fulfilled: int,
    *,
    taken: int | None = None,
) -> int:
    """Grava uma procura e, se algo foi atendido, a saída física (`taken`)."""
    planned = MORNING + timedelta(minutes=5) if fulfilled else None
    row = connection.execute(
        "INSERT INTO sim.demand_events (location_id, product_id, occurred_at,"
        " requested_qty, fulfilled_qty, planned_recorded_at)"
        " VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
        (shelf.location_id, shelf.product_id, MORNING, requested, fulfilled, planned),
    ).fetchone()
    assert row is not None
    demand_id: int = row[0]
    if fulfilled:
        connection.execute(
            "INSERT INTO sim.physical_movements (location_id, product_id, kind,"
            " qty_delta, occurred_at, demand_event_id)"
            " VALUES (%s, %s, 'DEMAND', %s, %s, %s)",
            (
                shelf.location_id,
                shelf.product_id,
                -(fulfilled if taken is None else taken),
                MORNING,
                demand_id,
            ),
        )
    return demand_id


def physical_qty(admin: Admin, shelf: Shelf) -> int | None:
    row = admin.execute(
        "SELECT qty FROM sim.physical_stock WHERE location_id = %s AND product_id = %s",
        (shelf.location_id, shelf.product_id),
    ).fetchone()
    return None if row is None else int(row[0])


def as_simulator(conninfo: str) -> UnitOfWork:
    return UnitOfWork(conninfo, DatabaseRole.SIMULATOR)


def test_demand_lowers_physical_stock_and_keeps_what_was_lost(
    database_conninfo: str, admin: Admin, shelf: Shelf
) -> None:
    with as_simulator(database_conninfo) as uow:
        open_physical(uow.connection, shelf, 5)
        demand(uow.connection, shelf, requested=3, fulfilled=3)
        partial_id = demand(uow.connection, shelf, requested=4, fulfilled=2)
        demand(uow.connection, shelf, requested=1, fulfilled=0)
        uow.commit()

    assert physical_qty(admin, shelf) == 0
    lost = admin.execute(
        "SELECT lost_qty FROM sim.demand_events WHERE id = %s", (partial_id,)
    ).fetchone()
    assert lost == (2,)


def test_physical_stock_never_goes_negative(
    database_conninfo: str, shelf: Shelf
) -> None:
    with (
        as_simulator(database_conninfo) as uow,
        pytest.raises(errors.CheckViolation, match="physical_stock_qty_check"),
    ):
        open_physical(uow.connection, shelf, 1)
        demand(uow.connection, shelf, requested=2, fulfilled=2)


def test_movement_must_match_its_demand(database_conninfo: str, shelf: Shelf) -> None:
    with (
        as_simulator(database_conninfo) as uow,
        pytest.raises(errors.CheckViolation, match="não confere com a procura"),
    ):
        open_physical(uow.connection, shelf, 5)
        demand(uow.connection, shelf, requested=2, fulfilled=2, taken=1)


def test_fulfilled_demand_without_movement_fails_at_commit(
    database_conninfo: str, shelf: Shelf
) -> None:
    with as_simulator(database_conninfo) as uow:
        open_physical(uow.connection, shelf, 5)
        uow.connection.execute(
            "INSERT INTO sim.demand_events (location_id, product_id, occurred_at,"
            " requested_qty, fulfilled_qty, planned_recorded_at)"
            " VALUES (%s, %s, %s, 1, 1, %s)",
            (shelf.location_id, shelf.product_id, MORNING, MORNING),
        )
        with pytest.raises(errors.IntegrityConstraintViolation, match="sem registro"):
            uow.commit()


def recorded_sale(conninfo: str, shelf: Shelf) -> SaleId:
    opening = OpenStock(
        shelf.location_id, shelf.product_id, 5, Decimal("2.00"), FactTime.at(MORNING)
    )
    sale = RecordSale(
        shelf.location_id,
        f"SALE-{shelf.tag}",
        SaleChannel.SIMULATED,
        FactTime.at(MORNING + timedelta(minutes=5)),
        (SaleLine(shelf.product_id, 1, Decimal("3.49")),),
    )
    in_transaction(conninfo, lambda repository: repository.open_stock(opening))
    return in_transaction(
        conninfo, lambda repository: repository.record_sale(sale)
    ).sale_id


def test_sale_link_is_written_once(database_conninfo: str, shelf: Shelf) -> None:
    sale_id = recorded_sale(database_conninfo, shelf)
    with as_simulator(database_conninfo) as uow:
        open_physical(uow.connection, shelf, 5)
        demand_id = demand(uow.connection, shelf, requested=1, fulfilled=1)
        uow.commit()
    link = "UPDATE sim.demand_events SET sale_id = %s WHERE id = %s"

    with as_simulator(database_conninfo) as uow:
        uow.connection.execute(link, (sale_id, demand_id))
        uow.commit()
    with (
        as_simulator(database_conninfo) as uow,
        pytest.raises(errors.RestrictViolation, match="uma vez"),
    ):
        uow.connection.execute(link, (None, demand_id))
    with (
        as_simulator(database_conninfo) as uow,
        pytest.raises(errors.InsufficientPrivilege),
    ):
        uow.connection.execute(
            "UPDATE sim.demand_events SET fulfilled_qty = 0 WHERE id = %s",
            (demand_id,),
        )


def test_world_history_cannot_be_changed(admin: Admin, shelf: Shelf) -> None:
    open_physical(admin, shelf, 3)

    with pytest.raises(errors.RestrictViolation, match="imutável"):
        admin.execute(
            "UPDATE sim.physical_movements SET qty_delta = 9 WHERE product_id = %s",
            (shelf.product_id,),
        )
    with pytest.raises(errors.RestrictViolation, match="imutável"):
        admin.execute(
            "DELETE FROM sim.physical_movements WHERE product_id = %s",
            (shelf.product_id,),
        )


def test_database_holds_a_single_run(database_conninfo: str) -> None:
    insert_run = (
        "INSERT INTO sim.run (scenario_code, seed, variant, starts_at, horizon_days,"
        " config) VALUES ('teste', 42, 'BASELINE', %s, 28, '{}')"
    )
    with as_simulator(database_conninfo) as uow:  # sem commit: nada fica gravado
        uow.connection.execute(insert_run, (MORNING,))
        with pytest.raises(errors.UniqueViolation):
            uow.connection.execute(insert_run, (MORNING,))


@pytest.mark.parametrize(
    "role",
    [
        DatabaseRole.REPLENISHMENT_AGENT,
        DatabaseRole.SUPPLIER_AGENT,
        DatabaseRole.DOMAIN,
    ],
)
def test_only_simulator_and_evaluator_see_the_world(
    database_conninfo: str, role: DatabaseRole
) -> None:
    with UnitOfWork(database_conninfo, DatabaseRole.EVAL) as uow:
        uow.connection.execute("SELECT count(*) FROM sim.demand_events").fetchone()
    with (
        UnitOfWork(database_conninfo, role) as uow,
        pytest.raises(errors.InsufficientPrivilege),
    ):
        uow.connection.execute("SELECT count(*) FROM sim.demand_events")
