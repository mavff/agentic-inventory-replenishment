"""Fornecimento de ponta a ponta com o exemplo do plano, no banco do piloto.

Segunda-feira D8: faltam 15 un de água até D15. A loja cota com a Alfa e a
Beta; a Alfa responde "cx c/6 R$ 13,20, entrega qua" (R$ 2,20/un, chega em
D10) e a Beta "R$ 2,05/un, mín. 2 fardos, 3 dias úteis" (chega em D11).
"""

from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import psycopg
import pytest

from mercearia.infrastructure.db.sourcing_repository import (
    postgres_sourcing_transactions,
)
from mercearia.infrastructure.db.unit_of_work import DatabaseRole, UnitOfWork
from mercearia.shared.errors import IdempotencyConflict
from mercearia.shared.types import (
    FactTime,
    ProductId,
    StoreId,
    SupplierId,
    SupplierProductId,
)
from mercearia.sourcing.domain import (
    MessageDirection,
    OfferVerdict,
    QuoteItem,
    QuoteStatus,
    RecordOffer,
    RecordSupplierMessage,
    RequesterKind,
    RequestQuote,
    unit_price_from_pack,
)
from mercearia.sourcing.ports import OfferRecorded, QuoteRequested
from mercearia.sourcing.service import SourcingService

pytestmark = pytest.mark.integration

ZONE = ZoneInfo("America/Sao_Paulo")
D8 = datetime(2026, 1, 12, 8, 0, tzinfo=ZONE)  # segunda-feira da revisão
D10, D11, D15 = date(2026, 1, 14), date(2026, 1, 15), date(2026, 1, 19)


@dataclass(frozen=True)
class Pilot:
    store: StoreId
    water: ProductId
    suppliers: dict[str, SupplierId]
    items: dict[str, SupplierProductId]  # item de água de cada fornecedor


@pytest.fixture
def pilot(run_conninfo: str) -> Pilot:
    with psycopg.connect(run_conninfo, autocommit=True) as admin:
        admin.execute(
            "INSERT INTO core.store_clock (current_at) VALUES (%s)",
            (D8 + timedelta(hours=10),),
        )
        row = admin.execute(
            "SELECT s.id, p.id FROM core.stores AS s, core.products AS p"
            " WHERE s.code = 'LJ-001' AND p.sku = 'SIM-AGUA-1500'"
        ).fetchone()
        assert row is not None
        items = admin.execute(
            "SELECT s.code, s.id, sp.id FROM core.supplier_products AS sp"
            " JOIN core.suppliers AS s ON s.id = sp.supplier_id"
            " WHERE sp.product_id = %s",
            (row[1],),
        ).fetchall()
    return Pilot(
        StoreId(row[0]),
        ProductId(row[1]),
        {code: SupplierId(supplier) for code, supplier, _ in items},
        {code: SupplierProductId(item) for code, _, item in items},
    )


def ask(service: SourcingService, pilot: Pilot, code: str) -> QuoteRequested:
    return service.request_quote(
        RequestQuote(
            store_id=pilot.store,
            supplier_id=pilot.suppliers[code],
            external_ref=f"QR-D8-{code}",
            requested_by=RequesterKind.POLICY,
            requested_at=D8 + timedelta(minutes=2),
            reply_deadline_at=D8 + timedelta(hours=8),
            items=(QuoteItem(pilot.water, needed_qty=15, needed_by_on=D15),),
        )
    )


def reply(
    service: SourcingService,
    pilot: Pilot,
    code: str,
    quote: QuoteRequested,
    body: str,
    unit_price: Decimal,
    promised_on: date,
    *,
    suffix: str = "",
    supersedes: OfferRecorded | None = None,
) -> OfferRecorded:
    """Grava a resposta do fornecedor e, depois, a oferta conferida."""
    received = D8 + timedelta(hours=6)
    message = service.record_message(
        RecordSupplierMessage(
            supplier_id=pilot.suppliers[code],
            direction=MessageDirection.INBOUND,
            external_message_id=f"MSG-D8-{code}{suffix}",
            body=body,
            times=FactTime.at(received),
            quote_request_id=quote.quote_request_id,
        )
    )
    return service.record_offer(
        RecordOffer(
            supplier_product_id=pilot.items[code],
            source_message_id=message.message_id,
            unit_price=unit_price,
            valid_until=received + timedelta(days=3),
            verdict=OfferVerdict.VALID,
            created_at=received + timedelta(minutes=5),
            quote_request_item_id=quote.item_ids[0],
            promised_on=promised_on,
            supersedes_offer_id=supersedes.offer_id if supersedes else None,
        )
    )


def test_plan_example_gives_two_comparable_offers(
    run_conninfo: str, pilot: Pilot
) -> None:
    service = SourcingService(postgres_sourcing_transactions(run_conninfo))
    alfa_quote, beta_quote = (
        ask(service, pilot, "FOR-ALFA"),
        ask(service, pilot, "FOR-BETA"),
    )
    alfa = reply(
        service,
        pilot,
        "FOR-ALFA",
        alfa_quote,
        "cx c/6 R$ 13,20, entrega qua",
        unit_price_from_pack(Decimal("13.20"), 6),
        D10,
    )
    beta = reply(
        service,
        pilot,
        "FOR-BETA",
        beta_quote,
        "R$ 2,05/un, mín. 2 fardos, 3 dias úteis",
        Decimal("2.05"),
        D11,
    )

    with UnitOfWork(run_conninfo, DatabaseRole.REPLENISHMENT_AGENT) as uow:
        offers = uow.connection.execute(
            "SELECT id, unit_price, promised_on FROM replenishment_view.offers"
            " ORDER BY unit_price"
        ).fetchall()

    assert service.quote_status(alfa_quote.quote_request_id) is QuoteStatus.ANSWERED
    assert offers == [
        (beta.offer_id, Decimal("2.0500"), D11),
        (alfa.offer_id, Decimal("2.2000"), D10),
    ]


def test_resending_the_same_records_changes_nothing(
    run_conninfo: str, pilot: Pilot
) -> None:
    service = SourcingService(postgres_sourcing_transactions(run_conninfo))
    first_quote = ask(service, pilot, "FOR-ALFA")
    first_offer = reply(
        service, pilot, "FOR-ALFA", first_quote, "R$ 2,20/un", Decimal("2.2"), D10
    )

    again_quote = ask(service, pilot, "FOR-ALFA")
    again_offer = reply(
        service, pilot, "FOR-ALFA", first_quote, "R$ 2,20/un", Decimal("2.2"), D10
    )

    assert again_quote == replace(first_quote, replayed=True)
    assert again_offer == replace(first_offer, replayed=True)
    with psycopg.connect(run_conninfo) as admin:
        counts = admin.execute(
            "SELECT (SELECT count(*) FROM core.quote_requests),"
            " (SELECT count(*) FROM core.supplier_messages),"
            " (SELECT count(*) FROM core.offers)"
        ).fetchone()
    assert counts == (1, 1, 1)


def test_same_key_with_other_content_is_a_conflict(
    run_conninfo: str, pilot: Pilot
) -> None:
    service = SourcingService(postgres_sourcing_transactions(run_conninfo))
    quote = ask(service, pilot, "FOR-ALFA")
    reply(service, pilot, "FOR-ALFA", quote, "R$ 2,20/un", Decimal("2.2"), D10)

    with pytest.raises(IdempotencyConflict, match="MSG-D8-FOR-ALFA"):
        reply(service, pilot, "FOR-ALFA", quote, "R$ 2,10/un", Decimal("2.1"), D10)


def test_renegotiated_offer_supersedes_the_first(
    run_conninfo: str, pilot: Pilot
) -> None:
    service = SourcingService(postgres_sourcing_transactions(run_conninfo))
    quote = ask(service, pilot, "FOR-BETA")
    first = reply(service, pilot, "FOR-BETA", quote, "R$ 2,05/un", Decimal("2.05"), D11)

    better = reply(
        service,
        pilot,
        "FOR-BETA",
        quote,
        "fechamos em R$ 1,98/un",
        Decimal("1.98"),
        D11,
        suffix="-2",
        supersedes=first,
    )

    with UnitOfWork(run_conninfo, DatabaseRole.REPLENISHMENT_AGENT) as uow:
        current: dict[int, bool] = dict(
            uow.connection.execute(
                "SELECT id, superseded FROM replenishment_view.offers"
            ).fetchall()
        )
    assert current == {first.offer_id: True, better.offer_id: False}
