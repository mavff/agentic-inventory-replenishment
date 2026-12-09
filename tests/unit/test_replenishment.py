"""Testes da política (R,S) com o exemplo do plano: água, fardo de 6, Alfa.

Segunda-feira D8, revisão semanal (R = 7), prazo da Alfa L = 2, nível de
serviço de 95%, procura média de 4 un/dia com desvio de 1,8. Na prateleira há
18 un e o PO-0007 traz 12 un em D9.
"""

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from mercearia.replenishment.forecast import (
    DaySales,
    DemandEstimate,
    InsufficientHistory,
    StockChange,
    daily_history,
    estimate_demand,
)
from mercearia.replenishment.packs import PackRule, round_to_packs
from mercearia.replenishment.policy import (
    InventoryPosition,
    LeadTime,
    LeadTimeBasis,
    PolicyParameters,
    net_need,
    target_level,
)
from mercearia.replenishment.projection import Arrival, project
from mercearia.replenishment.review import review_product
from mercearia.shared.types import ProductId, StoreId, SupplierId

D1 = date(2026, 1, 5)  # uma segunda-feira
D8 = D1 + timedelta(days=7)
WATER = DemandEstimate(window_days=28, available_days=28, mean_daily=4.0, std_daily=1.8)
WEEKLY_95 = PolicyParameters(review_period_days=7, service_level=0.95)
ALFA = LeadTime(days=2)
PO_0007 = Arrival(D8 + timedelta(days=1), 12)


def day(n: int) -> date:
    return D1 + timedelta(days=n - 1)


def test_target_for_the_plan_example_is_45() -> None:
    target = target_level(WATER, WEEKLY_95, ALFA)

    assert target.horizon_days == 9
    assert target.mean_demand == pytest.approx(36)
    assert target.std_demand == pytest.approx(5.4)
    assert target.safety_stock == pytest.approx(8.88, abs=0.01)
    assert target.target_qty == 45


def test_need_of_15_becomes_three_packs_of_six() -> None:
    position = InventoryPosition(on_hand_qty=18, on_order_qty=12)
    need = net_need(target_level(WATER, WEEKLY_95, ALFA), position)

    order = round_to_packs(need, PackRule(pack_size=6))

    assert (need, order.packs, order.qty, order.extra_qty) == (15, 3, 18, 3)
    assert order.explain(WATER.mean_daily) == (
        "necessidade de 15 un; caixa de 6 → 3 caixa(s) = 18 un; "
        "3 un a mais, cerca de 0,75 dia(s) de procura"
    )


def test_without_a_new_order_the_water_runs_out_on_d15() -> None:
    projection = project(18, [PO_0007], WATER.mean_daily, D8, days=9)

    closing = [d.closing_qty for d in projection.days]
    assert closing[:7] == [14, 22, 18, 14, 10, 6, 2]
    assert projection.stockout_on == day(15)
    # Esperar a próxima revisão (D15) com chegada em D17 perde cerca de 6 un.
    assert projection.lost_before(day(17)) == 6


def test_ordering_now_arrives_before_the_stockout() -> None:
    arrivals = [PO_0007, Arrival(day(10), 18)]

    projection = project(18, arrivals, WATER.mean_daily, D8, days=9)

    assert projection.stockout_on is None


def test_days_with_stockout_do_not_lower_the_estimate() -> None:
    history = [DaySales(day(n), 4 + n % 3, available=True) for n in range(1, 8)]
    censored = [DaySales(day(n), 1, available=False) for n in range(8, 11)]

    with_censored = estimate_demand(history + censored)

    assert with_censored.mean_daily == estimate_demand(history).mean_daily == 5
    assert (with_censored.window_days, with_censored.available_days) == (10, 7)


def test_too_few_available_days_is_refused() -> None:
    history = [DaySales(day(1), 3, True), DaySales(day(2), 0, False)]

    with pytest.raises(InsufficientHistory, match="1 dia"):
        estimate_demand(history)


def test_repeated_day_in_history_is_refused() -> None:
    with pytest.raises(ValueError, match="repetido"):
        estimate_demand([DaySales(day(1), 3, True), DaySales(day(1), 4, True)])


def test_late_supplier_widens_the_uncertainty() -> None:
    steady = target_level(WATER, WEEKLY_95, LeadTime(days=2))
    late = target_level(WATER, WEEKLY_95, LeadTime(days=2, std_days=1.0))

    assert late.std_demand == pytest.approx((9 * 1.8**2 + 4.0**2 * 1.0**2) ** 0.5)
    assert late.target_qty > steady.target_qty


def test_supplier_minimum_raises_a_small_order() -> None:
    order = round_to_packs(4, PackRule(pack_size=6, min_packs=2))

    assert (order.packs, order.qty, order.raised_to_minimum) == (2, 12, True)
    assert "mínimo do fornecedor: 2 caixas" in order.explain(4.0)


def test_no_need_means_no_order() -> None:
    order = round_to_packs(0, PackRule(pack_size=6, min_packs=2))

    assert order.qty == 0
    assert order.explain(4.0) == "sem necessidade: nada a pedir"


def test_committed_stock_lowers_the_position() -> None:
    position = InventoryPosition(on_hand_qty=18, on_order_qty=12, committed_qty=5)

    assert position.total_qty == 25


@pytest.mark.parametrize("level", [0.4, 1.0])
def test_service_level_outside_the_range_is_refused(level: float) -> None:
    with pytest.raises(ValueError, match="nível de serviço"):
        PolicyParameters(review_period_days=7, service_level=level)


def test_arrival_before_the_projection_start_is_refused() -> None:
    with pytest.raises(ValueError, match="já está no saldo"):
        project(18, [Arrival(day(7), 6)], 4.0, D8, days=9)


SAO_PAULO = ZoneInfo("America/Sao_Paulo")


def at(n: int, hour: int) -> datetime:
    """Instante local do dia Dn, na hora dada."""
    return datetime.combine(day(n), datetime.min.time(), SAO_PAULO).replace(hour=hour)


def sale(n: int, hour: int, qty: int) -> StockChange:
    return StockChange(at(n, hour), -qty, is_sale=True)


def test_day_is_available_only_if_stock_never_hits_zero() -> None:
    changes = [
        sale(1, 10, 3),
        sale(2, 10, 2),
        sale(2, 18, 1),  # saldo chega a zero: o dia 2 teve procura sem produto
        StockChange(at(3, 9), 10, is_sale=False),  # chega mercadoria no dia 3
        sale(3, 15, 4),
    ]

    history = daily_history(6, changes, day(1), days=4, zone=SAO_PAULO)

    assert [(d.sold_qty, d.available) for d in history] == [
        (3, True),
        (3, False),
        (4, False),  # abriu sem produto, mesmo com a entrega às 9h
        (0, True),
    ]


def test_local_day_decides_where_a_late_sale_falls() -> None:
    late = StockChange(datetime(2026, 1, 6, 2, 30, tzinfo=UTC), -1, is_sale=True)

    history = daily_history(5, [late], day(1), days=2, zone=SAO_PAULO)

    # 02:30 UTC de 6/1 ainda é 23:30 de 5/1 em São Paulo.
    assert [d.sold_qty for d in history] == [1, 0]


def test_change_outside_the_window_is_refused() -> None:
    with pytest.raises(ValueError, match="fora da janela"):
        daily_history(5, [sale(9, 10, 1)], day(1), days=7, zone=SAO_PAULO)


@pytest.mark.parametrize(
    ("ordered_on", "basis", "calendar_days"),
    [
        (day(1), LeadTimeBasis.CALENDAR, 3),  # segunda, 3 dias corridos
        (day(1), LeadTimeBasis.BUSINESS, 3),  # segunda + 3 úteis = quinta
        (day(5), LeadTimeBasis.BUSINESS, 5),  # sexta + 3 úteis = quarta
        (day(6), LeadTimeBasis.BUSINESS, 4),  # sábado + 3 úteis = quarta
    ],
)
def test_business_days_become_calendar_days(
    ordered_on: date, basis: LeadTimeBasis, calendar_days: int
) -> None:
    assert LeadTime.from_terms(3, basis, ordered_on).days == calendar_days


def test_review_of_the_plan_example_waits_into_a_stockout() -> None:
    history = [DaySales(day(n), 2 if n % 2 else 6, True) for n in range(1, 29)]

    run = review_product(
        store_id=StoreId(1),
        product_id=ProductId(7),
        supplier_id=SupplierId(3),
        computed_at=at(8, 8),
        today=D8,
        parameters=WEEKLY_95,
        lead_time=ALFA,
        history=history,
        on_hand_qty=18,
        arrivals=[PO_0007],
    )

    assert run.demand.mean_daily == 4
    assert run.position.total_qty == 30
    assert run.net_need_qty == run.target.target_qty - 30
    assert run.stockout_risk_on == day(15)
    assert run.lost_units_if_wait == 6
