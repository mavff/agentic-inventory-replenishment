"""Cotações, mensagens e ofertas: regras do banco e o que cada agente vê."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import psycopg
import pytest
from psycopg import errors
from psycopg.rows import TupleRow, dict_row

from mercearia.infrastructure.db.unit_of_work import DatabaseRole, UnitOfWork
from tests.integration.helpers import Shelf

pytestmark = pytest.mark.integration

Connection = psycopg.Connection[TupleRow]

ASKED_AT = datetime(2026, 12, 1, 11, 0, tzinfo=UTC)  # antes do relógio dos testes
REPLIED_AT = ASKED_AT + timedelta(hours=3)


def _id(connection: Connection, query: str, *params: object) -> int:
    row = connection.execute(query, params).fetchone()
    assert row is not None
    new_id: int = row[0]
    return new_id


@dataclass(frozen=True)
class Catalog:
    """Loja, dois produtos e dois fornecedores que vendem o primeiro produto."""

    store_id: int
    product_id: int
    other_product_id: int
    supplier_id: int
    other_supplier_id: int
    item_id: int  # supplier_products: fornecedor x produto, caixa de 6
    other_item_id: int  # supplier_products: outro fornecedor x produto


@pytest.fixture
def catalog(admin: Connection, shelf: Shelf) -> Catalog:
    tag = shelf.tag
    row = admin.execute(
        "SELECT l.store_id, p.category_id FROM core.locations AS l, core.products AS p"
        " WHERE l.id = %s AND p.id = %s",
        (shelf.location_id, shelf.product_id),
    ).fetchone()
    assert row is not None
    store_id, category_id = row
    other_product = _id(
        admin,
        "INSERT INTO core.products (sku, name, category_id, shelf_life_days)"
        " VALUES (%s, 'Outro produto', %s, 365) RETURNING id",
        f"SIM-{tag}-B",
        category_id,
    )
    suppliers = [
        _id(
            admin,
            "INSERT INTO core.suppliers (code, name, status, registered_at)"
            " VALUES (%s, 'Fornecedor de teste', 'ACTIVE', %s) RETURNING id",
            f"FOR-{tag}-{n}",
            ASKED_AT,
        )
        for n in (1, 2)
    ]
    items = [
        _id(
            admin,
            "INSERT INTO core.supplier_products"
            " (supplier_id, product_id, supplier_sku, pack_size, min_order_packs)"
            " VALUES (%s, %s, %s, %s, 1) RETURNING id",
            supplier,
            shelf.product_id,
            f"S-{tag}-{n}",
            pack,
        )
        for n, (supplier, pack) in enumerate(zip(suppliers, (6, 12), strict=True))
    ]
    return Catalog(
        store_id,
        shelf.product_id,
        other_product,
        suppliers[0],
        suppliers[1],
        items[0],
        items[1],
    )


def quote(
    connection: Connection,
    catalog: Catalog,
    *,
    product_id: int | None = None,
    deadline: datetime = ASKED_AT + timedelta(days=1),
) -> tuple[int, int]:
    """Cotação ao primeiro fornecedor com um item; devolve (cotação, item)."""
    quote_id = _id(
        connection,
        "INSERT INTO core.quote_requests (store_id, supplier_id, external_ref,"
        " requested_by_kind, requested_at, reply_deadline_at)"
        " VALUES (%s, %s, %s, 'POLICY', %s, %s) RETURNING id",
        catalog.store_id,
        catalog.supplier_id,
        f"QR-{uuid4().hex[:8]}",
        ASKED_AT,
        deadline,
    )
    item_id = _id(
        connection,
        "INSERT INTO core.quote_request_items"
        " (quote_request_id, line_no, product_id, needed_qty, needed_by_on)"
        " VALUES (%s, 1, %s, 15, %s) RETURNING id",
        quote_id,
        product_id or catalog.product_id,
        (ASKED_AT + timedelta(days=7)).date(),
    )
    return quote_id, item_id


def message(
    connection: Connection,
    supplier_id: int,
    quote_id: int | None,
    *,
    direction: str = "INBOUND",
    recorded_at: datetime = REPLIED_AT,
    external_id: str | None = None,
) -> int:
    return _id(
        connection,
        "INSERT INTO core.supplier_messages (supplier_id, direction, quote_request_id,"
        " external_message_id, body, occurred_at, recorded_at)"
        " VALUES (%s, %s, %s, %s, 'cx c/6 R$ 13,20, entrega qua', %s, %s)"
        " RETURNING id",
        supplier_id,
        direction,
        quote_id,
        external_id or f"MSG-{uuid4().hex[:8]}",
        recorded_at,
        recorded_at,
    )


def offer(connection: Connection, **columns: object) -> int:
    names = ", ".join(columns)
    values = ", ".join(f"%({name})s" for name in columns)
    row = connection.execute(
        f"INSERT INTO core.offers ({names}) VALUES ({values}) RETURNING id", columns
    ).fetchone()
    assert row is not None
    offer_id: int = row[0]
    return offer_id


def alfa_offer(item_id: int, message_id: int, quote_item_id: int) -> dict[str, object]:
    """A oferta da Alfa do exemplo do plano: R$ 2,20/un, entrega em D10."""
    return {
        "supplier_product_id": item_id,
        "quote_request_item_id": quote_item_id,
        "source_message_id": message_id,
        "unit_price": Decimal("2.2000"),
        "promised_on": (ASKED_AT + timedelta(days=2)).date(),
        "valid_until": REPLIED_AT + timedelta(days=3),
        "verdict": "VALID",
        "created_at": REPLIED_AT + timedelta(minutes=1),
    }


def test_domain_records_the_reply_and_each_agent_sees_its_share(
    database_conninfo: str, catalog: Catalog
) -> None:
    with UnitOfWork(database_conninfo, DatabaseRole.DOMAIN) as uow:
        quote_id, quote_item = quote(uow.connection, catalog)
        reply = message(uow.connection, catalog.supplier_id, quote_id)
        offer_id = offer(
            uow.connection, **alfa_offer(catalog.item_id, reply, quote_item)
        )
        uow.commit()

    with UnitOfWork(database_conninfo, DatabaseRole.REPLENISHMENT_AGENT) as uow:
        status = uow.connection.execute(
            "SELECT status FROM replenishment_view.quote_requests WHERE id = %s",
            (quote_id,),
        ).fetchone()
        with uow.connection.cursor(row_factory=dict_row) as cursor:
            seen = cursor.execute(
                "SELECT * FROM replenishment_view.offers WHERE id = %s", (offer_id,)
            ).fetchone()
    with UnitOfWork(database_conninfo, DatabaseRole.SUPPLIER_AGENT) as uow:
        body = uow.connection.execute(
            "SELECT body FROM supplier_view.supplier_messages WHERE id = %s", (reply,)
        ).fetchone()

    assert status == ("ANSWERED",)
    assert seen is not None
    assert (seen["unit_price"], seen["verdict"], seen["superseded"]) == (
        Decimal("2.2000"),
        "VALID",
        False,
    )
    assert "source_message_id" not in seen and "verdict_notes" not in seen
    assert body == ("cx c/6 R$ 13,20, entrega qua",)


Setup = Callable[[Connection, Catalog], dict[str, object]]


def _other_product(connection: Connection, catalog: Catalog) -> dict[str, object]:
    quote_id, quote_item = quote(
        connection, catalog, product_id=catalog.other_product_id
    )
    reply = message(connection, catalog.supplier_id, quote_id)
    return alfa_offer(catalog.item_id, reply, quote_item)


def _other_supplier_message(
    connection: Connection, catalog: Catalog
) -> dict[str, object]:
    _, quote_item = quote(connection, catalog)
    reply = message(connection, catalog.other_supplier_id, None)
    return alfa_offer(catalog.item_id, reply, quote_item)


def _outbound_message(connection: Connection, catalog: Catalog) -> dict[str, object]:
    quote_id, quote_item = quote(connection, catalog)
    sent = message(connection, catalog.supplier_id, quote_id, direction="OUTBOUND")
    return alfa_offer(catalog.item_id, sent, quote_item)


def _supersedes_other_item(
    connection: Connection, catalog: Catalog
) -> dict[str, object]:
    reply = message(connection, catalog.other_supplier_id, None)
    other = offer(
        connection,
        **alfa_offer(catalog.other_item_id, reply, 0) | {"quote_request_item_id": None},
    )
    quote_id, quote_item = quote(connection, catalog)
    own = message(connection, catalog.supplier_id, quote_id)
    return alfa_offer(catalog.item_id, own, quote_item) | {"supersedes_offer_id": other}


@pytest.mark.parametrize(
    ("setup", "message_part"),
    [
        (_other_product, "outro produto ou fornecedor"),
        (_other_supplier_message, "próprio fornecedor"),
        (_outbound_message, "próprio fornecedor"),
        (_supersedes_other_item, "substituída"),
    ],
)
def test_offer_must_match_its_quote_and_its_source(
    admin: Connection, catalog: Catalog, setup: Setup, message_part: str
) -> None:
    columns = setup(admin, catalog)

    with pytest.raises(errors.CheckViolation, match=message_part):
        offer(admin, **columns)


@pytest.mark.parametrize(
    ("change", "constraint"),
    [
        ({"unit_price": Decimal("0")}, "offers_unit_price_check"),
        ({"verdict": "AMBIGUOUS"}, "offers_notes_check"),
        ({"valid_until": REPLIED_AT}, "offers_validity_check"),
    ],
)
def test_offer_values_are_checked(
    admin: Connection, catalog: Catalog, change: dict[str, object], constraint: str
) -> None:
    quote_id, quote_item = quote(admin, catalog)
    reply = message(admin, catalog.supplier_id, quote_id)

    with pytest.raises(errors.CheckViolation, match=constraint):
        offer(admin, **alfa_offer(catalog.item_id, reply, quote_item) | change)


def test_message_from_the_future_is_refused(
    admin: Connection, catalog: Catalog
) -> None:
    with pytest.raises(errors.CheckViolation, match="indisponível"):
        message(
            admin,
            catalog.supplier_id,
            None,
            recorded_at=datetime(2027, 3, 1, tzinfo=UTC),
        )


def test_resent_message_is_recognized_by_its_id(
    admin: Connection, catalog: Catalog
) -> None:
    message(admin, catalog.supplier_id, None, external_id=f"MSG-{catalog.store_id}")

    with pytest.raises(errors.UniqueViolation):
        message(admin, catalog.supplier_id, None, external_id=f"MSG-{catalog.store_id}")


def test_message_cannot_answer_another_suppliers_quote(
    admin: Connection, catalog: Catalog
) -> None:
    quote_id, _ = quote(admin, catalog)

    with pytest.raises(errors.ForeignKeyViolation):
        message(admin, catalog.other_supplier_id, quote_id)


def test_quote_status_follows_the_reply_and_the_deadline(
    admin: Connection, catalog: Catalog
) -> None:
    open_quote, _ = quote(admin, catalog, deadline=datetime(2027, 6, 1, tzinfo=UTC))
    expired, _ = quote(admin, catalog)
    answered, _ = quote(admin, catalog)
    message(admin, catalog.supplier_id, answered)

    statuses: dict[int, str] = dict(
        admin.execute(
            "SELECT quote_request_id, status FROM core.quote_request_status"
            " WHERE quote_request_id = ANY(%s)",
            ([open_quote, expired, answered],),
        ).fetchall()
    )

    assert statuses == {open_quote: "OPEN", expired: "EXPIRED", answered: "ANSWERED"}


def test_sourcing_records_cannot_be_changed(
    admin: Connection, catalog: Catalog
) -> None:
    quote_id, quote_item = quote(admin, catalog)
    reply = message(admin, catalog.supplier_id, quote_id)
    offer_id = offer(admin, **alfa_offer(catalog.item_id, reply, quote_item))

    for statement, params in [
        ("UPDATE core.offers SET unit_price = 1 WHERE id = %s", (offer_id,)),
        ("DELETE FROM core.supplier_messages WHERE id = %s", (reply,)),
        (
            "UPDATE core.quote_requests SET supplier_id = %s WHERE id = %s",
            (catalog.other_supplier_id, quote_id),
        ),
    ]:
        with pytest.raises(errors.RestrictViolation, match="imutável"):
            admin.execute(statement, params)


@pytest.mark.parametrize(
    "statement",
    [
        "SELECT count(*) FROM core.supplier_messages",
        "INSERT INTO replenishment_view.offers (verdict) VALUES ('VALID')",
    ],
)
def test_replenishment_agent_cannot_read_core_or_write_offers(
    database_conninfo: str, statement: str
) -> None:
    with (
        UnitOfWork(database_conninfo, DatabaseRole.REPLENISHMENT_AGENT) as uow,
        pytest.raises(errors.InsufficientPrivilege),
    ):
        uow.connection.execute(statement)
