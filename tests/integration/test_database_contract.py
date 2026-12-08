"""Contrato entre o código e o banco: as mesmas regras dos dois lados.

Os valores aceitos e a regra de sinal dos ajustes existem no Python, para
recusar cedo e sem banco, e no PostgreSQL, para garantir a regra em qualquer
caminho. Estes testes falham se uma das cópias mudar sem a outra.
"""

import re
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import get_args

import psycopg
import pytest
from psycopg.errors import CheckViolation
from psycopg.rows import TupleRow
from pydantic import BaseModel

from mercearia.infrastructure.seed.master_data import (
    LocationRow,
    SupplierRow,
    SupplierTermsRow,
)
from mercearia.inventory.domain import (
    AdjustmentReason,
    MovementKind,
    OpenStock,
    SaleChannel,
)
from mercearia.shared.types import FactTime
from tests.integration.helpers import Shelf, in_transaction

pytestmark = pytest.mark.integration

Admin = psycopg.Connection[TupleRow]

MORNING = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)


def literal_values(model: type[BaseModel], field: str) -> set[str]:
    return set(get_args(model.model_fields[field].annotation))


@pytest.mark.parametrize(
    ("python_values", "table", "constraint"),
    [
        (
            {kind.value for kind in MovementKind},
            "core.stock_movements",
            "stock_movements_source_check",
        ),
        ({c.value for c in SaleChannel}, "core.sales", "sales_channel_check"),
        (
            {reason.value for reason in AdjustmentReason},
            "core.stock_adjustments",
            "stock_adjustments_reason_check",
        ),
        (literal_values(LocationRow, "kind"), "core.locations", "locations_kind_check"),
        (
            literal_values(SupplierRow, "status"),
            "core.suppliers",
            "suppliers_status_check",
        ),
        (
            literal_values(SupplierTermsRow, "lead_time_basis"),
            "core.supplier_terms",
            "supplier_terms_lead_time_basis_check",
        ),
    ],
    ids=[
        "MovementKind",
        "SaleChannel",
        "AdjustmentReason",
        "locations.kind",
        "suppliers.status",
        "supplier_terms.lead_time_basis",
    ],
)
def test_python_and_database_accept_the_same_values(
    admin: Admin, python_values: set[str], table: str, constraint: str
) -> None:
    row = admin.execute(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint"
        " WHERE conrelid = %s::regclass AND conname = %s",
        (table, constraint),
    ).fetchone()

    assert row is not None, f"restrição {constraint} não encontrada"
    assert set(re.findall(r"'([A-Z_]+)'::text", row[0])) == python_values


_INSERT_COUNT = """
    INSERT INTO core.physical_counts (location_id, product_id, counted_qty,
        counted_by, external_ref, occurred_at, recorded_at)
    VALUES (%(location_id)s, %(product_id)s, 0, 'contrato', %(ref)s, %(at)s, %(at)s)
    RETURNING id
"""

_INSERT_ADJUSTMENT = """
    INSERT INTO core.stock_adjustments (reason, physical_count_id, authorized_by)
    VALUES (%(reason)s, %(count_id)s, 'contrato')
    RETURNING id
"""

_INSERT_MOVEMENT = """
    INSERT INTO core.stock_movements (location_id, product_id, kind, qty_delta,
        occurred_at, recorded_at, idempotency_key, adjustment_id)
    VALUES (%(location_id)s, %(product_id)s, 'ADJUSTMENT', %(qty_delta)s,
        %(at)s, %(at)s, %(ref)s, %(adjustment_id)s)
"""


def database_accepts(
    admin: Admin, shelf: Shelf, reason: AdjustmentReason, qty_delta: int
) -> bool:
    """Grava o ajuste direto no banco, sem passar pelo domínio, e desfaz."""
    params: dict[str, object] = {
        "location_id": shelf.location_id,
        "product_id": shelf.product_id,
        "reason": reason.value,
        "qty_delta": qty_delta,
        "at": MORNING,
        "ref": f"contract-{shelf.tag}",
        "count_id": None,
    }
    try:
        with admin.transaction():
            if reason is AdjustmentReason.COUNT_DIFFERENCE:
                params["count_id"] = scalar(admin, _INSERT_COUNT, params)
            params["adjustment_id"] = scalar(admin, _INSERT_ADJUSTMENT, params)
            admin.execute(_INSERT_MOVEMENT, params)
            raise psycopg.Rollback  # o banco aceitou; nada fica gravado
    except CheckViolation:
        return False
    return True


def scalar(admin: Admin, query: str, params: Mapping[str, object]) -> int:
    row = admin.execute(query, params).fetchone()
    assert row is not None
    value: int = row[0]
    return value


@pytest.mark.parametrize("qty_delta", [-1, 0, 1])
@pytest.mark.parametrize("reason", list(AdjustmentReason))
def test_adjustment_sign_rule_is_the_same_in_python_and_database(
    database_conninfo: str,
    admin: Admin,
    shelf: Shelf,
    reason: AdjustmentReason,
    qty_delta: int,
) -> None:
    opening = OpenStock(
        shelf.location_id, shelf.product_id, 10, Decimal("2.00"), FactTime.at(MORNING)
    )
    in_transaction(database_conninfo, lambda repository: repository.open_stock(opening))

    python_accepts = reason.accepts(qty_delta)
    assert database_accepts(admin, shelf, reason, qty_delta) is python_accepts
