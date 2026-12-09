"""Testes da revisão da política com um repositório em memória (sem banco)."""

from collections import Counter
from collections.abc import Sequence
from datetime import datetime, timedelta
from types import TracebackType
from typing import Self
from zoneinfo import ZoneInfo

from mercearia.replenishment.forecast import StockChange
from mercearia.replenishment.policy import LeadTimeBasis, PolicyParameters
from mercearia.replenishment.ports import StockHistory, StorePolicy, SupplyOption
from mercearia.replenishment.review import PolicyRun
from mercearia.replenishment.service import ReplenishmentReview
from mercearia.shared.types import PolicyRunId, ProductId, StoreId, SupplierId

ZONE = ZoneInfo("America/Sao_Paulo")
MONDAY = datetime(2026, 2, 2, 8, 0, tzinfo=ZONE)
WATER, COKE, NEW = ProductId(1), ProductId(2), ProductId(3)
ALFA, BETA = SupplierId(10), SupplierId(20)


class FakeRepository:
    """Água com dois fornecedores, Coca com um, e um produto ainda sem vendas."""

    def __init__(self, now: datetime) -> None:
        self.now = now
        self.history_reads: Counter[ProductId] = Counter()
        self.recorded: list[PolicyRun] = []

    def store_now(self) -> datetime:
        return self.now

    def store_policy(self, store_code: str, at: datetime) -> StorePolicy:
        return StorePolicy(StoreId(1), ZONE, PolicyParameters(7, 0.95))

    def supply_options(self, store_id: StoreId, at: datetime) -> list[SupplyOption]:
        return [
            SupplyOption(WATER, ALFA, 2, LeadTimeBasis.CALENDAR),
            SupplyOption(WATER, BETA, 3, LeadTimeBasis.BUSINESS),
            SupplyOption(COKE, ALFA, 2, LeadTimeBasis.CALENDAR),
            SupplyOption(NEW, ALFA, 2, LeadTimeBasis.CALENDAR),
        ]

    def stock_history(
        self,
        store_id: StoreId,
        product_id: ProductId,
        since: datetime,
        until: datetime,
        known_at: datetime,
    ) -> StockHistory:
        self.history_reads[product_id] += 1
        if product_id == NEW:
            return StockHistory(0, ())
        sales = tuple(
            StockChange(since + timedelta(days=d, hours=12), -4, is_sale=True)
            for d in range(28)
        )
        return StockHistory(500, sales)

    def on_hand(self, store_id: StoreId, product_id: ProductId) -> int:
        return 20

    def record_runs(self, runs: Sequence[PolicyRun]) -> list[PolicyRunId]:
        self.recorded.extend(runs)
        return [PolicyRunId(i + 1) for i in range(len(runs))]


class FakeTransaction:
    def __init__(self, repository: FakeRepository) -> None:
        self.replenishment = repository
        self.committed = False

    def __enter__(self) -> Self:
        return self

    def commit(self) -> None:
        self.committed = True

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        return None


def review(now: datetime = MONDAY) -> tuple[FakeRepository, FakeTransaction]:
    repository = FakeRepository(now)
    transaction = FakeTransaction(repository)
    ReplenishmentReview(lambda: transaction).run("LJ-001")
    return repository, transaction


def test_one_run_per_product_and_supplier_reading_history_once() -> None:
    repository, transaction = review()

    pairs = [(run.product_id, run.supplier_id) for run in repository.recorded]
    assert pairs == [(WATER, ALFA), (WATER, BETA), (COKE, ALFA)]
    assert repository.history_reads == Counter({WATER: 1, COKE: 1, NEW: 1})
    assert transaction.committed


def test_product_without_history_is_skipped_with_the_reason() -> None:
    repository = FakeRepository(MONDAY)
    result = ReplenishmentReview(lambda: FakeTransaction(repository)).run("LJ-001")

    assert set(result.skipped) == {NEW}
    assert "0 dia(s) com produto disponível" in result.skipped[NEW]
    assert result.run_ids == (PolicyRunId(1), PolicyRunId(2), PolicyRunId(3))


def test_business_days_count_from_the_review_day() -> None:
    monday, _ = review(MONDAY)
    friday, _ = review(MONDAY + timedelta(days=4))

    beta = {
        r.computed_at.date(): r.lead_time.days
        for r in monday.recorded + friday.recorded
        if r.supplier_id == BETA
    }
    assert beta == {MONDAY.date(): 3, (MONDAY + timedelta(days=4)).date(): 5}


def test_steady_demand_gives_a_steady_target() -> None:
    repository, _ = review()

    water = next(r for r in repository.recorded if r.supplier_id == ALFA)
    assert (water.demand.mean_daily, water.demand.std_daily) == (4, 0)
    assert water.target.target_qty == 36  # 4/dia x 9 dias, sem incerteza
    assert water.net_need_qty == 16  # 36 - 20 na prateleira
