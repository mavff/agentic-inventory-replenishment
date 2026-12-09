"""Testes do motor da simulação com portas em memória (sem banco)."""

from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, time
from decimal import Decimal

from mercearia.inventory.domain import OpenStock, RecordSale
from mercearia.inventory.ports import MovementRecorded, SaleRecorded
from mercearia.shared.types import LocationId, MovementId, ProductId, SaleId
from mercearia.simulation.engine import SimulationEngine, SimulationReport
from mercearia.simulation.ports import (
    DemandEventId,
    DemandOutcome,
    PriceBook,
    RunRecord,
    StoreLayout,
)
from mercearia.simulation.scenario import ProductDemand, Scenario

PRICES_FROM = datetime(2026, 1, 1, 3, 0, tzinfo=UTC)
WATER, COKE = "SIM-AGUA-1500", "SIM-COCA-350"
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
        ProductDemand(WATER, mean_daily=4.0, opening_qty=6),
        ProductDemand(COKE, mean_daily=6.0, opening_qty=40),
    ),
    opening_cost_ratio=Decimal("0.65"),
)
LAYOUT = StoreLayout(
    LocationId(1),
    {WATER: ProductId(1), COKE: ProductId(2)},
    PriceBook(
        {
            WATER: ((PRICES_FROM, Decimal("3.49")),),
            COKE: ((PRICES_FROM, Decimal("4.99")),),
        }
    ),
)


class FakeCatalog:
    def layout(
        self, store_code: str, location_code: str, skus: Sequence[str]
    ) -> StoreLayout:
        return LAYOUT


class FakeClock:
    def __init__(self) -> None:
        self.now = SCENARIO.starts_at

    def advance_to(self, instant: datetime) -> datetime:
        self.now = max(self.now, instant)
        return self.now


class FakeRecorder:
    def __init__(self) -> None:
        self.runs: list[RunRecord] = []
        self.opening: Mapping[str, int] = {}
        self.outcomes: dict[DemandEventId, DemandOutcome] = {}
        self.links: dict[DemandEventId, SaleId] = {}

    def start_run(self, run: RunRecord) -> None:
        self.runs.append(run)

    def open_stock(self, opening: Mapping[str, int], at: datetime) -> None:
        self.opening = dict(opening)

    def record_demand(self, outcomes: Sequence[DemandOutcome]) -> list[DemandEventId]:
        ids = []
        for outcome in outcomes:
            demand_id = DemandEventId(len(self.outcomes) + 1)
            self.outcomes[demand_id] = outcome
            ids.append(demand_id)
        return ids

    def link_sales(self, links: Mapping[DemandEventId, SaleId]) -> None:
        self.links.update(links)


class FakeStore:
    """Registro da loja que, como o banco, recusa vendas do futuro (R28)."""

    def __init__(self, clock: FakeClock) -> None:
        self.clock = clock
        self.openings: list[OpenStock] = []
        self.sales: list[RecordSale] = []

    def open_stock(self, command: OpenStock) -> MovementRecorded:
        self.openings.append(command)
        return MovementRecorded(MovementId(len(self.openings)), replayed=False)

    def record_sales(self, commands: Sequence[RecordSale]) -> list[SaleRecorded]:
        results = []
        for command in commands:
            if command.times.recorded_at > self.clock.now:
                raise AssertionError("venda registrada antes de o relógio chegar")
            self.sales.append(command)
            sale_id = SaleId(len(self.sales))
            results.append(SaleRecorded(sale_id, (MovementId(sale_id),), False))
        return results


def run(seed: int = 42) -> tuple[SimulationReport, FakeRecorder, FakeStore]:
    clock = FakeClock()
    recorder, store = FakeRecorder(), FakeStore(clock)
    engine = SimulationEngine(FakeCatalog(), lambda _: recorder, clock, store)
    return engine.run(SCENARIO, seed), recorder, store


def test_same_seed_gives_the_same_report() -> None:
    first, _, _ = run()
    second, _, _ = run()

    assert first == second
    assert first.events_hash != run(seed=43)[0].events_hash


def test_world_and_store_start_with_the_same_stock() -> None:
    _, recorder, store = run()

    assert recorder.opening == {WATER: 6, COKE: 40}
    assert [(o.qty, o.unit_cost) for o in store.openings] == [
        (6, Decimal("2.2685")),
        (40, Decimal("3.2435")),
    ]
    assert recorder.runs[0].seed == 42


def test_every_served_demand_becomes_one_linked_sale() -> None:
    _, recorder, store = run()

    served = {i for i, o in recorder.outcomes.items() if o.fulfilled_qty}
    assert set(recorder.links) == served
    assert len(store.sales) == len(served)
    assert all(sale.external_ref.startswith("DEM-") for sale in store.sales)


def test_stock_runs_out_and_lost_sales_are_counted() -> None:
    report, _, _ = run()

    water = next(p for p in report.products if p.sku == WATER)
    assert water.served_qty == 6
    assert water.closing_qty == 0
    assert water.lost_qty == water.demand_qty - water.served_qty > 0
    assert water.lost_revenue == water.lost_qty * Decimal("3.49")
    for product in report.products:
        assert product.closing_qty == product.opening_qty - product.served_qty >= 0


def test_reports_differ_when_the_scenario_differs() -> None:
    clock = FakeClock()
    recorder = FakeRecorder()
    engine = SimulationEngine(
        FakeCatalog(), lambda _: recorder, clock, FakeStore(clock)
    )
    shorter = engine.run(replace(SCENARIO, horizon_days=3), 42)

    assert shorter.events_hash != run()[0].events_hash
