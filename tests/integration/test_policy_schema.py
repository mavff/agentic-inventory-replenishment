"""Tabelas da política: parâmetros da loja, registro dos cálculos e acesso."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import psycopg
import pytest
from psycopg import errors
from psycopg.rows import TupleRow

from mercearia.infrastructure.db.unit_of_work import DatabaseRole, UnitOfWork
from tests.integration.helpers import Shelf

pytestmark = pytest.mark.integration

Admin = psycopg.Connection[TupleRow]

COMPUTED_AT = datetime(2026, 1, 12, 11, 0, tzinfo=UTC)  # segunda D8, 08:00 local


@dataclass(frozen=True)
class Subject:
    store_id: int
    product_id: int
    supplier_id: int


@pytest.fixture
def subject(admin: Admin, shelf: Shelf) -> Subject:
    """Loja e produto do teste, mais um fornecedor próprio."""
    store = admin.execute(
        "SELECT store_id FROM core.locations WHERE id = %s", (shelf.location_id,)
    ).fetchone()
    supplier = admin.execute(
        "INSERT INTO core.suppliers (code, name, status, registered_at)"
        " VALUES (%s, 'Fornecedor de teste', 'ACTIVE', %s) RETURNING id",
        (f"FOR-{shelf.tag}", COMPUTED_AT),
    ).fetchone()
    assert store is not None and supplier is not None
    return Subject(store[0], shelf.product_id, supplier[0])


def plan_example(subject: Subject) -> dict[str, object]:
    """O exemplo do plano: S = 45, posição 30, necessidade 15, falta em D15."""
    return {
        "store_id": subject.store_id,
        "product_id": subject.product_id,
        "supplier_id": subject.supplier_id,
        "policy_version": "rs-1",
        "computed_at": COMPUTED_AT,
        "review_period_days": 7,
        "service_level": Decimal("0.950"),
        "z_value": Decimal("1.6449"),
        "demand_window_days": 28,
        "available_days": 28,
        "mean_daily_demand": Decimal("4.0000"),
        "std_daily_demand": Decimal("1.8000"),
        "lead_time_days": 2,
        "lead_time_std_days": Decimal("0.000"),
        "safety_stock": Decimal("8.8822"),
        "target_level": 45,
        "on_hand_qty": 18,
        "on_order_qty": 12,
        "committed_qty": 0,
        "inventory_position": 30,
        "net_need_qty": 15,
        "stockout_risk_on": datetime(2026, 1, 19).date(),
        "lost_units_if_wait": Decimal("6.00"),
    }


def insert_run(connection: psycopg.Connection[TupleRow], run: dict[str, object]) -> int:
    columns = ", ".join(run)
    values = ", ".join(f"%({name})s" for name in run)
    row = connection.execute(
        f"INSERT INTO core.policy_runs ({columns}) VALUES ({values}) RETURNING id",
        run,
    ).fetchone()
    assert row is not None
    run_id: int = row[0]
    return run_id


def test_domain_records_a_run_and_the_agent_reads_it(
    database_conninfo: str, subject: Subject
) -> None:
    run = plan_example(subject)
    with UnitOfWork(database_conninfo, DatabaseRole.DOMAIN) as uow:
        run_id = insert_run(uow.connection, run)
        uow.commit()

    with UnitOfWork(database_conninfo, DatabaseRole.REPLENISHMENT_AGENT) as uow:
        seen = uow.connection.execute(
            "SELECT target_level, net_need_qty, stockout_risk_on, lost_units_if_wait"
            " FROM replenishment_view.policy_runs WHERE id = %s",
            (run_id,),
        ).fetchone()

    assert seen == (45, 15, run["stockout_risk_on"], Decimal("6.00"))


Change = Callable[[dict[str, object]], None]


@pytest.mark.parametrize(
    ("change", "constraint"),
    [
        (
            lambda r: r.update(inventory_position=31, net_need_qty=14),
            "policy_runs_position_check",
        ),
        (lambda r: r.update(net_need_qty=14), "policy_runs_need_check"),
        (lambda r: r.update(available_days=29), "policy_runs_window_check"),
        (lambda r: r.update(stockout_risk_on=None), "policy_runs_risk_check"),
        (lambda r: r.update(service_level=Decimal("0.4")), "service_level_check"),
    ],
)
def test_inconsistent_run_is_refused(
    admin: Admin, subject: Subject, change: Change, constraint: str
) -> None:
    run = plan_example(subject)
    change(run)

    with pytest.raises(errors.CheckViolation, match=constraint):
        insert_run(admin, run)


def test_no_need_when_the_position_reaches_the_target(
    admin: Admin, subject: Subject
) -> None:
    run = plan_example(subject) | {
        "on_order_qty": 30,
        "inventory_position": 48,
        "net_need_qty": 0,
    }

    insert_run(admin, run)


def test_runs_and_store_policies_cannot_be_changed(
    admin: Admin, subject: Subject
) -> None:
    run_id = insert_run(admin, plan_example(subject))
    admin.execute(
        "INSERT INTO core.store_policies (store_id, valid_from, review_period_days,"
        " review_weekday, service_level) VALUES (%s, %s, 7, 1, 0.95)",
        (subject.store_id, COMPUTED_AT),
    )

    for statement, params in [
        ("UPDATE core.policy_runs SET target_level = 50 WHERE id = %s", (run_id,)),
        ("DELETE FROM core.policy_runs WHERE id = %s", (run_id,)),
        (
            "UPDATE core.store_policies SET service_level = 0.99 WHERE store_id = %s",
            (subject.store_id,),
        ),
    ]:
        with pytest.raises(errors.RestrictViolation, match="imutável"):
            admin.execute(statement, params)


def test_agent_sees_only_runs_up_to_the_store_clock(
    database_conninfo: str, admin: Admin, subject: Subject
) -> None:
    later = plan_example(subject) | {"computed_at": datetime(2027, 6, 1, tzinfo=UTC)}
    future_id = insert_run(admin, later)

    with UnitOfWork(database_conninfo, DatabaseRole.REPLENISHMENT_AGENT) as uow:
        seen = uow.connection.execute(
            "SELECT count(*) FROM replenishment_view.policy_runs WHERE id = %s",
            (future_id,),
        ).fetchone()

    assert seen == (0,)


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT count(*) FROM core.policy_runs",
        "INSERT INTO replenishment_view.policy_runs (policy_version) VALUES ('x')",
    ],
)
def test_agent_cannot_read_core_or_write_runs(
    database_conninfo: str, statement: str
) -> None:
    with (
        UnitOfWork(database_conninfo, DatabaseRole.REPLENISHMENT_AGENT) as uow,
        pytest.raises(errors.InsufficientPrivilege),
    ):
        uow.connection.execute(statement)


def test_pilot_store_reviews_weekly_on_mondays_at_95_percent(
    run_conninfo: str,
) -> None:
    with psycopg.connect(run_conninfo, autocommit=True) as admin:
        admin.execute(
            "INSERT INTO core.store_clock (current_at) VALUES (%s)",
            (COMPUTED_AT + timedelta(days=1),),
        )

    with UnitOfWork(run_conninfo, DatabaseRole.REPLENISHMENT_AGENT) as uow:
        policy = uow.connection.execute(
            "SELECT p.review_period_days, p.review_weekday, p.service_level"
            " FROM replenishment_view.current_store_policies AS p"
        ).fetchall()

    assert policy == [(7, 1, Decimal("0.950"))]
