"""Reposição sobre o PostgreSQL: lê o que a loja sabe e grava cada cálculo.

Roda com o papel merc_domain, que lê o schema core e só insere em
core.policy_runs. Os valores com casas decimais são arredondados para os
tipos das colunas; o banco confere a posição e a necessidade ao gravar.
"""

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from types import TracebackType
from typing import Self
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import TupleRow

from mercearia.infrastructure.db.unit_of_work import DatabaseRole, UnitOfWork
from mercearia.replenishment.forecast import StockChange
from mercearia.replenishment.policy import LeadTimeBasis, PolicyParameters
from mercearia.replenishment.ports import StockHistory, StorePolicy, SupplyOption
from mercearia.replenishment.review import PolicyRun
from mercearia.replenishment.service import ReplenishmentTransactions
from mercearia.shared.types import PolicyRunId, ProductId, StoreId, SupplierId

_SELECT_POLICY = """
    SELECT s.id, s.timezone, p.review_period_days, p.service_level
      FROM core.stores AS s
      JOIN LATERAL (
            SELECT review_period_days, service_level
              FROM core.store_policies
             WHERE store_id = s.id AND valid_from <= %(at)s
             ORDER BY valid_from DESC
             LIMIT 1
      ) AS p ON true
     WHERE s.code = %(code)s
"""

# Fornecedor ativo, item ativo, produto ativo e com preço de venda na loja.
_SELECT_SUPPLY = """
    SELECT DISTINCT sp.product_id, sp.supplier_id, t.lead_time_days,
           t.lead_time_basis
      FROM core.supplier_products AS sp
      JOIN core.suppliers AS s ON s.id = sp.supplier_id AND s.status = 'ACTIVE'
      JOIN core.products AS p ON p.id = sp.product_id AND p.is_active
      JOIN LATERAL (
            SELECT lead_time_days, lead_time_basis
              FROM core.supplier_terms
             WHERE supplier_id = sp.supplier_id AND valid_from <= %(at)s
             ORDER BY valid_from DESC
             LIMIT 1
      ) AS t ON true
     WHERE sp.is_active
       AND EXISTS (
            SELECT 1 FROM core.product_prices AS pp
             WHERE pp.store_id = %(store)s
               AND pp.product_id = sp.product_id
               AND pp.valid_from <= %(at)s
       )
     ORDER BY sp.product_id, sp.supplier_id
"""

_STORE_MOVEMENTS = """
      FROM core.stock_movements AS m
      JOIN core.locations AS l ON l.id = m.location_id
     WHERE l.store_id = %(store)s
       AND m.product_id = %(product)s
       AND m.recorded_at <= %(known_at)s
"""

_SELECT_BALANCE_BEFORE = (
    "SELECT COALESCE(SUM(m.qty_delta), 0)"
    + _STORE_MOVEMENTS
    + " AND m.occurred_at < %(since)s"
)

_SELECT_CHANGES = (
    "SELECT m.occurred_at, m.qty_delta, m.kind = 'SALE'"
    + _STORE_MOVEMENTS
    + " AND m.occurred_at >= %(since)s AND m.occurred_at < %(until)s"
    + " ORDER BY m.occurred_at, m.id"
)

_SELECT_ON_HAND = """
    SELECT COALESCE(SUM(b.on_hand_qty), 0)
      FROM core.stock_balances AS b
      JOIN core.locations AS l ON l.id = b.location_id
     WHERE l.store_id = %s AND b.product_id = %s
"""

_INSERT_RUN = """
    INSERT INTO core.policy_runs (
        store_id, product_id, supplier_id, policy_version, computed_at,
        review_period_days, service_level, z_value, demand_window_days,
        available_days, mean_daily_demand, std_daily_demand, lead_time_days,
        lead_time_std_days, safety_stock, target_level, on_hand_qty,
        on_order_qty, committed_qty, inventory_position, net_need_qty,
        stockout_risk_on, lost_units_if_wait
    ) VALUES (
        %(store_id)s, %(product_id)s, %(supplier_id)s, %(policy_version)s,
        %(computed_at)s, %(review_period_days)s, %(service_level)s, %(z_value)s,
        %(demand_window_days)s, %(available_days)s, %(mean_daily_demand)s,
        %(std_daily_demand)s, %(lead_time_days)s, %(lead_time_std_days)s,
        %(safety_stock)s, %(target_level)s, %(on_hand_qty)s, %(on_order_qty)s,
        %(committed_qty)s, %(inventory_position)s, %(net_need_qty)s,
        %(stockout_risk_on)s, %(lost_units_if_wait)s
    ) RETURNING id
"""


class PostgresReplenishmentRepository:
    def __init__(self, connection: psycopg.Connection[TupleRow]) -> None:
        self._connection = connection

    def store_now(self) -> datetime:
        row = self._connection.execute("SELECT core.store_now()").fetchone()
        assert row is not None
        now: datetime = row[0]
        return now

    def store_policy(self, store_code: str, at: datetime) -> StorePolicy:
        row = self._connection.execute(
            _SELECT_POLICY, {"code": store_code, "at": at}
        ).fetchone()
        if row is None:
            raise LookupError(f"loja {store_code} sem política vigente")
        store_id, timezone, review_period_days, service_level = row
        return StorePolicy(
            StoreId(store_id),
            ZoneInfo(timezone),
            PolicyParameters(review_period_days, float(service_level)),
        )

    def supply_options(self, store_id: StoreId, at: datetime) -> list[SupplyOption]:
        rows = self._connection.execute(_SELECT_SUPPLY, {"store": store_id, "at": at})
        return [
            SupplyOption(
                ProductId(product_id),
                SupplierId(supplier_id),
                lead_time_days,
                LeadTimeBasis(basis),
            )
            for product_id, supplier_id, lead_time_days, basis in rows
        ]

    def stock_history(
        self,
        store_id: StoreId,
        product_id: ProductId,
        since: datetime,
        until: datetime,
        known_at: datetime,
    ) -> StockHistory:
        params = {
            "store": store_id,
            "product": product_id,
            "known_at": known_at,
            "since": since,
            "until": until,
        }
        before = self._connection.execute(_SELECT_BALANCE_BEFORE, params).fetchone()
        assert before is not None
        changes = tuple(
            StockChange(occurred_at, qty_delta, is_sale)
            for occurred_at, qty_delta, is_sale in self._connection.execute(
                _SELECT_CHANGES, params
            )
        )
        return StockHistory(int(before[0]), changes)

    def on_hand(self, store_id: StoreId, product_id: ProductId) -> int:
        row = self._connection.execute(
            _SELECT_ON_HAND, (store_id, product_id)
        ).fetchone()
        assert row is not None
        return int(row[0])

    def record_runs(self, runs: Sequence[PolicyRun]) -> list[PolicyRunId]:
        ids = []
        for run in runs:
            row = self._connection.execute(_INSERT_RUN, _columns(run)).fetchone()
            assert row is not None
            ids.append(PolicyRunId(row[0]))
        return ids


def _columns(run: PolicyRun) -> dict[str, object]:
    """O cálculo nas colunas de core.policy_runs, com as casas de cada uma."""
    return {
        "store_id": run.store_id,
        "product_id": run.product_id,
        "supplier_id": run.supplier_id,
        "policy_version": run.policy_version,
        "computed_at": run.computed_at,
        "review_period_days": run.parameters.review_period_days,
        "service_level": _decimal(run.parameters.service_level, 3),
        "z_value": _decimal(run.parameters.z, 4),
        "demand_window_days": run.demand.window_days,
        "available_days": run.demand.available_days,
        "mean_daily_demand": _decimal(run.demand.mean_daily, 4),
        "std_daily_demand": _decimal(run.demand.std_daily, 4),
        "lead_time_days": run.lead_time.days,
        "lead_time_std_days": _decimal(run.lead_time.std_days, 3),
        "safety_stock": _decimal(run.target.safety_stock, 4),
        "target_level": run.target.target_qty,
        "on_hand_qty": run.position.on_hand_qty,
        "on_order_qty": run.position.on_order_qty,
        "committed_qty": run.position.committed_qty,
        "inventory_position": run.position.total_qty,
        "net_need_qty": run.net_need_qty,
        "stockout_risk_on": run.stockout_risk_on,
        "lost_units_if_wait": _decimal(run.lost_units_if_wait, 2),
    }


def _decimal(value: float, places: int) -> Decimal:
    return Decimal(str(round(value, places)))


class PostgresReplenishmentTransaction:
    """Unidade de trabalho do domínio com o repositório da reposição ligado."""

    def __init__(self, conninfo: str) -> None:
        self._unit = UnitOfWork(conninfo, DatabaseRole.DOMAIN)
        self._repository: PostgresReplenishmentRepository | None = None

    def __enter__(self) -> Self:
        self._unit.__enter__()
        self._repository = PostgresReplenishmentRepository(self._unit.connection)
        return self

    @property
    def replenishment(self) -> PostgresReplenishmentRepository:
        if self._repository is None:
            raise RuntimeError("a transação não está aberta")
        return self._repository

    def commit(self) -> None:
        self._unit.commit()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._repository = None
        self._unit.__exit__(exc_type, exc, traceback)


def postgres_replenishment_transactions(conninfo: str) -> ReplenishmentTransactions:
    """Fábrica para a ReplenishmentReview: uma transação nova a cada revisão."""
    return lambda: PostgresReplenishmentTransaction(conninfo)
