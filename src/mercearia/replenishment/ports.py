"""Portas da reposição: o que a revisão lê da loja e onde grava o cálculo.

A revisão só usa o que a loja já registrou até o seu relógio: nunca a verdade
do simulador. O adaptador PostgreSQL cumpre este contrato com o papel do
domínio, numa transação.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from zoneinfo import ZoneInfo

from mercearia.replenishment.forecast import StockChange
from mercearia.replenishment.policy import LeadTimeBasis, PolicyParameters
from mercearia.replenishment.review import PolicyRun
from mercearia.shared.types import PolicyRunId, ProductId, StoreId, SupplierId


@dataclass(frozen=True, slots=True)
class StorePolicy:
    """A política vigente de uma loja e o fuso em que os dias são contados."""

    store_id: StoreId
    zone: ZoneInfo
    parameters: PolicyParameters


@dataclass(frozen=True, slots=True)
class SupplyOption:
    """Um fornecedor ativo que vende o produto e o prazo que ele promete."""

    product_id: ProductId
    supplier_id: SupplierId
    lead_time_days: int
    lead_time_basis: LeadTimeBasis


@dataclass(frozen=True, slots=True)
class StockHistory:
    """Saldo antes da janela e os lançamentos dentro dela."""

    balance_before: int
    changes: tuple[StockChange, ...]


class ReplenishmentRepository(Protocol):
    def store_now(self) -> datetime:
        """O instante atual da loja (relógio simulado)."""
        ...

    def store_policy(self, store_code: str, at: datetime) -> StorePolicy:
        """Política vigente; LookupError se a loja não existe ou não tem política."""
        ...

    def supply_options(self, store_id: StoreId, at: datetime) -> list[SupplyOption]:
        """Pares produto x fornecedor ativos, com as condições vigentes."""
        ...

    def stock_history(
        self,
        store_id: StoreId,
        product_id: ProductId,
        since: datetime,
        until: datetime,
        known_at: datetime,
    ) -> StockHistory:
        """Lançamentos de [since, until) já registrados em `known_at`."""
        ...

    def on_hand(self, store_id: StoreId, product_id: ProductId) -> int:
        """Saldo vendável registrado, somando os locais da loja."""
        ...

    def record_runs(self, runs: Sequence[PolicyRun]) -> list[PolicyRunId]:
        """Grava os cálculos e devolve os ids, na mesma ordem."""
        ...
