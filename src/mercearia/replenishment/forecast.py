"""Estimativa da procura diária a partir das vendas registradas pela loja.

Um dia em que o produto faltou mostra uma venda menor que a procura real
(procura censurada): a média e o desvio usam só os dias com produto disponível.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from statistics import fmean, stdev
from zoneinfo import ZoneInfo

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


@dataclass(frozen=True, slots=True)
class StockChange:
    """Um lançamento do ledger que a loja já conhece: quando e quanto mudou."""

    occurred_at: datetime
    qty_delta: int
    is_sale: bool


def daily_history(
    balance_before: int,
    changes: Sequence[StockChange],
    first_day: date,
    days: int,
    zone: ZoneInfo,
) -> list[DaySales]:
    """Vendas por dia local e se o produto esteve disponível o dia todo.

    O dia conta como disponível se o saldo era positivo na abertura e continuou
    positivo depois de cada lançamento: um dia em que o saldo chegou a zero teve
    procura sem atendimento, e a venda dele subestima a procura.
    """
    by_day: dict[date, list[StockChange]] = {}
    for change in sorted(changes, key=lambda c: c.occurred_at):
        day = change.occurred_at.astimezone(zone).date()
        if not 0 <= (day - first_day).days < days:
            raise ValueError(f"lançamento de {day} fora da janela do histórico")
        by_day.setdefault(day, []).append(change)
    balance = balance_before
    history = []
    for offset in range(days):
        day = first_day + timedelta(days=offset)
        available = balance > 0
        sold = 0
        for change in by_day.get(day, []):
            balance += change.qty_delta
            sold += -change.qty_delta if change.is_sale else 0
            available = available and balance > 0
        history.append(DaySales(day, sold, available))
    return history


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
