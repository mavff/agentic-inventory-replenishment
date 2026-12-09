"""Grava o cadastro mestre no PostgreSQL sem nunca alterar o que já existe.

Cada linha entra com INSERT ... ON CONFLICT DO NOTHING. Se a linha já existia, o
conteúdo gravado é comparado com o do arquivo: igual, segue; diferente, a carga
inteira é desfeita com SeedConflict. Rodar a carga de novo é seguro, e uma
mudança no arquivo nunca sobrescreve o banco em silêncio.
"""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from mercearia.infrastructure.seed.master_data import MasterData


class SeedConflict(Exception):
    """O banco já tem um registro com a mesma chave e conteúdo diferente."""


@dataclass(frozen=True, slots=True)
class _Table:
    """Tabela do schema core e a chave natural que identifica cada linha."""

    name: str
    key: tuple[str, ...]
    columns: tuple[str, ...]

    def insert(self) -> sql.Composed:
        return sql.SQL(
            "INSERT INTO core.{table} ({columns}) VALUES ({values})"
            " ON CONFLICT DO NOTHING RETURNING id"
        ).format(
            table=sql.Identifier(self.name),
            columns=sql.SQL(", ").join(map(sql.Identifier, self.columns)),
            values=sql.SQL(", ").join(map(sql.Placeholder, self.columns)),
        )

    def select(self) -> sql.Composed:
        return sql.SQL("SELECT id, {columns} FROM core.{table} WHERE {key}").format(
            columns=sql.SQL(", ").join(map(sql.Identifier, self.columns)),
            table=sql.Identifier(self.name),
            key=sql.SQL(" AND ").join(
                sql.SQL("{} = {}").format(sql.Identifier(c), sql.Placeholder(c))
                for c in self.key
            ),
        )

    def describe(self, row: Mapping[str, object]) -> str:
        return f"{self.name} ({', '.join(f'{c}={row[c]}' for c in self.key)})"


STORES = _Table("stores", ("code",), ("code", "name", "timezone"))
LOCATIONS = _Table(
    "locations", ("store_id", "code"), ("store_id", "code", "name", "kind")
)
STORE_POLICIES = _Table(
    "store_policies",
    ("store_id", "valid_from"),
    ("store_id", "valid_from", "review_period_days", "review_weekday", "service_level"),
)
CATEGORIES = _Table("categories", ("code",), ("code", "name"))
PRODUCTS = _Table(
    "products",
    ("sku",),
    ("sku", "name", "brand", "category_id", "barcode", "shelf_life_days"),
)
PRODUCT_PRICES = _Table(
    "product_prices",
    ("store_id", "product_id", "valid_from"),
    ("store_id", "product_id", "unit_price", "valid_from"),
)
SUPPLIERS = _Table("suppliers", ("code",), ("code", "name", "status", "registered_at"))
SUPPLIER_TERMS = _Table(
    "supplier_terms",
    ("supplier_id", "valid_from"),
    (
        "supplier_id",
        "valid_from",
        "lead_time_days",
        "lead_time_basis",
        "min_order_amount",
        "freight_amount",
        "free_freight_threshold",
    ),
)
SUPPLIER_PRODUCTS = _Table(
    "supplier_products",
    ("supplier_id", "supplier_sku"),
    ("supplier_id", "supplier_sku", "product_id", "pack_size", "min_order_packs"),
)
LOAD_ORDER = (
    STORES,
    LOCATIONS,
    STORE_POLICIES,
    CATEGORIES,
    PRODUCTS,
    PRODUCT_PRICES,
    SUPPLIERS,
    SUPPLIER_TERMS,
    SUPPLIER_PRODUCTS,
)


@dataclass(frozen=True, slots=True)
class SeedReport:
    """Quantas linhas de cada tabela foram criadas e quantas já existiam iguais."""

    created: Mapping[str, int]
    unchanged: Mapping[str, int]

    def lines(self) -> list[str]:
        return [
            f"{t.name}: {self.created.get(t.name, 0)} novas,"
            f" {self.unchanged.get(t.name, 0)} já existiam"
            for t in LOAD_ORDER
        ]


class PostgresMasterDataSeeder:
    """Carrega o cadastro numa transação só, com a conexão de administrador."""

    def __init__(self, connection: psycopg.Connection[Any]) -> None:
        self._connection = connection
        self._created: Counter[str] = Counter()
        self._unchanged: Counter[str] = Counter()

    def apply(self, data: MasterData) -> SeedReport:
        self._created.clear()
        self._unchanged.clear()
        with self._connection.transaction():
            self._load(data)
        return SeedReport(dict(self._created), dict(self._unchanged))

    def _load(self, data: MasterData) -> None:
        stores = {s.code: self._ensure(STORES, s.model_dump()) for s in data.stores}
        for location in data.locations:
            row = location.model_dump(exclude={"store_code"})
            self._ensure(LOCATIONS, row | {"store_id": stores[location.store_code]})
        for policy in data.store_policies:
            row = policy.model_dump(exclude={"store_code"})
            self._ensure(STORE_POLICIES, row | {"store_id": stores[policy.store_code]})
        categories = {
            c.code: self._ensure(CATEGORIES, c.model_dump()) for c in data.categories
        }
        products = {
            p.sku: self._ensure(
                PRODUCTS,
                p.model_dump(exclude={"category_code"})
                | {"category_id": categories[p.category_code]},
            )
            for p in data.products
        }
        for price in data.product_prices:
            row = price.model_dump(exclude={"store_code", "sku"})
            ids = {
                "store_id": stores[price.store_code],
                "product_id": products[price.sku],
            }
            self._ensure(PRODUCT_PRICES, row | ids)
        suppliers = {
            s.code: self._ensure(SUPPLIERS, s.model_dump()) for s in data.suppliers
        }
        for terms in data.supplier_terms:
            row = terms.model_dump(exclude={"supplier_code"})
            self._ensure(
                SUPPLIER_TERMS, row | {"supplier_id": suppliers[terms.supplier_code]}
            )
        for item in data.supplier_products:
            row = item.model_dump(exclude={"supplier_code", "sku"})
            ids = {
                "supplier_id": suppliers[item.supplier_code],
                "product_id": products[item.sku],
            }
            self._ensure(SUPPLIER_PRODUCTS, row | ids)

    def _ensure(self, table: _Table, row: Mapping[str, object]) -> int:
        """Insere a linha ou confere que a já gravada é igual; devolve o id."""
        inserted = self._connection.execute(table.insert(), row).fetchone()
        if inserted is not None:
            self._created[table.name] += 1
            return int(inserted[0])
        with self._connection.cursor(row_factory=dict_row) as cursor:
            stored = cursor.execute(table.select(), row).fetchone()
        if stored is None:
            raise SeedConflict(
                f"{table.describe(row)} colide com outro registro único"
                " (por exemplo, o mesmo código de barras ou a mesma embalagem)"
            )
        changed = [
            f"{c}: banco={stored[c]!r}, arquivo={row[c]!r}"
            for c in table.columns
            if stored[c] != row[c]
        ]
        if changed:
            details = "; ".join(changed)
            raise SeedConflict(
                f"{table.describe(row)} já existe com outro conteúdo: {details}"
            )
        self._unchanged[table.name] += 1
        return int(stored["id"])
