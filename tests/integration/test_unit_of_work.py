"""Testes da unidade de trabalho contra o PostgreSQL real."""

from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from psycopg.rows import TupleRow

from mercearia.infrastructure.db.unit_of_work import DatabaseRole, UnitOfWork

pytestmark = pytest.mark.integration

START = datetime(2026, 1, 5, 11, 0, tzinfo=UTC)
ADVANCE_CLOCK = "UPDATE core.store_clock SET current_at = %s"


def read_clock(admin: psycopg.Connection[TupleRow]) -> datetime:
    row = admin.execute("SELECT current_at FROM core.store_clock").fetchone()
    assert row is not None
    instant: datetime = row[0]
    return instant


@pytest.fixture
def clock(admin: psycopg.Connection[TupleRow]) -> datetime:
    """Garante o relógio da loja e devolve o instante atual dele."""
    admin.execute(
        "INSERT INTO core.store_clock (current_at) VALUES (%s)"
        " ON CONFLICT (id) DO NOTHING",
        (START,),
    )
    return read_clock(admin)


def test_assumes_the_requested_role(database_conninfo: str) -> None:
    with UnitOfWork(database_conninfo, DatabaseRole.EVAL) as uow:
        row = uow.connection.execute("SELECT current_user").fetchone()

    assert row == ("merc_eval",)


def test_commit_persists_and_closes_the_unit(
    database_conninfo: str, admin: psycopg.Connection[TupleRow], clock: datetime
) -> None:
    later = clock + timedelta(minutes=1)

    with UnitOfWork(database_conninfo, DatabaseRole.DOMAIN) as uow:
        uow.connection.execute(ADVANCE_CLOCK, (later,))
        uow.commit()
        with pytest.raises(RuntimeError, match="não está aberta"):
            uow.connection.execute("SELECT 1")

    assert read_clock(admin) == later


def test_leaving_without_commit_rolls_back(
    database_conninfo: str, admin: psycopg.Connection[TupleRow], clock: datetime
) -> None:
    with UnitOfWork(database_conninfo, DatabaseRole.DOMAIN) as uow:
        uow.connection.execute(ADVANCE_CLOCK, (clock + timedelta(hours=1),))

    assert read_clock(admin) == clock


def test_error_inside_the_block_rolls_back(
    database_conninfo: str, admin: psycopg.Connection[TupleRow], clock: datetime
) -> None:
    with (
        pytest.raises(ValueError, match="falha simulada"),
        UnitOfWork(database_conninfo, DatabaseRole.DOMAIN) as uow,
    ):
        uow.connection.execute(ADVANCE_CLOCK, (clock + timedelta(hours=1),))
        raise ValueError("falha simulada")

    assert read_clock(admin) == clock


def test_role_permissions_are_enforced(database_conninfo: str) -> None:
    with (
        UnitOfWork(database_conninfo, DatabaseRole.DOMAIN) as uow,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        uow.connection.execute("UPDATE core.stock_balances SET on_hand_qty = 0")


def test_statement_timeout_stops_slow_queries(database_conninfo: str) -> None:
    unit = UnitOfWork(database_conninfo, DatabaseRole.EVAL, statement_timeout_ms=50)

    with unit as uow, pytest.raises(psycopg.errors.QueryCanceled):
        uow.connection.execute("SELECT pg_sleep(1)")
