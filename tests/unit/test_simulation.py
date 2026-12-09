"""Testes do domínio da simulação (sem banco): cenário, sorteios e mundo."""

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime, time
from decimal import Decimal
from statistics import mean

import pytest

from mercearia.simulation.demand import Customer, PoissonDemand, SyncDelays
from mercearia.simulation.random_streams import RandomStreams
from mercearia.simulation.scenario import ProductDemand, Scenario
from mercearia.simulation.world import World

MONDAY = date(2026, 1, 5)
SATURDAY = date(2026, 1, 10)
WATER = ProductDemand("SIM-AGUA-1500", mean_daily=6.0, opening_qty=40)
COKE = ProductDemand("SIM-COCA-350", mean_daily=8.0, opening_qty=60)


def scenario(*products: ProductDemand, horizon_days: int = 28) -> Scenario:
    return Scenario(
        code="teste",
        store_code="LJ-001",
        location_code="VENDA",
        timezone="America/Sao_Paulo",
        starts_on=MONDAY,
        horizon_days=horizon_days,
        opens_at=time(7, 0),
        closes_at=time(23, 0),
        weekday_factors=(1.0, 1.0, 1.0, 1.0, 1.0, 1.3, 1.2),
        sync_delay_minutes=(1, 10),
        products=products or (WATER, COKE),
        opening_cost_ratio=Decimal("0.65"),
    )


def demand(sample: Scenario, seed: int = 42) -> PoissonDemand:
    return PoissonDemand(sample, RandomStreams(seed))


def test_same_seed_gives_the_same_customers() -> None:
    first = demand(scenario()).customers(MONDAY)
    second = demand(scenario()).customers(MONDAY)

    assert first == second
    assert first != demand(scenario(), seed=43).customers(MONDAY)


def test_a_product_demand_does_not_depend_on_the_others() -> None:
    alone = demand(scenario(WATER)).customers(MONDAY)
    together = demand(scenario(WATER, COKE)).customers(MONDAY)

    assert alone == [c for c in together if c.sku == WATER.sku]


def test_customers_arrive_in_order_while_the_store_is_open() -> None:
    sample = scenario()
    customers = demand(sample).customers(MONDAY)

    opening = datetime(2026, 1, 5, 10, 0, tzinfo=UTC)  # 7h em São Paulo
    closing = datetime(2026, 1, 6, 2, 0, tzinfo=UTC)  # 23h em São Paulo
    assert customers == sorted(customers)
    assert all(opening <= c.arrives_at < closing for c in customers)
    assert all(c.qty == 1 for c in customers)


def test_daily_demand_follows_the_mean_and_the_weekday_factor() -> None:
    sample = scenario(WATER, horizon_days=364)
    model = demand(sample)
    weekdays = [d for d in sample.days() if d.weekday() < 5]
    saturdays = [d for d in sample.days() if d.weekday() == 5]

    weekday_mean = mean(len(model.customers(d)) for d in weekdays)
    saturday_mean = mean(len(model.customers(d)) for d in saturdays)

    assert weekday_mean == pytest.approx(6.0, abs=0.4)
    assert saturday_mean == pytest.approx(7.8, abs=0.9)


def test_zero_factor_means_closed_for_demand() -> None:
    closed_monday = replace(scenario(), weekday_factors=(0.0, 1, 1, 1, 1, 1, 1))

    assert demand(closed_monday).customers(MONDAY) == []
    assert demand(closed_monday).customers(SATURDAY) != []


def test_sync_delays_stay_in_range_and_repeat_with_the_seed() -> None:
    delays = SyncDelays(scenario(), RandomStreams(42))

    drawn = delays.draw(WATER.sku, MONDAY, 50)

    assert drawn == SyncDelays(scenario(), RandomStreams(42)).draw(
        WATER.sku, MONDAY, 50
    )
    assert all(60 <= d.total_seconds() <= 600 for d in drawn)


def test_world_serves_what_exists_and_never_goes_negative() -> None:
    world = World({WATER.sku: 2})
    at = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)

    assert world.serve(Customer(at, WATER.sku, qty=1)) == 1
    assert world.serve(Customer(at, WATER.sku, qty=3)) == 1
    assert world.serve(Customer(at, WATER.sku, qty=1)) == 0
    assert world.on_hand(WATER.sku) == 0


def test_world_refuses_unknown_product() -> None:
    world = World({WATER.sku: 2})

    with pytest.raises(KeyError, match="SIM-COCA-350"):
        world.serve(Customer(datetime(2026, 1, 5, tzinfo=UTC), COKE.sku))


Change = Callable[[Scenario], Scenario]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda s: replace(s, horizon_days=0), "horizonte"),
        (lambda s: replace(s, opens_at=time(23, 0)), "abrir antes de fechar"),
        (lambda s: replace(s, weekday_factors=(1.0,) * 6), "cada dia da semana"),
        (lambda s: replace(s, weekday_factors=(1.0,) * 6 + (-1.0,)), "negativo"),
        (lambda s: replace(s, sync_delay_minutes=(10, 1)), "sincronização"),
        (lambda s: replace(s, products=(WATER, WATER)), "repetido"),
        (lambda s: replace(s, opening_cost_ratio=Decimal("0")), "custo inicial"),
        (lambda s: replace(s, opening_cost_ratio=Decimal("1.2")), "custo inicial"),
    ],
)
def test_invalid_scenarios_are_refused(change: Change, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        change(scenario())


def test_opening_cost_is_a_share_of_the_price() -> None:
    assert scenario().opening_unit_cost(Decimal("4.99")) == Decimal("3.2435")
