"""Política (R,S): o alvo S e quanto falta para chegar a ele.

A cada R dias a loja revisa o estoque e pede até o alvo S. O pedido feito hoje
precisa durar até chegar o pedido da próxima revisão, ou seja, R + L dias
(L é o prazo do fornecedor). Por isso o horizonte é H = R + L:

    procura esperada   μ_H = μ_d · H
    incerteza          σ_H = √(H · σ_d² + μ_d² · σ_L²)
    estoque de segurança = z · σ_H, com z = Φ⁻¹(nível de serviço)
    alvo               S = ⌈μ_H + z · σ_H⌉

O nível de serviço é a chance de não faltar num ciclo: com 95%, z ≈ 1,645.
"""

from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum
from math import ceil, sqrt
from statistics import NormalDist
from typing import Self

from mercearia.replenishment.forecast import DemandEstimate

# Arredonda antes do teto: 44.000000001 por erro de ponto flutuante não vira 45.
_DECIMALS = 6


@dataclass(frozen=True, slots=True)
class PolicyParameters:
    """Parâmetros da loja: período de revisão e nível de serviço."""

    review_period_days: int  # R
    service_level: float  # chance de não faltar num ciclo, ex. 0.95

    def __post_init__(self) -> None:
        if self.review_period_days < 1:
            raise ValueError("o período de revisão precisa de pelo menos 1 dia")
        if not 0.5 <= self.service_level < 1:
            raise ValueError("o nível de serviço deve ficar entre 50% e 100%")

    @property
    def z(self) -> float:
        """Quantos desvios acima da média cobrem o nível de serviço."""
        return NormalDist().inv_cdf(self.service_level)


class LeadTimeBasis(StrEnum):
    """Como o fornecedor conta o prazo (espelha o CHECK de core.supplier_terms)."""

    CALENDAR = "CALENDAR"  # dias corridos
    BUSINESS = "BUSINESS"  # dias úteis: segunda a sexta, sem feriados no piloto


@dataclass(frozen=True, slots=True)
class LeadTime:
    """Prazo do fornecedor em dias corridos e quanto ele costuma variar."""

    days: int  # L
    std_days: float = 0.0  # σ_L; zero enquanto não há entregas observadas

    def __post_init__(self) -> None:
        if self.days < 0 or self.std_days < 0:
            raise ValueError("prazo de entrega negativo")

    @classmethod
    def from_terms(cls, days: int, basis: LeadTimeBasis, ordered_on: date) -> Self:
        """Prazo em dias corridos para um pedido feito em `ordered_on`.

        "3 dias úteis" pedidos numa segunda chegam na quinta (3 dias corridos);
        pedidos numa sexta chegam na quarta seguinte (5 dias corridos).
        """
        if days < 0:
            raise ValueError("prazo de entrega negativo")
        if basis is LeadTimeBasis.CALENDAR:
            return cls(days)
        arrival, remaining = ordered_on, days
        while remaining:
            arrival += timedelta(days=1)
            if arrival.weekday() < 5:  # segunda = 0 ... sexta = 4
                remaining -= 1
        return cls((arrival - ordered_on).days)


@dataclass(frozen=True, slots=True)
class TargetLevel:
    """O alvo S e as parcelas que o explicam."""

    horizon_days: int  # H = R + L
    mean_demand: float  # μ_H
    std_demand: float  # σ_H
    safety_stock: float  # z · σ_H
    target_qty: int  # S


@dataclass(frozen=True, slots=True)
class InventoryPosition:
    """O que a loja tem ou vai ter: prateleira + a caminho - reservado."""

    on_hand_qty: int  # saldo vendável registrado
    on_order_qty: int = 0  # pedidos abertos ainda não recebidos
    committed_qty: int = 0  # reservado para outro uso

    def __post_init__(self) -> None:
        if self.on_order_qty < 0 or self.committed_qty < 0:
            raise ValueError("quantidade a caminho ou reservada negativa")

    @property
    def total_qty(self) -> int:
        return self.on_hand_qty + self.on_order_qty - self.committed_qty


def target_level(
    demand: DemandEstimate, parameters: PolicyParameters, lead_time: LeadTime
) -> TargetLevel:
    horizon = parameters.review_period_days + lead_time.days
    mean = demand.mean_daily * horizon
    std = sqrt(
        horizon * demand.std_daily**2 + demand.mean_daily**2 * lead_time.std_days**2
    )
    safety = parameters.z * std
    return TargetLevel(
        horizon_days=horizon,
        mean_demand=mean,
        std_demand=std,
        safety_stock=safety,
        target_qty=ceil(round(mean + safety, _DECIMALS)),
    )


def net_need(target: TargetLevel, position: InventoryPosition) -> int:
    """Quanto falta para o alvo; zero quando a posição já chega lá."""
    return max(0, target.target_qty - position.total_qty)
