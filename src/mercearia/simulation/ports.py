"""Portas da simulação: o que o motor precisa da loja e do registro do mundo.

O motor (aplicação) depende só destes contratos; os adaptadores PostgreSQL ficam
em mercearia.infrastructure.db. Os produtos aparecem pelo SKU, como no cenário;
os ids do banco ficam no StoreLayout, resolvidos uma vez por execução.
"""

from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import NewType, Protocol

from mercearia.inventory.domain import OpenStock, RecordSale
from mercearia.inventory.ports import MovementRecorded, SaleRecorded
from mercearia.shared.types import LocationId, ProductId, SaleId
from mercearia.simulation.demand import Customer

DemandEventId = NewType("DemandEventId", int)


@dataclass(frozen=True, slots=True)
class DemandOutcome:
    """O que aconteceu com um cliente: quanto levou e quando a loja vai saber."""

    customer: Customer
    fulfilled_qty: int
    planned_recorded_at: datetime | None  # None quando nada foi atendido

    def __post_init__(self) -> None:
        if not 0 <= self.fulfilled_qty <= self.customer.qty:
            raise ValueError("quantidade atendida fora do pedido do cliente")
        if (self.fulfilled_qty == 0) != (self.planned_recorded_at is None):
            raise ValueError("só a procura atendida vira venda registrada")
        if (
            self.planned_recorded_at is not None
            and self.planned_recorded_at < self.customer.arrives_at
        ):
            raise ValueError("a venda não pode ser registrada antes de acontecer")

    @property
    def lost_qty(self) -> int:
        return self.customer.qty - self.fulfilled_qty


@dataclass(frozen=True, slots=True)
class PriceBook:
    """Preços de venda com vigência: o preço válido em cada instante."""

    history: Mapping[str, tuple[tuple[datetime, Decimal], ...]]  # por SKU, em ordem

    def price_at(self, sku: str, instant: datetime) -> Decimal:
        versions = self.history.get(sku, ())
        index = bisect_right([start for start, _ in versions], instant) - 1
        if index < 0:
            raise LookupError(f"{sku} sem preço vigente em {instant.isoformat()}")
        return versions[index][1]


@dataclass(frozen=True, slots=True)
class StoreLayout:
    """Os ids do banco para os códigos do cenário, mais os preços de venda."""

    location_id: LocationId
    product_ids: Mapping[str, ProductId]
    prices: PriceBook


@dataclass(frozen=True, slots=True)
class RunRecord:
    """A execução: cenário, semente, variante e a cópia dos parâmetros."""

    scenario_code: str
    seed: int
    variant: str
    starts_at: datetime
    horizon_days: int
    config: Mapping[str, object]


class StoreCatalog(Protocol):
    """Traduz os códigos do cenário para os ids e preços do cadastro."""

    def layout(
        self, store_code: str, location_code: str, skus: Sequence[str]
    ) -> StoreLayout: ...


class WorldRecorder(Protocol):
    """Grava a verdade do mundo: execução, estoque físico e procura."""

    def start_run(self, run: RunRecord) -> None: ...

    def open_stock(self, opening: Mapping[str, int], at: datetime) -> None: ...

    def record_demand(
        self, outcomes: Sequence[DemandOutcome]
    ) -> list[DemandEventId]: ...

    def link_sales(self, links: Mapping[DemandEventId, SaleId]) -> None: ...


class StoreClock(Protocol):
    """O agora da loja: só anda para frente."""

    def advance_to(self, instant: datetime) -> datetime: ...


class StoreRegister(Protocol):
    """O registro da loja; o InventoryService cumpre este contrato."""

    def open_stock(self, command: OpenStock) -> MovementRecorded: ...

    def record_sales(self, commands: Sequence[RecordSale]) -> list[SaleRecorded]: ...
