"""Transações do estoque sobre o PostgreSQL, sempre com o papel merc_domain."""

from types import TracebackType
from typing import Self

from mercearia.infrastructure.db.inventory_repository import (
    PostgresInventoryRepository,
)
from mercearia.infrastructure.db.unit_of_work import DatabaseRole, UnitOfWork
from mercearia.inventory.service import TransactionFactory


class PostgresInventoryTransaction:
    """Unidade de trabalho do domínio com o repositório de estoque já ligado."""

    def __init__(self, conninfo: str) -> None:
        self._unit = UnitOfWork(conninfo, DatabaseRole.DOMAIN)
        self._inventory: PostgresInventoryRepository | None = None

    def __enter__(self) -> Self:
        self._unit.__enter__()
        self._inventory = PostgresInventoryRepository(self._unit.connection)
        return self

    @property
    def inventory(self) -> PostgresInventoryRepository:
        if self._inventory is None:
            raise RuntimeError("a transação não está aberta")
        return self._inventory

    def commit(self) -> None:
        self._unit.commit()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._inventory = None
        self._unit.__exit__(exc_type, exc, traceback)


def postgres_inventory_transactions(conninfo: str) -> TransactionFactory:
    """Fábrica para o InventoryService: uma transação nova a cada chamada."""
    return lambda: PostgresInventoryTransaction(conninfo)
