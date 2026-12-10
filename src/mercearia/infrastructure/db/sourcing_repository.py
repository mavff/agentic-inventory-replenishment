"""Adaptador PostgreSQL da porta do fornecimento (mercearia.sourcing.ports).

Roda com o papel merc_domain. Cada gravação usa INSERT ... ON CONFLICT DO
NOTHING na chave natural: um reenvio igual devolve o que já existe, e um
reenvio diferente vira IdempotencyConflict. As regras de origem da oferta e
o "nada do futuro" das mensagens ficam no banco (migração 0006).
"""

from types import TracebackType
from typing import Any, Self

import psycopg
from psycopg.rows import TupleRow

from mercearia.infrastructure.db.unit_of_work import DatabaseRole, UnitOfWork
from mercearia.shared.errors import IdempotencyConflict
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
from mercearia.sourcing.ports import MessageRecorded, OfferRecorded, QuoteRequested
from mercearia.sourcing.service import SourcingTransactions

_INSERT_QUOTE = """
    INSERT INTO core.quote_requests (
        store_id, supplier_id, external_ref, requested_by_kind, requested_at,
        reply_deadline_at
    )
    VALUES (%s, %s, %s, %s, %s, %s)
    ON CONFLICT (external_ref) DO NOTHING
    RETURNING id
"""

_INSERT_QUOTE_ITEM = """
    INSERT INTO core.quote_request_items (
        quote_request_id, line_no, product_id, needed_qty, needed_by_on
    )
    VALUES (%s, %s, %s, %s, %s)
    RETURNING id
"""

_SELECT_QUOTE = """
    SELECT id, store_id, supplier_id, requested_by_kind, requested_at,
           reply_deadline_at
      FROM core.quote_requests
     WHERE external_ref = %s
"""

_SELECT_QUOTE_ITEMS = """
    SELECT id, line_no, product_id, needed_qty, needed_by_on
      FROM core.quote_request_items
     WHERE quote_request_id = %s
     ORDER BY line_no
"""

_INSERT_MESSAGE = """
    INSERT INTO core.supplier_messages (
        supplier_id, direction, quote_request_id, external_message_id, body,
        occurred_at, recorded_at
    )
    VALUES (%s, %s, %s, %s, %s, %s, %s)
    ON CONFLICT (external_message_id) DO NOTHING
    RETURNING id
"""

_SELECT_MESSAGE = """
    SELECT id, supplier_id, direction, quote_request_id, body, occurred_at,
           recorded_at
      FROM core.supplier_messages
     WHERE external_message_id = %s
"""

_OFFER_COLUMNS = (
    "supplier_product_id",
    "source_message_id",
    "unit_price",
    "valid_until",
    "verdict",
    "created_at",
    "quote_request_item_id",
    "available_qty",
    "promised_on",
    "verdict_notes",
    "supersedes_offer_id",
)

_INSERT_OFFER = f"""
    INSERT INTO core.offers ({", ".join(_OFFER_COLUMNS)})
    VALUES ({", ".join(["%s"] * len(_OFFER_COLUMNS))})
    ON CONFLICT (source_message_id, supplier_product_id) DO NOTHING
    RETURNING id
"""

_SELECT_OFFER = f"""
    SELECT id, {", ".join(_OFFER_COLUMNS)}
      FROM core.offers
     WHERE source_message_id = %s AND supplier_product_id = %s
"""

_SELECT_STATUS = """
    SELECT status FROM core.quote_request_status WHERE quote_request_id = %s
"""


def _require_same(key: str, stored: tuple[Any, ...], sent: tuple[Any, ...]) -> None:
    """Reenvio só é aceito se trouxer exatamente o que já foi gravado."""
    if stored != sent:
        raise IdempotencyConflict(
            f"a chave {key!r} foi reenviada com conteúdo diferente do já gravado"
        )


class PostgresSourcingRepository:
    """Implementa SourcingRepository com SQL explícito sobre o schema core."""

    def __init__(self, connection: psycopg.Connection[TupleRow]) -> None:
        self._connection = connection

    def request_quote(self, command: RequestQuote) -> QuoteRequested:
        row = self._connection.execute(
            _INSERT_QUOTE,
            (
                command.store_id,
                command.supplier_id,
                command.external_ref,
                command.requested_by.value,
                command.requested_at,
                command.reply_deadline_at,
            ),
        ).fetchone()
        if row is None:
            return self._replay_quote(command)
        quote_id = QuoteRequestId(row[0])
        item_ids = tuple(
            QuoteRequestItemId(
                self._one(
                    _INSERT_QUOTE_ITEM,
                    (
                        quote_id,
                        line_no,
                        item.product_id,
                        item.needed_qty,
                        item.needed_by_on,
                    ),
                )[0]
            )
            for line_no, item in command.numbered_items()
        )
        return QuoteRequested(quote_id, item_ids, replayed=False)

    def record_message(self, command: RecordSupplierMessage) -> MessageRecorded:
        sent = (
            command.supplier_id,
            command.direction.value,
            command.quote_request_id,
            command.body,
            command.times.occurred_at,
            command.times.recorded_at,
        )
        row = self._connection.execute(
            _INSERT_MESSAGE,
            (*sent[:3], command.external_message_id, *sent[3:]),
        ).fetchone()
        if row is not None:
            return MessageRecorded(SupplierMessageId(row[0]), replayed=False)
        stored = self._one(_SELECT_MESSAGE, (command.external_message_id,))
        _require_same(command.external_message_id, stored[1:], sent)
        return MessageRecorded(SupplierMessageId(stored[0]), replayed=True)

    def record_offer(self, command: RecordOffer) -> OfferRecorded:
        sent = (
            command.supplier_product_id,
            command.source_message_id,
            command.unit_price,
            command.valid_until,
            command.verdict.value,
            command.created_at,
            command.quote_request_item_id,
            command.available_qty,
            command.promised_on,
            command.verdict_notes,
            command.supersedes_offer_id,
        )
        row = self._connection.execute(_INSERT_OFFER, sent).fetchone()
        if row is not None:
            return OfferRecorded(OfferId(row[0]), replayed=False)
        stored = self._one(
            _SELECT_OFFER, (command.source_message_id, command.supplier_product_id)
        )
        key = f"oferta da mensagem {command.source_message_id}"
        _require_same(key, stored[1:], sent)
        return OfferRecorded(OfferId(stored[0]), replayed=True)

    def quote_status(self, quote_request_id: QuoteRequestId) -> QuoteStatus:
        row = self._connection.execute(_SELECT_STATUS, (quote_request_id,)).fetchone()
        if row is None:
            raise LookupError(f"cotação {quote_request_id} não existe")
        return QuoteStatus(row[0])

    def _replay_quote(self, command: RequestQuote) -> QuoteRequested:
        header = self._one(_SELECT_QUOTE, (command.external_ref,))
        items = self._connection.execute(_SELECT_QUOTE_ITEMS, (header[0],)).fetchall()
        stored = (*header[1:], tuple(tuple(item[1:]) for item in items))
        sent = (
            command.store_id,
            command.supplier_id,
            command.requested_by.value,
            command.requested_at,
            command.reply_deadline_at,
            tuple(
                (line_no, item.product_id, item.needed_qty, item.needed_by_on)
                for line_no, item in command.numbered_items()
            ),
        )
        _require_same(command.external_ref, stored, sent)
        item_ids = tuple(QuoteRequestItemId(item[0]) for item in items)
        return QuoteRequested(QuoteRequestId(header[0]), item_ids, replayed=True)

    def _one(self, query: str, params: tuple[Any, ...]) -> tuple[Any, ...]:
        row = self._connection.execute(query, params).fetchone()
        if row is None:
            raise LookupError("a consulta não devolveu nenhuma linha")
        return row


class PostgresSourcingTransaction:
    """Unidade de trabalho do domínio com o repositório do fornecimento ligado."""

    def __init__(self, conninfo: str) -> None:
        self._unit = UnitOfWork(conninfo, DatabaseRole.DOMAIN)
        self._repository: PostgresSourcingRepository | None = None

    def __enter__(self) -> Self:
        self._unit.__enter__()
        self._repository = PostgresSourcingRepository(self._unit.connection)
        return self

    @property
    def sourcing(self) -> PostgresSourcingRepository:
        if self._repository is None:
            raise RuntimeError("a transação não está aberta")
        return self._repository

    def commit(self) -> None:
        self._unit.commit()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._repository = None
        self._unit.__exit__(exc_type, exc, traceback)


def postgres_sourcing_transactions(conninfo: str) -> SourcingTransactions:
    """Fábrica para o SourcingService: uma transação nova a cada chamada."""
    return lambda: PostgresSourcingTransaction(conninfo)
