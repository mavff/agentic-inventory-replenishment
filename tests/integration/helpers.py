"""Ajudantes dos testes de integração: dados isolados e transações do domínio."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import uuid4

import psycopg
from psycopg.rows import TupleRow

from mercearia.infrastructure.db.inventory_repository import (
    PostgresInventoryRepository,
)
from mercearia.infrastructure.db.unit_of_work import DatabaseRole, UnitOfWork
from mercearia.shared.types import LocationId, ProductId

# Instante bem à frente de todos os fatos dos testes (R28: nada no futuro).
FAR_FUTURE = datetime(2026, 12, 31, 23, 0, tzinfo=UTC)

Repository = PostgresInventoryRepository


@dataclass(frozen=True)
class Shelf:
    """Um par local x produto novo, isolado dos outros testes."""

    location_id: LocationId
    product_id: ProductId
    tag: str


def _new_id(admin: psycopg.Connection[TupleRow], query: str, *params: object) -> int:
    row = admin.execute(query, params).fetchone()
    assert row is not None
    new_id: int = row[0]
    return new_id


def create_shelf(admin: psycopg.Connection[TupleRow]) -> Shelf:
    """Cria loja, local e produto próprios e põe o relógio à frente dos fatos."""
    tag = uuid4().hex[:8]
    admin.execute(
        "INSERT INTO core.store_clock (current_at) VALUES (%s)"
        " ON CONFLICT (id) DO UPDATE"
        " SET current_at = GREATEST(core.store_clock.current_at, EXCLUDED.current_at)",
        (FAR_FUTURE,),
    )
    store_id = _new_id(
        admin,
        "INSERT INTO core.stores (code, name, timezone)"
        " VALUES (%s, 'Loja de teste', 'America/Sao_Paulo') RETURNING id",
        f"LJ-{tag}",
    )
    location_id = _new_id(
        admin,
        "INSERT INTO core.locations (store_id, code, name, kind)"
        " VALUES (%s, 'VENDA', 'Área de venda', 'SALES_FLOOR') RETURNING id",
        store_id,
    )
    category_id = _new_id(
        admin,
        "INSERT INTO core.categories (code, name) VALUES (%s, 'Teste') RETURNING id",
        f"CAT-{tag}",
    )
    product_id = _new_id(
        admin,
        "INSERT INTO core.products (sku, name, category_id, shelf_life_days)"
        " VALUES (%s, 'Produto de teste', %s, 365) RETURNING id",
        f"SIM-{tag}",
        category_id,
    )
    return Shelf(LocationId(location_id), ProductId(product_id), tag)


def in_transaction[T](conninfo: str, action: Callable[[Repository], T]) -> T:
    """Roda a ação numa transação com o papel do domínio e confirma."""
    with UnitOfWork(conninfo, DatabaseRole.DOMAIN) as uow:
        result = action(PostgresInventoryRepository(uow.connection))
        uow.commit()
    return result


def on_hand(conninfo: str, shelf: Shelf) -> int:
    """Saldo oficial atual do par local x produto da prateleira."""
    balance = in_transaction(
        conninfo, lambda repo: repo.balance(shelf.location_id, shelf.product_id)
    )
    assert balance is not None
    return balance.on_hand_qty
