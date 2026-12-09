"""Propriedades da política (R,S), verificadas com casos gerados pelo Hypothesis.

Para quaisquer números válidos, valem:

1. o alvo S cobre pelo menos a procura esperada e nunca cai quando o nível de
   serviço sobe;
2. a necessidade leva a posição até o alvo, e nunca é negativa;
3. o arredondamento cobre a necessidade com caixas inteiras e, sem o mínimo
   do fornecedor, sobra menos de uma caixa;
4. a projeção conserva as unidades: saldo inicial + chegadas = vendido + saldo
   final, e vendido + perdido = procura média x dias;
5. dias com falta não mudam a estimativa da procura.
"""

from datetime import date, timedelta
from math import ceil

import pytest
from hypothesis import given
from hypothesis import strategies as st

from mercearia.replenishment.forecast import DaySales, DemandEstimate, estimate_demand
from mercearia.replenishment.packs import PackRule, round_to_packs
from mercearia.replenishment.policy import (
    InventoryPosition,
    LeadTime,
    PolicyParameters,
    net_need,
    target_level,
)
from mercearia.replenishment.projection import Arrival, project

START = date(2026, 1, 5)

demands = st.builds(
    DemandEstimate,
    window_days=st.just(28),
    available_days=st.just(28),
    mean_daily=st.floats(0, 50),
    std_daily=st.floats(0, 20),
)
levels = st.floats(0.5, 0.999)
lead_times = st.builds(LeadTime, days=st.integers(0, 10), std_days=st.floats(0, 3))
reviews = st.integers(1, 14)


@given(demands, reviews, levels, levels, lead_times)
def test_target_covers_demand_and_grows_with_service_level(
    demand: DemandEstimate, review: int, low: float, high: float, lead: LeadTime
) -> None:
    low, high = sorted((low, high))
    lower = target_level(demand, PolicyParameters(review, low), lead)
    higher = target_level(demand, PolicyParameters(review, high), lead)

    assert lower.target_qty >= ceil(round(lower.mean_demand, 6))
    assert higher.target_qty >= lower.target_qty


@given(
    demands,
    lead_times,
    st.integers(-20, 200),
    st.integers(0, 100),
    st.integers(0, 30),
)
def test_need_brings_the_position_up_to_the_target(
    demand: DemandEstimate, lead: LeadTime, on_hand: int, on_order: int, committed: int
) -> None:
    target = target_level(demand, PolicyParameters(7, 0.95), lead)
    position = InventoryPosition(on_hand, on_order, committed)

    need = net_need(target, position)

    assert need >= 0
    assert position.total_qty + need >= target.target_qty
    assert (need == 0) == (position.total_qty >= target.target_qty)


@given(st.integers(0, 500), st.integers(1, 48), st.integers(1, 5))
def test_rounding_covers_the_need_with_whole_packs(
    need: int, pack_size: int, min_packs: int
) -> None:
    order = round_to_packs(need, PackRule(pack_size, min_packs))

    assert order.qty >= need
    assert order.qty % pack_size == 0
    assert (order.qty == 0) == (need == 0)
    if not order.raised_to_minimum:
        assert order.extra_qty < pack_size


@given(
    st.integers(0, 100),
    st.floats(0, 30),
    st.lists(st.tuples(st.integers(0, 13), st.integers(0, 60)), max_size=4),
)
def test_projection_conserves_units(
    on_hand: int, mean: float, raw_arrivals: list[tuple[int, int]]
) -> None:
    arrivals = [Arrival(START + timedelta(days=d), q) for d, q in raw_arrivals]

    projection = project(on_hand, arrivals, mean, START, days=14)

    arrived = sum(a.qty for a in arrivals)
    final = projection.days[-1].closing_qty
    lost = sum(d.lost_qty for d in projection.days)
    sold = on_hand + arrived - final
    assert all(d.closing_qty >= 0 and d.lost_qty >= 0 for d in projection.days)
    assert sold + lost == pytest.approx(mean * 14, abs=1e-4)


@given(
    st.lists(st.integers(0, 40), min_size=2, max_size=28),
    st.lists(st.integers(0, 40), max_size=10),
)
def test_days_with_stockout_never_change_the_estimate(
    available: list[int], censored: list[int]
) -> None:
    history = [
        DaySales(START + timedelta(days=i), qty, True)
        for i, qty in enumerate(available)
    ]
    offset = len(history)
    with_censored = history + [
        DaySales(START + timedelta(days=offset + i), qty, False)
        for i, qty in enumerate(censored)
    ]

    base, mixed = estimate_demand(history), estimate_demand(with_censored)

    assert (mixed.mean_daily, mixed.std_daily) == (base.mean_daily, base.std_daily)
