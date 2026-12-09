"""Estimativa da procura diária a partir das vendas registradas pela loja.

Um dia em que o produto faltou mostra uma venda menor que a procura real
(procura censurada): a média e o desvio usam só os dias com produto disponível.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from statistics import fmean, stdev

MIN_AVAILABLE_DAYS = 2  # o desvio-padrão amostral precisa de dois dias


class InsufficientHistory(ValueError):
    """Poucos dias com produto disponível para estimar a procura."""


@dataclass(frozen=True, slots=True)
class DaySales:
    """Vendas registradas de um produto num dia."""

    day: date
    sold_qty: int
    available: bool  # o produto não faltou em nenhum momento do dia

    def __post_init__(self) -> None:
        if self.sold_qty < 0:
            raise ValueError(f"{self.day}: venda negativa")


@dataclass(frozen=True, slots=True)
class DemandEstimate:
    """Procura diária estimada e de quantos dias ela saiu."""

    window_days: int
    available_days: int
    mean_daily: float
    std_daily: float

    def __post_init__(self) -> None:
        if not 0 <= self.available_days <= self.window_days:
            raise ValueError("dias disponíveis fora da janela")
        if self.mean_daily < 0 or self.std_daily < 0:
            raise ValueError("média e desvio da procura não podem ser negativos")


def estimate_demand(history: Sequence[DaySales]) -> DemandEstimate:
    """Média e desvio-padrão amostral das vendas nos dias sem falta."""
    days = [entry.day for entry in history]
    if len(set(days)) != len(days):
        raise ValueError("dia repetido no histórico")
    sold = [entry.sold_qty for entry in history if entry.available]
    if len(sold) < MIN_AVAILABLE_DAYS:
        raise InsufficientHistory(
            f"{len(sold)} dia(s) com produto disponível; "
            f"são precisos pelo menos {MIN_AVAILABLE_DAYS}"
        )
    return DemandEstimate(
        window_days=len(history),
        available_days=len(sold),
        mean_daily=fmean(sold),
        std_daily=stdev(sold),
    )
