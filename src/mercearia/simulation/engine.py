"""Motor da simulação: faz os dias passarem e registra o que o mundo viveu.

Para cada dia: sorteia os clientes, atende pelo estoque físico, grava a verdade
no schema sim, avança o relógio da loja, registra as vendas pelo serviço de
estoque e liga cada procura ao seu cupom. O motor não decide nada: compras e
reposição chegam no incremento 3, com a política.
"""

import hashlib
import json
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import cast

from mercearia.inventory.domain import OpenStock, RecordSale, SaleChannel, SaleLine
from mercearia.shared.types import FactTime
from mercearia.simulation.demand import PoissonDemand, SyncDelays
from mercearia.simulation.ports import (
    DemandEventId,
    DemandOutcome,
    RunRecord,
    StoreCatalog,
    StoreClock,
    StoreLayout,
    StoreRegister,
    WorldRecorder,
)
from mercearia.simulation.random_streams import RandomStreams
from mercearia.simulation.scenario import Scenario
from mercearia.simulation.world import World


@dataclass(frozen=True, slots=True)
class ProductSummary:
    """O que aconteceu com um produto ao longo da execução."""

    sku: str
    opening_qty: int
    demand_qty: int
    served_qty: int
    lost_qty: int
    lost_revenue: Decimal
    closing_qty: int

    @property
    def fill_rate(self) -> float:
        """Fração da procura atendida (1,0 quando não houve procura)."""
        return self.served_qty / self.demand_qty if self.demand_qty else 1.0


@dataclass(frozen=True, slots=True)
class SimulationReport:
    """Resumo da execução; o mesmo cenário com a mesma semente dá o mesmo hash."""

    scenario_code: str
    seed: int
    horizon_days: int
    products: tuple[ProductSummary, ...]
    events_hash: str

    @property
    def lost_revenue(self) -> Decimal:
        return sum((p.lost_revenue for p in self.products), Decimal("0.00"))


@dataclass(slots=True)
class _Tally:
    demand_qty: int = 0
    served_qty: int = 0
    lost_qty: int = 0
    lost_revenue: Decimal = Decimal("0.00")


class SimulationEngine:
    """Roda um cenário num banco próprio, do primeiro ao último dia."""

    def __init__(
        self,
        catalog: StoreCatalog,
        recorder_for: Callable[[StoreLayout], WorldRecorder],
        clock: StoreClock,
        store: StoreRegister,
    ) -> None:
        self._catalog = catalog
        self._recorder_for = recorder_for
        self._clock = clock
        self._store = store

    def run(
        self, scenario: Scenario, seed: int, variant: str = "BASELINE"
    ) -> SimulationReport:
        skus = [product.sku for product in scenario.products]
        layout = self._catalog.layout(scenario.store_code, scenario.location_code, skus)
        recorder = self._recorder_for(layout)
        streams = RandomStreams(seed)
        demand = PoissonDemand(scenario, streams)
        delays = SyncDelays(scenario, streams)
        opening = {product.sku: product.opening_qty for product in scenario.products}
        world = World(opening)

        self._open(scenario, seed, variant, layout, recorder, opening)
        tallies: dict[str, _Tally] = defaultdict(_Tally)
        digest = hashlib.sha256()
        for day in scenario.days():
            outcomes = _serve_day(day, demand, delays, world)
            demand_ids = recorder.record_demand(outcomes)
            self._register_sales(
                layout, recorder, list(zip(demand_ids, outcomes, strict=True))
            )
            for outcome in outcomes:
                _count(tallies[outcome.customer.sku], outcome, layout)
                digest.update(_fingerprint(outcome))

        summaries = tuple(
            ProductSummary(
                sku=sku,
                opening_qty=opening[sku],
                demand_qty=tallies[sku].demand_qty,
                served_qty=tallies[sku].served_qty,
                lost_qty=tallies[sku].lost_qty,
                lost_revenue=tallies[sku].lost_revenue,
                closing_qty=world.on_hand(sku),
            )
            for sku in skus
        )
        return SimulationReport(
            scenario.code, seed, scenario.horizon_days, summaries, digest.hexdigest()
        )

    def _open(
        self,
        scenario: Scenario,
        seed: int,
        variant: str,
        layout: StoreLayout,
        recorder: WorldRecorder,
        opening: dict[str, int],
    ) -> None:
        """Registra a execução e o mesmo estoque inicial no mundo e na loja."""
        start = scenario.starts_at
        self._clock.advance_to(start)
        recorder.start_run(
            RunRecord(
                scenario.code,
                seed,
                variant,
                start,
                scenario.horizon_days,
                _config(scenario),
            )
        )
        recorder.open_stock(opening, start)
        for sku, qty in opening.items():
            price = layout.prices.price_at(sku, start)
            self._store.open_stock(
                OpenStock(
                    layout.location_id,
                    layout.product_ids[sku],
                    qty,
                    scenario.opening_unit_cost(price),
                    FactTime.at(start),
                )
            )

    def _register_sales(
        self,
        layout: StoreLayout,
        recorder: WorldRecorder,
        served: list[tuple[DemandEventId, DemandOutcome]],
    ) -> None:
        """Registra as vendas do dia na loja e liga cada uma à sua procura."""
        sold = sorted(
            (
                (demand_id, outcome)
                for demand_id, outcome in served
                if outcome.fulfilled_qty
            ),
            key=lambda pair: _recorded_at(pair[1]),
        )
        if not sold:
            return
        # A loja só aceita o que já pode saber (R28): o relógio vem antes.
        self._clock.advance_to(_recorded_at(sold[-1][1]))
        sales = [_sale(layout, demand_id, outcome) for demand_id, outcome in sold]
        recorded = self._store.record_sales(sales)
        recorder.link_sales(
            {
                demand_id: result.sale_id
                for (demand_id, _), result in zip(sold, recorded, strict=True)
            }
        )


def _serve_day(
    day: date, demand: PoissonDemand, delays: SyncDelays, world: World
) -> list[DemandOutcome]:
    """Atende os clientes do dia na ordem de chegada, pelo estoque físico."""
    customers = demand.customers(day)
    per_sku: dict[str, int] = defaultdict(int)
    for customer in customers:
        per_sku[customer.sku] += 1
    pending: dict[str, Iterator[timedelta]] = {
        sku: iter(delays.draw(sku, day, count)) for sku, count in per_sku.items()
    }
    outcomes: list[DemandOutcome] = []
    for customer in customers:
        delay = next(pending[customer.sku])
        fulfilled = world.serve(customer)
        planned = customer.arrives_at + delay if fulfilled else None
        outcomes.append(DemandOutcome(customer, fulfilled, planned))
    return outcomes


def _sale(
    layout: StoreLayout, demand_id: DemandEventId, outcome: DemandOutcome
) -> RecordSale:
    customer = outcome.customer
    price = layout.prices.price_at(customer.sku, customer.arrives_at)
    return RecordSale(
        layout.location_id,
        f"DEM-{demand_id}",
        SaleChannel.SIMULATED,
        FactTime(customer.arrives_at, _recorded_at(outcome)),
        (SaleLine(layout.product_ids[customer.sku], outcome.fulfilled_qty, price),),
    )


def _recorded_at(outcome: DemandOutcome) -> datetime:
    if outcome.planned_recorded_at is None:
        raise ValueError("procura sem venda não tem instante de registro")
    return outcome.planned_recorded_at


def _count(tally: _Tally, outcome: DemandOutcome, layout: StoreLayout) -> None:
    customer = outcome.customer
    tally.demand_qty += customer.qty
    tally.served_qty += outcome.fulfilled_qty
    tally.lost_qty += outcome.lost_qty
    if outcome.lost_qty:
        price = layout.prices.price_at(customer.sku, customer.arrives_at)
        tally.lost_revenue += outcome.lost_qty * price


def _fingerprint(outcome: DemandOutcome) -> bytes:
    customer = outcome.customer
    recorded = (
        outcome.planned_recorded_at.isoformat() if outcome.planned_recorded_at else ""
    )
    line = (
        f"{customer.sku}|{customer.arrives_at.isoformat()}|{customer.qty}|"
        f"{outcome.fulfilled_qty}|{recorded}\n"
    )
    return line.encode()


def _config(scenario: Scenario) -> dict[str, object]:
    """Cópia dos parâmetros do cenário para reproduzir a execução (sim.run)."""
    return cast(
        dict[str, object], json.loads(json.dumps(asdict(scenario), default=str))
    )
