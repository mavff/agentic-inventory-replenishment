"""A revisão de um produto: junta previsão, alvo, posição e projeção.

O resultado é o registro do cálculo (PolicyRun), com as entradas e as saídas
como serão mostradas ao aprovador. Esperar a próxima revisão significa pedir
daqui a R dias e receber L dias depois: a projeção diz quanto se perde até lá.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from mercearia.replenishment.forecast import DaySales, DemandEstimate, estimate_demand
from mercearia.replenishment.policy import (
    InventoryPosition,
    LeadTime,
    PolicyParameters,
    TargetLevel,
    net_need,
    target_level,
)
from mercearia.replenishment.projection import Arrival, project
from mercearia.shared.types import ProductId, StoreId, SupplierId

POLICY_VERSION = "rs-1"  # muda quando a fórmula mudar; fica em cada registro
DEMAND_WINDOW_DAYS = 28


@dataclass(frozen=True, slots=True)
class PolicyRun:
    """Um cálculo da política para um produto e o prazo de um fornecedor."""

    store_id: StoreId
    product_id: ProductId
    supplier_id: SupplierId
    computed_at: datetime
    parameters: PolicyParameters
    demand: DemandEstimate
    lead_time: LeadTime
    target: TargetLevel
    position: InventoryPosition
    net_need_qty: int
    stockout_risk_on: date | None  # falta prevista sem novo pedido
    lost_units_if_wait: float  # procura perdida se o pedido ficar para depois
    policy_version: str = POLICY_VERSION


def review_product(
    *,
    store_id: StoreId,
    product_id: ProductId,
    supplier_id: SupplierId,
    computed_at: datetime,
    today: date,
    parameters: PolicyParameters,
    lead_time: LeadTime,
    history: Sequence[DaySales],
    on_hand_qty: int,
    arrivals: Sequence[Arrival] = (),
) -> PolicyRun:
    demand = estimate_demand(history)
    target = target_level(demand, parameters, lead_time)
    position = InventoryPosition(on_hand_qty, sum(a.qty for a in arrivals))
    projection = project(
        on_hand_qty, arrivals, demand.mean_daily, today, days=target.horizon_days
    )
    # Pedir na próxima revisão (hoje + R) faz a mercadoria chegar em hoje + R + L.
    next_arrival = today + timedelta(days=target.horizon_days)
    return PolicyRun(
        store_id=store_id,
        product_id=product_id,
        supplier_id=supplier_id,
        computed_at=computed_at,
        parameters=parameters,
        demand=demand,
        lead_time=lead_time,
        target=target,
        position=position,
        net_need_qty=net_need(target, position),
        stockout_risk_on=projection.stockout_on,
        lost_units_if_wait=projection.lost_before(next_arrival),
    )
