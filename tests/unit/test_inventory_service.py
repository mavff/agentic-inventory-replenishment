"""Testes do serviço de estoque com uma transação falsa (sem banco)."""

from dataclasses import replace
from datetime import UTC, datetime
from decimal import Decimal
from types import TracebackType
from typing import Self
from unittest.mock import create_autospec

import pytest

from mercearia.inventory.domain import RecordSale, SaleChannel, SaleLine
from mercearia.inventory.ports import InventoryRepository, SaleRecorded
from mercearia.inventory.service import InventoryService
from mercearia.shared.types import FactTime, LocationId, MovementId, ProductId, SaleId

SALE = RecordSale(
    location_id=LocationId(1),
    external_ref="SALE-0001",
    channel=SaleChannel.SIMULATED,
    times=FactTime.at(datetime(2026, 1, 5, 13, 0, tzinfo=UTC)),
    lines=(SaleLine(ProductId(1), qty=3, unit_price=Decimal("3.49")),),
)


class FakeTransaction:
    """Transação em memória que só registra se houve commit e fechamento."""

    def __init__(self) -> None:
        self.inventory = create_autospec(InventoryRepository, instance=True)
        self.committed = False
        self.closed = False

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.closed = True

    def commit(self) -> None:
        self.committed = True


def make_service() -> tuple[InventoryService, FakeTransaction]:
    transaction = FakeTransaction()
    return InventoryService(lambda: transaction), transaction


def test_write_commits_and_returns_the_result() -> None:
    service, transaction = make_service()
    expected = SaleRecorded(SaleId(1), (MovementId(1),), replayed=False)
    transaction.inventory.record_sale.return_value = expected

    assert service.record_sale(SALE) is expected
    transaction.inventory.record_sale.assert_called_once_with(SALE)
    assert transaction.committed and transaction.closed


def test_write_does_not_commit_when_the_repository_fails() -> None:
    service, transaction = make_service()
    transaction.inventory.record_sale.side_effect = RuntimeError("banco recusou")

    with pytest.raises(RuntimeError, match="banco recusou"):
        service.record_sale(SALE)

    assert not transaction.committed
    assert transaction.closed


def test_reads_never_commit() -> None:
    service, transaction = make_service()
    transaction.inventory.balance.return_value = None

    assert service.balance(LocationId(1), ProductId(1)) is None
    assert not transaction.committed
    assert transaction.closed


def test_record_sales_writes_all_in_one_transaction() -> None:
    service, transaction = make_service()
    recorded = SaleRecorded(SaleId(1), (MovementId(1),), replayed=False)
    transaction.inventory.record_sale.return_value = recorded
    other = replace(SALE, external_ref="SALE-0002")

    assert service.record_sales([SALE, other]) == [recorded, recorded]
    assert transaction.inventory.record_sale.call_count == 2
    assert transaction.committed and transaction.closed


def test_record_sales_keeps_nothing_when_one_sale_fails() -> None:
    service, transaction = make_service()
    recorded = SaleRecorded(SaleId(1), (MovementId(1),), replayed=False)
    transaction.inventory.record_sale.side_effect = [recorded, RuntimeError("recusada")]

    with pytest.raises(RuntimeError, match="recusada"):
        service.record_sales([SALE, replace(SALE, external_ref="SALE-0002")])

    assert not transaction.committed
