"""Porta do fornecimento: o que a aplicação grava e lê, sem dizer como.

Todo registro informa se foi gravado agora ou se já existia (reenvio
idempotente); um reenvio com conteúdo diferente vira IdempotencyConflict.
"""

from dataclasses import dataclass
from typing import Protocol

from mercearia.shared.types import (
    OfferId,
    QuoteRequestId,
    QuoteRequestItemId,
    SupplierMessageId,
)
from mercearia.sourcing.domain import (
    QuoteStatus,
    RecordOffer,
    RecordSupplierMessage,
    RequestQuote,
)


@dataclass(frozen=True, slots=True)
class QuoteRequested:
    """Cotação gravada, com os ids dos itens na ordem das linhas."""

    quote_request_id: QuoteRequestId
    item_ids: tuple[QuoteRequestItemId, ...]
    replayed: bool


@dataclass(frozen=True, slots=True)
class MessageRecorded:
    message_id: SupplierMessageId
    replayed: bool


@dataclass(frozen=True, slots=True)
class OfferRecorded:
    offer_id: OfferId
    replayed: bool


class SourcingRepository(Protocol):
    """Persistência do fornecimento, dentro de uma transação já aberta."""

    def request_quote(self, command: RequestQuote) -> QuoteRequested:
        """Grava a cotação e seus itens."""
        ...

    def record_message(self, command: RecordSupplierMessage) -> MessageRecorded:
        """Grava a mensagem como chegou ou saiu."""
        ...

    def record_offer(self, command: RecordOffer) -> OfferRecorded:
        """Grava a oferta conferida; uma por mensagem e item do fornecedor."""
        ...

    def quote_status(self, quote_request_id: QuoteRequestId) -> QuoteStatus:
        """Status da cotação no relógio da loja; LookupError se não existe."""
        ...
