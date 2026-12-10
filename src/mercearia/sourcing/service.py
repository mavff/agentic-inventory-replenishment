"""Casos de uso do fornecimento: cada registro numa transação própria.

A mensagem e a oferta são gravadas em transações separadas de propósito: a
mensagem é um fato recebido e fica mesmo que a conferência da oferta falhe ou
aconteça depois (no incremento 6, pelo agente de fornecedores).
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Protocol

from mercearia.shared.types import QuoteRequestId
from mercearia.sourcing.domain import (
    QuoteStatus,
    RecordOffer,
    RecordSupplierMessage,
    RequestQuote,
)
from mercearia.sourcing.ports import (
    MessageRecorded,
    OfferRecorded,
    QuoteRequested,
    SourcingRepository,
)


class SourcingTransaction(Protocol):
    """Transação aberta com acesso ao repositório do fornecimento."""

    @property
    def sourcing(self) -> SourcingRepository: ...

    def commit(self) -> None: ...


SourcingTransactions = Callable[[], AbstractContextManager[SourcingTransaction]]


class SourcingService:
    """Grava cotações, mensagens e ofertas, e lê o status das cotações."""

    def __init__(self, transactions: SourcingTransactions) -> None:
        self._transactions = transactions

    def request_quote(self, command: RequestQuote) -> QuoteRequested:
        return self._write(lambda sourcing: sourcing.request_quote(command))

    def record_message(self, command: RecordSupplierMessage) -> MessageRecorded:
        return self._write(lambda sourcing: sourcing.record_message(command))

    def record_offer(self, command: RecordOffer) -> OfferRecorded:
        return self._write(lambda sourcing: sourcing.record_offer(command))

    def quote_status(self, quote_request_id: QuoteRequestId) -> QuoteStatus:
        return self._read(lambda sourcing: sourcing.quote_status(quote_request_id))

    def _write[T](self, action: Callable[[SourcingRepository], T]) -> T:
        """Executa e confirma; qualquer erro desfaz a transação inteira."""
        with self._transactions() as transaction:
            result = action(transaction.sourcing)
            transaction.commit()
        return result

    def _read[T](self, action: Callable[[SourcingRepository], T]) -> T:
        """Executa sem confirmar: uma leitura não deixa rastro no banco."""
        with self._transactions() as transaction:
            return action(transaction.sourcing)
