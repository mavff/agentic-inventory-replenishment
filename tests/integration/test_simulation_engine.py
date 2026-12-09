"""O motor da simulação de ponta a ponta, num banco próprio da execução."""

from datetime import date, time
from decimal import Decimal

import psycopg
import pytest

from mercearia.infrastructure.db.inventory_transaction import (
    postgres_inventory_transactions,
)
from mercearia.infrastructure.db.store_catalog import PostgresStoreCatalog
from mercearia.infrastructure.db.store_clock import PostgresStoreClock
from mercearia.infrastructure.db.world_recorder import PostgresWorldRecorder
from mercearia.inventory.service import InventoryService
from mercearia.simulation.engine import SimulationEngine
from mercearia.simulation.scenario import ProductDemand, Scenario

pytestmark = pytest.mark.integration

SCENARIO = Scenario(
    code="teste",
    store_code="LJ-001",
    location_code="VENDA",
    timezone="America/Sao_Paulo",
    starts_on=date(2026, 1, 5),
    horizon_days=7,
    opens_at=time(7, 0),
    closes_at=time(23, 0),
    weekday_factors=(1.0, 1.0, 1.0, 1.0, 1.0, 1.3, 1.2),
    sync_delay_minutes=(1, 10),
    products=(
        ProductDemand("SIM-COCA-350", mean_daily=6.0, opening_qty=10),
        ProductDemand("SIM-AGUA-1500", mean_daily=4.0, opening_qty=8),
        ProductDemand("SIM-BIS-ORIG", mean_daily=3.0, opening_qty=2),
    ),
    opening_cost_ratio=Decimal("0.65"),
)

# Consulta E3 de docs/database/20-simulation.md: mundo x registro.
WORLD_VS_STORE = """
    WITH unsynced AS (
        SELECT location_id, product_id, SUM(fulfilled_qty) AS qty
        FROM sim.demand_events
        WHERE fulfilled_qty > 0 AND sale_id IS NULL
        GROUP BY location_id, product_id
    )
    SELECT p.location_id, p.product_id
    FROM sim.physical_stock AS p
    JOIN core.stock_balances AS b USING (location_id, product_id)
    LEFT JOIN unsynced AS u USING (location_id, product_id)
    WHERE p.qty <> b.on_hand_qty - COALESCE(u.qty, 0)
"""


def engine_for(conninfo: str) -> SimulationEngine:
    return SimulationEngine(
        PostgresStoreCatalog(conninfo),
        lambda layout: PostgresWorldRecorder(conninfo, layout),
        PostgresStoreClock(conninfo),
        InventoryService(postgres_inventory_transactions(conninfo)),
    )


def test_engine_keeps_the_world_and_the_store_consistent(run_conninfo: str) -> None:
    with psycopg.connect(run_conninfo, autocommit=True) as admin:
        admin.execute(
            "INSERT INTO core.store_clock (current_at) VALUES (%s)",
            (SCENARIO.starts_at,),
        )

    report = engine_for(run_conninfo).run(SCENARIO, seed=42)

    with psycopg.connect(run_conninfo) as admin:
        mismatches = admin.execute(WORLD_VS_STORE).fetchall()
        unlinked = admin.execute(
            "SELECT count(*) FROM sim.demand_events"
            " WHERE fulfilled_qty > 0 AND sale_id IS NULL"
        ).fetchone()
        sold = admin.execute("SELECT count(*) FROM core.sales").fetchone()
        balances: dict[str, int] = dict(
            admin.execute(
                "SELECT p.sku, b.on_hand_qty FROM core.stock_balances AS b"
                " JOIN core.products AS p ON p.id = b.product_id"
            ).fetchall()
        )
        run_row = admin.execute("SELECT scenario_code, seed FROM sim.run").fetchone()

    assert mismatches == []
    assert unlinked == (0,)
    assert sold == (sum(p.served_qty for p in report.products),)
    assert balances == {p.sku: p.closing_qty for p in report.products}
    assert run_row == ("teste", 42)
    bis = next(p for p in report.products if p.sku == "SIM-BIS-ORIG")
    assert bis.closing_qty == 0 and bis.lost_qty > 0
