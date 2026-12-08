"""Porta do estoque: o que a aplicação precisa guardar e ler, sem dizer como.

O serviço depende deste contrato; o adaptador PostgreSQL o implementa em
mercearia.infrastructure.db.inventory_repository. Todo registro informa se o
fato foi gravado agora ou se já existia (reenvio idempotente).
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from mercearia.inventory.domain import (
    CorrectMovement,
    OpenStock,
    RecordAdjustment,
    RecordCount,
    RecordSale,
)
from mercearia.shared.types import (
    AdjustmentId,
    CountId,
    LocationId,
    MovementId,
    ProductId,
    SaleId,
)


class IdempotencyConflict(Exception):
    """A mesma chave chegou de novo com conteúdo diferente do já gravado."""


@dataclass(frozen=True, slots=True)
class MovementRecorded:
    """Lançamento gravado (abertura ou correção)."""

    movement_id: MovementId
    replayed: bool


@dataclass(frozen=True, slots=True)
class SaleRecorded:
    """Cupom gravado, com um lançamento por item, na ordem dos itens."""

    sale_id: SaleId
    movement_ids: tuple[MovementId, ...]
    replayed: bool


@dataclass(frozen=True, slots=True)
class CountRecorded:
    """Contagem física gravada."""

    count_id: CountId
    replayed: bool


@dataclass(frozen=True, slots=True)
class AdjustmentRecorded:
    """Ajuste gravado com o lançamento que ele gerou."""

    adjustment_id: AdjustmentId
    movement_id: MovementId
    replayed: bool


@dataclass(frozen=True, slots=True)
class StockBalance:
    """Saldo oficial e custo médio de um par local x produto."""

    location_id: LocationId
    product_id: ProductId
    on_hand_qty: int
    avg_unit_cost: Decimal


@dataclass(frozen=True, slots=True)
class CountDivergence:
    """Contagem comparada com o ledger no instante dela (consulta C3)."""

    count_id: CountId
    counted_qty: int
    known_at_count: int
    fact_at_count: int

    @property
    def late_records(self) -> int:
        """Diferença explicada por registros que chegaram depois da contagem."""
        return self.fact_at_count - self.known_at_count

    @property
    def unexplained(self) -> int:
        """Diferença que nenhum registro explica: a candidata a ajuste."""
        return self.counted_qty - self.fact_at_count


class InventoryRepository(Protocol):
    """Persistência dos fatos de estoque, dentro de uma transação já aberta."""

    def open_stock(self, command: OpenStock) -> MovementRecorded:
        """Grava a abertura do par local x produto."""
        ...

    def record_sale(self, command: RecordSale) -> SaleRecorded:
        """Grava o cupom, os itens e um lançamento de baixa por item."""
        ...

    def record_count(self, command: RecordCount) -> CountRecorded:
        """Grava uma contagem física."""
        ...

    def record_adjustment(self, command: RecordAdjustment) -> AdjustmentRecorded:
        """Grava o ajuste e o lançamento correspondente."""
        ...

    def correct_movement(self, command: CorrectMovement) -> MovementRecorded:
        """Grava um lançamento de correção vinculado ao original."""
        ...

    def balance(
        self, location_id: LocationId, product_id: ProductId
    ) -> StockBalance | None:
        """Saldo atual do par, ou None se ainda não houve abertura."""
        ...

    def count_divergence(self, count_id: CountId) -> CountDivergence:
        """Compara a contagem com o ledger no instante em que foi feita."""
        ...
