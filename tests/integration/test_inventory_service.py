"""O serviço de estoque ligado ao PostgreSQL real, de ponta a ponta."""

from datetime import UTC, datetime
from decimal import Decimal

import psycopg
import pytest

from mercearia.infrastructure.db.inventory_transaction import (
    postgres_inventory_transactions,
)
from mercearia.inventory.domain import OpenStock, RecordSale, SaleChannel, SaleLine
from mercearia.inventory.service import InventoryService
from mercearia.shared.types import FactTime
from tests.integration.helpers import Shelf

pytestmark = pytest.mark.integration

MORNING = datetime(2026, 1, 5, 11, 0, tzinfo=UTC)


def sale_of(shelf: Shelf, qty: int) -> RecordSale:
    return RecordSale(
        location_id=shelf.location_id,
        external_ref=f"SALE-{shelf.tag}",
        channel=SaleChannel.SIMULATED,
        times=FactTime.at(MORNING),
        lines=(SaleLine(shelf.product_id, qty, Decimal("3.49")),),
    )


def test_service_records_and_reads_through_postgres(
    database_conninfo: str, shelf: Shelf
) -> None:
    service = InventoryService(postgres_inventory_transactions(database_conninfo))

    service.open_stock(
        OpenStock(
            shelf.location_id,
            shelf.product_id,
            10,
            Decimal("2.00"),
            FactTime.at(MORNING),
        )
    )
    service.record_sale(sale_of(shelf, qty=3))

    balance = service.balance(shelf.location_id, shelf.product_id)
    assert balance is not None
    assert (balance.on_hand_qty, balance.avg_unit_cost) == (7, Decimal("2.0000"))


def test_database_rejection_leaves_nothing_behind(
    database_conninfo: str, shelf: Shelf
) -> None:
    service = InventoryService(postgres_inventory_transactions(database_conninfo))

    # Sem lançamento de abertura, o banco recusa a baixa (R27)...
    with pytest.raises(psycopg.errors.CheckViolation, match="abertura"):
        service.record_sale(sale_of(shelf, qty=1))

    # ...e o cupom, gravado antes da baixa na mesma transação, também some.
    assert service.balance(shelf.location_id, shelf.product_id) is None
    service.open_stock(
        OpenStock(
            shelf.location_id,
            shelf.product_id,
            5,
            Decimal("2.00"),
            FactTime.at(MORNING),
        )
    )
    recorded = service.record_sale(sale_of(shelf, qty=1))
    assert recorded.replayed is False
