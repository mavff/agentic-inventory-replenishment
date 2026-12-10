"""Domínio de fornecimento: cotação, mensagem do fornecedor e oferta.

Módulo puro: cada comando é um valor imutável que só existe se for válido, e
o banco confere as mesmas regras de novo (defesa em profundidade). A oferta é
o que sobra da mensagem depois de conferida: números, nunca o texto.
"""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from mercearia.shared.types import (
    FactTime,
    OfferId,
    ProductId,
    QuoteRequestId,
    QuoteRequestItemId,
    StoreId,
    SupplierId,
    SupplierMessageId,
    SupplierProductId,
    as_money,
    as_unit_cost,
)

UNIT_PRICE_STEP = Decimal("0.0001")  # 4 casas, como core.offers.unit_price


class RequesterKind(StrEnum):
    """Quem pediu a cotação (espelha o CHECK de core.quote_requests)."""

    POLICY = "POLICY"
    AGENT = "AGENT"
    HUMAN = "HUMAN"


class MessageDirection(StrEnum):
    """Sentido da mensagem (espelha o CHECK de core.supplier_messages)."""

    OUTBOUND = "OUTBOUND"  # da loja para o fornecedor
    INBOUND = "INBOUND"  # do fornecedor para a loja


class OfferVerdict(StrEnum):
    """Resultado da conferência da oferta (espelha o CHECK de core.offers)."""

    VALID = "VALID"
    AMBIGUOUS = "AMBIGUOUS"  # falta algo para comparar: pede esclarecimento
    REJECTED = "REJECTED"  # não atende: produto, prazo ou condição errados


class QuoteStatus(StrEnum):
    """Status derivado da cotação (core.quote_request_status)."""

    OPEN = "OPEN"
    ANSWERED = "ANSWERED"
    EXPIRED = "EXPIRED"


def unit_price_from_pack(pack_price: Decimal, pack_size: int) -> Decimal:
    """Preço por unidade com 4 casas: a caixa de 6 a R$ 13,20 dá R$ 2,2000."""
    if pack_size < 1:
        raise ValueError("a caixa precisa de pelo menos 1 unidade")
    if as_money(pack_price) <= 0:
        raise ValueError("o preço da caixa precisa ser positivo")
    return (pack_price / pack_size).quantize(UNIT_PRICE_STEP, ROUND_HALF_UP)


def _require_text(name: str, value: str) -> None:
    if not value.strip():
        raise ValueError(f"{name} não pode ser vazio")


def _require_aware(name: str, value: datetime) -> None:
    if value.utcoffset() is None:
        raise ValueError(f"{name} precisa de fuso horário")


@dataclass(frozen=True, slots=True)
class QuoteItem:
    """Um produto cotado: quanto e, se houver risco de falta, até quando."""

    product_id: ProductId
    needed_qty: int
    needed_by_on: date | None = None

    def __post_init__(self) -> None:
        if self.needed_qty <= 0:
            raise ValueError("a quantidade cotada precisa ser positiva")


@dataclass(frozen=True, slots=True)
class RequestQuote:
    """Pedido de preço e prazo a um fornecedor, com um item por produto."""

    store_id: StoreId
    supplier_id: SupplierId
    external_ref: str  # chave de idempotência: o mesmo pedido não duplica
    requested_by: RequesterKind
    requested_at: datetime
    reply_deadline_at: datetime
    items: tuple[QuoteItem, ...]

    def __post_init__(self) -> None:
        _require_text("external_ref", self.external_ref)
        _require_aware("requested_at", self.requested_at)
        _require_aware("reply_deadline_at", self.reply_deadline_at)
        if self.reply_deadline_at <= self.requested_at:
            raise ValueError("o prazo de resposta precisa ser depois do pedido")
        if not self.items:
            raise ValueError("a cotação precisa de pelo menos um item")
        products = [item.product_id for item in self.items]
        if len(set(products)) != len(products):
            raise ValueError("produto repetido na cotação")

    def numbered_items(self) -> tuple[tuple[int, QuoteItem], ...]:
        """Itens com o número da linha, começando em 1."""
        return tuple(enumerate(self.items, start=1))


@dataclass(frozen=True, slots=True)
class RecordSupplierMessage:
    """Mensagem trocada com o fornecedor, guardada como chegou ou saiu."""

    supplier_id: SupplierId
    direction: MessageDirection
    external_message_id: str  # chave de idempotência: o reenvio não duplica
    body: str
    times: FactTime
    quote_request_id: QuoteRequestId | None = None

    def __post_init__(self) -> None:
        _require_text("external_message_id", self.external_message_id)
        _require_text("body", self.body)


@dataclass(frozen=True, slots=True)
class RecordOffer:
    """Oferta conferida a partir de uma mensagem recebida do fornecedor."""

    supplier_product_id: SupplierProductId
    source_message_id: SupplierMessageId
    unit_price: Decimal  # por unidade, com até 4 casas
    valid_until: datetime
    verdict: OfferVerdict
    created_at: datetime
    quote_request_item_id: QuoteRequestItemId | None = None
    available_qty: int | None = None
    promised_on: date | None = None  # sem data: vale o prazo das condições
    verdict_notes: str | None = None
    supersedes_offer_id: OfferId | None = None

    def __post_init__(self) -> None:
        if as_unit_cost(self.unit_price) <= 0:
            raise ValueError("o preço por unidade precisa ser positivo")
        if self.available_qty is not None and self.available_qty < 0:
            raise ValueError("a disponibilidade não pode ser negativa")
        _require_aware("valid_until", self.valid_until)
        _require_aware("created_at", self.created_at)
        if self.valid_until <= self.created_at:
            raise ValueError("a oferta precisa valer depois de criada")
        if (
            self.verdict is not OfferVerdict.VALID
            and not (self.verdict_notes or "").strip()
        ):
            raise ValueError("oferta ambígua ou recusada precisa do motivo")
