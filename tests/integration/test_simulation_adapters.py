"""Adaptadores da simulação no PostgreSQL: cadastro, mundo e relógio."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import psycopg
import pytest
from psycopg import errors

from mercearia.infrastructure.db.inventory_transaction import (
    postgres_inventory_transactions,
)
from mercearia.infrastructure.db.store_catalog import PostgresStoreCatalog
from mercearia.infrastructure.db.store_clock import PostgresStoreClock
from mercearia.infrastructure.db.world_recorder import PostgresWorldRecorder
from mercearia.inventory.domain import OpenStock, RecordSale, SaleChannel, SaleLine
from mercearia.inventory.service import InventoryService
from mercearia.shared.types import FactTime
from mercearia.simulation.demand import Customer
from mercearia.simulation.ports import (
    DemandEventId,
    DemandOutcome,
    RunRecord,
    StoreLayout,
)

pytestmark = pytest.mark.integration

START = datetime(2026, 1, 5, 10, 0, tzinfo=UTC)  # 7h em São Paulo
COKE, WATER = "SIM-COCA-350", "SIM-AGUA-1500"


def start_clock(conninfo: str, at: datetime = START) -> None:
    with psycopg.connect(conninfo, autocommit=True) as admin:
        admin.execute("INSERT INTO core.store_clock (current_at) VALUES (%s)", (at,))


def pilot_layout(conninfo: str) -> StoreLayout:
    return PostgresStoreCatalog(conninfo).layout("LJ-001", "VENDA", [COKE, WATER])


def physical_stock(conninfo: str) -> dict[int, int]:
    with psycopg.connect(conninfo) as admin:
        rows = admin.execute("SELECT product_id, qty FROM sim.physical_stock")
        return {product_id: qty for product_id, qty in rows}


def test_catalog_resolves_ids_and_prices_in_force(run_conninfo: str) -> None:
    layout = pilot_layout(run_conninfo)

    assert set(layout.product_ids) == {COKE, WATER}
    assert layout.prices.price_at(COKE, START) == Decimal("4.99")
    with pytest.raises(LookupError, match="sem preço vigente"):
        layout.prices.price_at(COKE, datetime(2025, 12, 31, tzinfo=UTC))


def test_catalog_refuses_codes_outside_the_master_data(run_conninfo: str) -> None:
    catalog = PostgresStoreCatalog(run_conninfo)

    with pytest.raises(LookupError, match="SIM-NAO-EXISTE"):
        catalog.layout("LJ-001", "VENDA", [COKE, "SIM-NAO-EXISTE"])
    with pytest.raises(LookupError, match="local DEPOSITO"):
        catalog.layout("LJ-001", "DEPOSITO", [COKE])


def test_clock_only_moves_forward(run_conninfo: str) -> None:
    clock = PostgresStoreClock(run_conninfo)
    with pytest.raises(LookupError, match="não foi iniciado"):
        clock.advance_to(START)
    start_clock(run_conninfo)

    later = START + timedelta(hours=3)
    assert clock.advance_to(later) == later
    assert clock.advance_to(START) == later
    with pytest.raises(ValueError, match="fuso"):
        clock.advance_to(datetime(2026, 1, 5, 12, 0))


def test_recorder_writes_the_world_and_links_the_sale(run_conninfo: str) -> None:
    start_clock(run_conninfo)
    layout = pilot_layout(run_conninfo)
    recorder = PostgresWorldRecorder(run_conninfo, layout)
    run = RunRecord("teste", 42, "BASELINE", START, 28, {"sync_delay_minutes": [1, 10]})
    recorder.start_run(run)
    recorder.open_stock({COKE: 1, WATER: 5}, START)
    arrived, recorded = START + timedelta(minutes=5), START + timedelta(minutes=9)

    demand_ids = recorder.record_demand(
        [
            DemandOutcome(Customer(arrived, COKE), 1, recorded),
            DemandOutcome(Customer(arrived + timedelta(minutes=1), COKE), 0, None),
        ]
    )

    coke_id, water_id = layout.product_ids[COKE], layout.product_ids[WATER]
    assert physical_stock(run_conninfo) == {coke_id: 0, water_id: 5}
    with pytest.raises(errors.UniqueViolation):
        recorder.start_run(run)

    service = InventoryService(postgres_inventory_transactions(run_conninfo))
    service.open_stock(
        OpenStock(layout.location_id, coke_id, 1, Decimal("2.80"), FactTime.at(START))
    )
    PostgresStoreClock(run_conninfo).advance_to(recorded)  # R28: nada do futuro
    sale = service.record_sale(
        RecordSale(
            layout.location_id,
            f"DEM-{demand_ids[0]}",
            SaleChannel.SIMULATED,
            FactTime(arrived, recorded),
            (SaleLine(coke_id, 1, layout.prices.price_at(COKE, arrived)),),
        )
    )
    recorder.link_sales({demand_ids[0]: sale.sale_id})

    with psycopg.connect(run_conninfo) as admin:
        linked = admin.execute(
            "SELECT sale_id, lost_qty FROM sim.demand_events ORDER BY id"
        ).fetchall()
    assert linked == [(sale.sale_id, 0), (None, 1)]
    with pytest.raises(LookupError, match="não existe"):
        recorder.link_sales({DemandEventId(999_999): sale.sale_id})
