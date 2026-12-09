"""Revisão da política: um cálculo por produto e fornecedor, numa transação.

Lê da loja a política vigente, os fornecedores de cada produto, o histórico
das últimas 4 semanas e o saldo, calcula e grava cada PolicyRun. Um produto
com poucos dias disponíveis fica de fora, com o motivo, sem parar os outros.
"""

from collections.abc import Callable, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

from mercearia.replenishment.forecast import (
    DaySales,
    InsufficientHistory,
    daily_history,
)
from mercearia.replenishment.policy import LeadTime
from mercearia.replenishment.ports import ReplenishmentRepository, StorePolicy
from mercearia.replenishment.review import (
    DEMAND_WINDOW_DAYS,
    PolicyRun,
    review_product,
)
from mercearia.shared.types import PolicyRunId, ProductId


class ReplenishmentTransaction(Protocol):
    """Transação aberta com acesso ao repositório da reposição."""

    @property
    def replenishment(self) -> ReplenishmentRepository: ...

    def commit(self) -> None: ...


ReplenishmentTransactions = Callable[
    [], AbstractContextManager[ReplenishmentTransaction]
]


@dataclass(frozen=True, slots=True)
class ReviewResult:
    runs: tuple[PolicyRun, ...]
    run_ids: tuple[PolicyRunId, ...]
    skipped: Mapping[ProductId, str]  # produto fora da revisão e o motivo


class ReplenishmentReview:
    """Roda a política (R,S) para todos os produtos de uma loja."""

    def __init__(self, transactions: ReplenishmentTransactions) -> None:
        self._transactions = transactions

    def run(self, store_code: str) -> ReviewResult:
        with self._transactions() as transaction:
            store = transaction.replenishment
            now = store.store_now()
            policy = store.store_policy(store_code, now)
            today = now.astimezone(policy.zone).date()
            runs: list[PolicyRun] = []
            skipped: dict[ProductId, str] = {}
            seen: dict[ProductId, tuple[list[DaySales], int]] = {}
            for option in store.supply_options(policy.store_id, now):
                product = option.product_id
                if product in skipped:
                    continue
                if product not in seen:
                    seen[product] = _history(store, policy, product, today, now)
                history, on_hand = seen[product]
                try:
                    runs.append(
                        review_product(
                            store_id=policy.store_id,
                            product_id=product,
                            supplier_id=option.supplier_id,
                            computed_at=now,
                            today=today,
                            parameters=policy.parameters,
                            lead_time=LeadTime.from_terms(
                                option.lead_time_days, option.lead_time_basis, today
                            ),
                            history=history,
                            on_hand_qty=on_hand,
                        )
                    )
                except InsufficientHistory as error:
                    skipped[product] = str(error)
            run_ids = store.record_runs(runs)
            transaction.commit()
        return ReviewResult(tuple(runs), tuple(run_ids), skipped)


def _history(
    store: ReplenishmentRepository,
    policy: StorePolicy,
    product: ProductId,
    today: date,
    now: datetime,
) -> tuple[list[DaySales], int]:
    """Vendas e disponibilidade dos 28 dias anteriores a hoje, e o saldo atual."""
    first_day = today - timedelta(days=DEMAND_WINDOW_DAYS)
    stock = store.stock_history(
        policy.store_id,
        product,
        since=_midnight(first_day, policy.zone),
        until=_midnight(today, policy.zone),
        known_at=now,
    )
    history = daily_history(
        stock.balance_before,
        stock.changes,
        first_day,
        DEMAND_WINDOW_DAYS,
        policy.zone,
    )
    return history, store.on_hand(policy.store_id, product)


def _midnight(day: date, zone: ZoneInfo) -> datetime:
    return datetime.combine(day, time(0, 0), zone)
