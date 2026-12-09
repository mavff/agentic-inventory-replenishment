"""Cenário: os parâmetros de uma simulação, validados ao nascer.

A semente não faz parte do cenário: o mesmo cenário roda com várias sementes,
e cada par (cenário, semente) reproduz exatamente a mesma simulação.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

WEEK_DAYS = 7


@dataclass(frozen=True, slots=True)
class ProductDemand:
    """Procura média de um produto e o estoque com que ele começa."""

    sku: str
    mean_daily: float  # unidades por dia, antes do fator do dia da semana
    opening_qty: int  # estoque inicial: o físico e o registrado começam iguais

    def __post_init__(self) -> None:
        if self.mean_daily < 0:
            raise ValueError(f"{self.sku}: procura média negativa")
        if self.opening_qty < 0:
            raise ValueError(f"{self.sku}: estoque inicial negativo")


@dataclass(frozen=True, slots=True)
class Scenario:
    """Loja, período, horário, procura por produto e atraso de sincronização."""

    code: str
    store_code: str
    location_code: str
    timezone: str
    starts_on: date
    horizon_days: int
    opens_at: time
    closes_at: time
    weekday_factors: tuple[float, ...]  # segunda = 0 ... domingo = 6
    sync_delay_minutes: tuple[int, int]  # mínimo e máximo, inclusive
    products: tuple[ProductDemand, ...]
    opening_cost_ratio: Decimal  # custo do estoque inicial = preço x razão

    def __post_init__(self) -> None:
        ZoneInfo(self.timezone)  # recusa fuso inexistente
        if self.horizon_days <= 0:
            raise ValueError("o horizonte precisa de pelo menos 1 dia")
        if self.opens_at >= self.closes_at:
            raise ValueError("a loja precisa abrir antes de fechar")
        if len(self.weekday_factors) != WEEK_DAYS:
            raise ValueError("informe um fator para cada dia da semana")
        if any(factor < 0 for factor in self.weekday_factors):
            raise ValueError("fator de dia da semana negativo")
        low, high = self.sync_delay_minutes
        if not 0 <= low <= high:
            raise ValueError("atraso de sincronização inválido")
        if not Decimal(0) < self.opening_cost_ratio <= 1:
            raise ValueError("a razão de custo inicial deve ficar entre 0 e 1")
        skus = [p.sku for p in self.products]
        if not skus:
            raise ValueError("o cenário precisa de pelo menos um produto")
        if len(set(skus)) != len(skus):
            raise ValueError("produto repetido no cenário")

    @property
    def zone(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def starts_at(self) -> datetime:
        """Primeiro instante da simulação: a abertura do primeiro dia."""
        return self.opening(self.starts_on)

    def days(self) -> list[date]:
        return [
            self.starts_on + timedelta(days=offset)
            for offset in range(self.horizon_days)
        ]

    def factor(self, day: date) -> float:
        return self.weekday_factors[day.weekday()]

    def opening(self, day: date) -> datetime:
        return datetime.combine(day, self.opens_at, self.zone).astimezone(UTC)

    def opening_unit_cost(self, price: Decimal) -> Decimal:
        """Custo unitário do estoque inicial, com as 4 casas do custo médio."""
        return (price * self.opening_cost_ratio).quantize(Decimal("0.0001"))

    def open_seconds(self) -> int:
        """Quantos segundos a loja fica aberta por dia."""
        opens = datetime.combine(self.starts_on, self.opens_at)
        closes = datetime.combine(self.starts_on, self.closes_at)
        return int((closes - opens).total_seconds())
