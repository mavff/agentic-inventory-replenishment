"""Testes do domínio de fornecimento (comandos e preço por unidade, sem banco)."""

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import TracebackType
from typing import Self
from unittest.mock import create_autospec

import pytest

from mercearia.shared.types import (
    FactTime,
    ProductId,
    QuoteRequestId,
    StoreId,
    SupplierId,
    SupplierMessageId,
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
from mercearia.sourcing.ports import SourcingRepository
from mercearia.sourcing.service import SourcingService

ASKED_AT = datetime(2026, 1, 12, 11, 2, tzinfo=UTC)  # segunda D8, 08:02 local
WATER = ProductId(1)

QUOTE = RequestQuote(
    store_id=StoreId(1),
    supplier_id=SupplierId(1),
    external_ref="QR-0001",
    requested_by=RequesterKind.POLICY,
    requested_at=ASKED_AT,
    reply_deadline_at=ASKED_AT + timedelta(hours=8),
    items=(QuoteItem(WATER, needed_qty=15, needed_by_on=date(2026, 1, 19)),),
)

OFFER = RecordOffer(
    supplier_product_id=SupplierProductId(4),
    source_message_id=SupplierMessageId(1),
    unit_price=Decimal("2.2000"),
    valid_until=ASKED_AT + timedelta(days=3),
    verdict=OfferVerdict.VALID,
    created_at=ASKED_AT + timedelta(hours=6),
)


@pytest.mark.parametrize(
    ("pack_price", "pack_size", "unit_price"),
    [
        ("13.20", 6, "2.2000"),  # Alfa: "cx c/6 R$ 13,20"
        ("12.30", 12, "1.0250"),
        ("10.00", 3, "3.3333"),  # dízima: 4 casas, arredondando metade para cima
        ("0.05", 8, "0.0063"),
    ],
)
def test_pack_price_becomes_unit_price(
    pack_price: str, pack_size: int, unit_price: str
) -> None:
    assert unit_price_from_pack(Decimal(pack_price), pack_size) == Decimal(unit_price)


@pytest.mark.parametrize(
    ("pack_price", "pack_size", "message"),
    [("13.20", 0, "pelo menos 1"), ("0", 6, "positivo"), ("13.205", 6, "2 casas")],
)
def test_invalid_pack_price_is_refused(
    pack_price: str, pack_size: int, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        unit_price_from_pack(Decimal(pack_price), pack_size)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"external_ref": " "}, "external_ref"),
        ({"reply_deadline_at": ASKED_AT}, "prazo de resposta"),
        ({"items": ()}, "pelo menos um item"),
        ({"items": (QuoteItem(WATER, 15), QuoteItem(WATER, 3))}, "repetido"),
        ({"requested_at": datetime(2026, 1, 12, 8, 2)}, "fuso"),
    ],
)
def test_invalid_quote_is_refused(change: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        replace(QUOTE, **change)  # type: ignore[arg-type]


def test_quote_items_are_numbered_from_one() -> None:
    quote = replace(QUOTE, items=(QuoteItem(WATER, 15), QuoteItem(ProductId(2), 6)))

    assert [line for line, _ in quote.numbered_items()] == [1, 2]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"unit_price": Decimal("0")}, "positivo"),
        ({"unit_price": Decimal("2.20001")}, "4 casas"),
        ({"available_qty": -1}, "disponibilidade"),
        ({"valid_until": ASKED_AT}, "valer depois"),
        ({"verdict": OfferVerdict.AMBIGUOUS}, "motivo"),
        ({"verdict": OfferVerdict.REJECTED, "verdict_notes": "  "}, "motivo"),
    ],
)
def test_invalid_offer_is_refused(change: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        replace(OFFER, **change)  # type: ignore[arg-type]


def test_ambiguous_offer_keeps_its_reason() -> None:
    offer = replace(
        OFFER,
        verdict=OfferVerdict.AMBIGUOUS,
        verdict_notes="preço por caixa ou unidade?",
    )

    assert offer.verdict_notes == "preço por caixa ou unidade?"


def test_message_needs_an_id_and_a_body() -> None:
    times = FactTime.at(ASKED_AT)
    with pytest.raises(ValueError, match="body"):
        RecordSupplierMessage(
            SupplierId(1), MessageDirection.INBOUND, "M-1", " ", times
        )
    with pytest.raises(ValueError, match="external_message_id"):
        RecordSupplierMessage(SupplierId(1), MessageDirection.INBOUND, "", "ok", times)


class FakeTransaction:
    """Transação em memória que só registra se houve commit."""

    def __init__(self) -> None:
        self.sourcing = create_autospec(SourcingRepository, instance=True)
        self.committed = False

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        return None

    def commit(self) -> None:
        self.committed = True


def test_service_commits_writes_and_not_reads() -> None:
    writing, reading = FakeTransaction(), FakeTransaction()
    reading.sourcing.quote_status.return_value = QuoteStatus.OPEN

    SourcingService(lambda: writing).request_quote(QUOTE)
    status = SourcingService(lambda: reading).quote_status(QuoteRequestId(1))

    writing.sourcing.request_quote.assert_called_once_with(QUOTE)
    assert writing.committed
    assert (status, reading.committed) == (QuoteStatus.OPEN, False)
