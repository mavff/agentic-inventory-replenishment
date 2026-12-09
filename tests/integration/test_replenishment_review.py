"""Revisão da política de ponta a ponta, sobre o banco com o cadastro do piloto.

Quatro semanas de vendas da água Fonte Aurora são gravadas pelo serviço de
estoque; a revisão de segunda-feira deve chegar aos mesmos números da conta
pura e gravá-los em core.policy_runs, um por fornecedor.
"""

from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import psycopg
import pytest

from mercearia.infrastructure.db.inventory_transaction import (
    postgres_inventory_transactions,
)
from mercearia.infrastructure.db.replenishment_repository import (
    postgres_replenishment_transactions,
)
from mercearia.infrastructure.db.unit_of_work import DatabaseRole, UnitOfWork
from mercearia.inventory.domain import OpenStock, RecordSale, SaleChannel, SaleLine
from mercearia.inventory.service import InventoryService
from mercearia.replenishment.forecast import DaySales
from mercearia.replenishment.policy import LeadTime, PolicyParameters
from mercearia.replenishment.review import review_product
from mercearia.replenishment.service import ReplenishmentReview
from mercearia.shared.types import FactTime, LocationId, ProductId, StoreId, SupplierId

pytestmark = pytest.mark.integration

ZONE = ZoneInfo("America/Sao_Paulo")
FIRST_DAY = datetime(2026, 1, 5, tzinfo=ZONE).date()  # segunda
REVIEW_AT = datetime(2026, 2, 2, 8, 0, tzinfo=ZONE)  # segunda, 4 semanas depois
OPENING_QTY = 200


def daily_qty(offset: int) -> int:
    return 3 + offset % 3  # 3, 4, 5, 3, 4, 5...


def ids(conninfo: str) -> tuple[StoreId, LocationId, ProductId, dict[str, SupplierId]]:
    with psycopg.connect(conninfo) as connection:
        row = connection.execute(
            "SELECT s.id, l.id, p.id FROM core.stores AS s"
            " JOIN core.locations AS l ON l.store_id = s.id AND l.code = 'VENDA'"
            " CROSS JOIN core.products AS p"
            " WHERE s.code = 'LJ-001' AND p.sku = 'SIM-AGUA-1500'"
        ).fetchone()
        suppliers = {
            code: SupplierId(supplier_id)
            for code, supplier_id in connection.execute(
                "SELECT code, id FROM core.suppliers"
            )
        }
    assert row is not None
    return StoreId(row[0]), LocationId(row[1]), ProductId(row[2]), suppliers


def test_review_matches_the_pure_calculation(run_conninfo: str) -> None:
    store_id, location_id, water, suppliers = ids(run_conninfo)
    with psycopg.connect(run_conninfo, autocommit=True) as admin:
        admin.execute(
            "INSERT INTO core.store_clock (current_at) VALUES (%s)", (REVIEW_AT,)
        )
    inventory = InventoryService(postgres_inventory_transactions(run_conninfo))
    opened_at = datetime(2026, 1, 4, 12, 0, tzinfo=ZONE)
    inventory.open_stock(
        OpenStock(
            location_id, water, OPENING_QTY, Decimal("2.2685"), FactTime.at(opened_at)
        )
    )
    sales = [
        RecordSale(
            location_id,
            f"HIST-{offset}",
            SaleChannel.SIMULATED,
            FactTime(sold_at, sold_at + timedelta(minutes=5)),
            (SaleLine(water, daily_qty(offset), Decimal("3.49")),),
        )
        for offset in range(28)
        for sold_at in [
            datetime.combine(
                FIRST_DAY + timedelta(days=offset), datetime.min.time(), ZONE
            )
            + timedelta(hours=15)
        ]
    ]
    inventory.record_sales(sales)

    result = ReplenishmentReview(postgres_replenishment_transactions(run_conninfo)).run(
        "LJ-001"
    )

    sold = sum(daily_qty(offset) for offset in range(28))
    history = [
        DaySales(FIRST_DAY + timedelta(days=offset), daily_qty(offset), True)
        for offset in range(28)
    ]
    expected = {
        code: review_product(
            store_id=store_id,
            product_id=water,
            supplier_id=suppliers[code],
            computed_at=REVIEW_AT,
            today=REVIEW_AT.date(),
            parameters=PolicyParameters(7, 0.95),
            lead_time=LeadTime(days),
            history=history,
            on_hand_qty=OPENING_QTY - sold,
        )
        for code, days in [
            ("FOR-ALFA", 2),
            ("FOR-BETA", 3),
        ]  # Beta: 3 úteis numa segunda
    }
    assert len(result.runs) == 2  # só a água tem histórico; os outros ficam de fora
    assert len(result.skipped) == 37
    with UnitOfWork(run_conninfo, DatabaseRole.REPLENISHMENT_AGENT) as uow:
        rows = uow.connection.execute(
            "SELECT supplier_id, lead_time_days, available_days, mean_daily_demand,"
            " target_level, on_hand_qty, net_need_qty, stockout_risk_on"
            " FROM replenishment_view.policy_runs WHERE product_id = %s"
            " ORDER BY lead_time_days",
            (water,),
        ).fetchall()
    assert rows == [
        (
            run.supplier_id,
            run.lead_time.days,
            28,
            Decimal(str(round(run.demand.mean_daily, 4))),
            run.target.target_qty,
            OPENING_QTY - sold,
            run.net_need_qty,
            run.stockout_risk_on,
        )
        for run in (expected["FOR-ALFA"], expected["FOR-BETA"])
    ]
