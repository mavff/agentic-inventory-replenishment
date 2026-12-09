"""Casos de uso do estoque: cada registro numa transação própria.

O serviço não conhece o PostgreSQL. Ele recebe uma fábrica de transações (uma
porta) e decide só onde cada transação começa e termina. Quem chama (o
simulador, a CLI, a interface web, as ferramentas dos agentes) não precisa
saber nada de transações.
"""

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from typing import Protocol

from mercearia.inventory.domain import (
    CorrectMovement,
    OpenStock,
    RecordAdjustment,
    RecordCount,
    RecordSale,
)
from mercearia.inventory.ports import (
    AdjustmentRecorded,
    CountDivergence,
    CountRecorded,
    InventoryRepository,
    MovementRecorded,
    SaleRecorded,
    StockBalance,
)
from mercearia.shared.types import CountId, LocationId, ProductId


class InventoryTransaction(Protocol):
    """Transação aberta com acesso ao repositório do estoque."""

    @property
    def inventory(self) -> InventoryRepository:
        """Repositório ligado a esta transação."""
        ...

    def commit(self) -> None:
        """Confirma tudo o que foi feito nesta transação."""
        ...


TransactionFactory = Callable[[], AbstractContextManager[InventoryTransaction]]


class InventoryService:
    """Registra fatos de estoque e responde consultas, uma transação por chamada."""

    def __init__(self, transactions: TransactionFactory) -> None:
        self._transactions = transactions

    def open_stock(self, command: OpenStock) -> MovementRecorded:
        return self._write(lambda inventory: inventory.open_stock(command))

    def record_sale(self, command: RecordSale) -> SaleRecorded:
        return self._write(lambda inventory: inventory.record_sale(command))

    def record_sales(self, commands: Sequence[RecordSale]) -> list[SaleRecorded]:
        """Grava vários cupons numa transação só: ou entram todos, ou nenhum."""
        return self._write(
            lambda inventory: [inventory.record_sale(command) for command in commands]
        )

    def record_count(self, command: RecordCount) -> CountRecorded:
        return self._write(lambda inventory: inventory.record_count(command))

    def record_adjustment(self, command: RecordAdjustment) -> AdjustmentRecorded:
        return self._write(lambda inventory: inventory.record_adjustment(command))

    def correct_movement(self, command: CorrectMovement) -> MovementRecorded:
        return self._write(lambda inventory: inventory.correct_movement(command))

    def balance(
        self, location_id: LocationId, product_id: ProductId
    ) -> StockBalance | None:
        return self._read(lambda inventory: inventory.balance(location_id, product_id))

    def count_divergence(self, count_id: CountId) -> CountDivergence:
        return self._read(lambda inventory: inventory.count_divergence(count_id))

    def _write[T](self, action: Callable[[InventoryRepository], T]) -> T:
        """Executa e confirma; qualquer erro desfaz a transação inteira."""
        with self._transactions() as transaction:
            result = action(transaction.inventory)
            transaction.commit()
        return result

    def _read[T](self, action: Callable[[InventoryRepository], T]) -> T:
        """Executa sem confirmar: uma leitura não deixa rastro no banco."""
        with self._transactions() as transaction:
            return action(transaction.inventory)
