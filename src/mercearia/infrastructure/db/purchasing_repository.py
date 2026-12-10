"""Adaptador PostgreSQL da porta de compras (mercearia.purchasing.ports).

Roda com o papel merc_domain. Reenvio seguro pela chave natural de cada fato:
a proposta pela `external_ref`, a revisão pela versão que ela substitui e a
decisão pela versão decidida. Um reenvio igual devolve o que já existe; um
diferente vira IdempotencyConflict. As regras de versão, hash e decisão ficam
no banco (migração 0007).
"""

from collections.abc import Sequence
from datetime import datetime
from types import TracebackType
from typing import Any, Self

import psycopg
from psycopg.rows import TupleRow

from mercearia.infrastructure.db.unit_of_work import DatabaseRole, UnitOfWork
from mercearia.purchasing.domain import (
    AuthorKind,
    CreateProposal,
    DecideProposal,
    ProposalItem,
    ProposalStatus,
    ReviseProposal,
)
from mercearia.purchasing.ports import DecisionRecorded, VersionRecorded
from mercearia.purchasing.service import PurchasingTransactions
from mercearia.shared.errors import IdempotencyConflict
from mercearia.shared.types import ApprovalDecisionId, ProposalId, ProposalVersionId

_INSERT_PROPOSAL = """
    INSERT INTO core.proposals (external_ref, store_id, supplier_id, created_at)
    VALUES (%s, %s, %s, %s)
    ON CONFLICT (external_ref) DO NOTHING
    RETURNING id, code
"""

_SELECT_PROPOSAL = """
    SELECT p.id, p.code, p.store_id, p.supplier_id, p.created_at, v.id
      FROM core.proposals AS p
      JOIN core.proposal_versions AS v
        ON v.proposal_id = p.id AND v.version_no = 1
     WHERE p.external_ref = %s
"""

_INSERT_VERSION = """
    INSERT INTO core.proposal_versions (
        proposal_id, version_no, supersedes_version_id, author_kind, author_ref,
        content_hash, note, created_at
    )
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
    ON CONFLICT (supersedes_version_id) DO NOTHING
    RETURNING id
"""

_SELECT_PREVIOUS = """
    SELECT v.proposal_id, p.code, v.version_no
      FROM core.proposal_versions AS v
      JOIN core.proposals AS p ON p.id = v.proposal_id
     WHERE v.id = %s
"""

_SELECT_SUCCESSOR = """
    SELECT id FROM core.proposal_versions WHERE supersedes_version_id = %s
"""

_SELECT_VERSION = """
    SELECT author_kind, author_ref, content_hash, note, created_at
      FROM core.proposal_versions
     WHERE id = %s
"""

_INSERT_ITEM = """
    INSERT INTO core.proposal_items (
        proposal_version_id, line_no, product_id, offer_id, policy_run_id,
        proposed_packs, rationale, assumptions
    )
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
    RETURNING id
"""

_INSERT_ALTERNATIVE = """
    INSERT INTO core.proposal_item_alternatives
           (proposal_item_id, offer_id, reason_not_chosen)
    VALUES (%s, %s, %s)
"""

_SELECT_ITEMS = """
    SELECT i.line_no, i.product_id, i.offer_id, i.policy_run_id,
           i.proposed_packs, i.rationale, i.assumptions,
           COALESCE(
               array_agg(ARRAY[a.offer_id::text, a.reason_not_chosen]
                         ORDER BY a.offer_id) FILTER (WHERE a.offer_id IS NOT NULL),
               '{}'
           )
      FROM core.proposal_items AS i
      LEFT JOIN core.proposal_item_alternatives AS a ON a.proposal_item_id = i.id
     WHERE i.proposal_version_id = %s
     GROUP BY i.id
     ORDER BY i.line_no
"""

_INSERT_DECISION = """
    INSERT INTO core.approval_decisions (
        proposal_version_id, approved_content_hash, decision, decided_by,
        decided_at, comment
    )
    VALUES (%s, %s, %s, %s, %s, %s)
    ON CONFLICT (proposal_version_id) DO NOTHING
    RETURNING id
"""

_SELECT_DECISION = """
    SELECT id, approved_content_hash, decision, decided_by, decided_at, comment
      FROM core.approval_decisions
     WHERE proposal_version_id = %s
"""

_SELECT_STATUS = """
    SELECT status FROM core.proposal_version_status WHERE proposal_version_id = %s
"""


def _require_same(key: str, stored: tuple[Any, ...], sent: tuple[Any, ...]) -> None:
    """Reenvio só é aceito se trouxer exatamente o que já foi gravado."""
    if stored != sent:
        raise IdempotencyConflict(
            f"a chave {key!r} foi reenviada com conteúdo diferente do já gravado"
        )


def _items_as_stored(items: Sequence[ProposalItem]) -> tuple[Any, ...]:
    """Os itens no formato em que _SELECT_ITEMS os devolve, para comparar."""
    return tuple(
        (
            line_no,
            item.product_id,
            item.offer_id,
            item.policy_run_id,
            item.packs,
            item.rationale,
            item.assumptions,
            [
                [str(alternative.offer_id), alternative.reason_not_chosen]
                for alternative in sorted(item.alternatives, key=lambda a: a.offer_id)
            ],
        )
        for line_no, item in enumerate(items, start=1)
    )


class PostgresPurchasingRepository:
    """Implementa PurchasingRepository com SQL explícito sobre o schema core."""

    def __init__(self, connection: psycopg.Connection[TupleRow]) -> None:
        self._connection = connection

    def create_proposal(self, command: CreateProposal) -> VersionRecorded:
        row = self._connection.execute(
            _INSERT_PROPOSAL,
            (
                command.external_ref,
                command.store_id,
                command.supplier_id,
                command.created_at,
            ),
        ).fetchone()
        if row is None:
            return self._replay_proposal(command)
        proposal_id, code = ProposalId(row[0]), str(row[1])
        version_id = self._insert_version(
            proposal_id,
            1,
            None,
            command.author_kind,
            command.author_ref,
            command.content_hash,
            command.note,
            command.created_at,
        )
        if version_id is None:
            raise LookupError("a versão 1 de uma proposta nova não foi gravada")
        self._insert_items(version_id, command.items)
        return VersionRecorded(
            proposal_id, code, version_id, 1, command.content_hash, replayed=False
        )

    def revise_proposal(self, command: ReviseProposal) -> VersionRecorded:
        previous = self._one(_SELECT_PREVIOUS, (command.supersedes_version_id,))
        proposal_id, code = ProposalId(previous[0]), str(previous[1])
        version_no = int(previous[2]) + 1
        version_id = self._insert_version(
            proposal_id,
            version_no,
            command.supersedes_version_id,
            command.author_kind,
            command.author_ref,
            command.content_hash,
            command.note,
            command.created_at,
        )
        replayed = version_id is None
        if version_id is None:
            successor = self._one(_SELECT_SUCCESSOR, (command.supersedes_version_id,))
            version_id = ProposalVersionId(successor[0])
            self._require_same_version(
                f"revisão da versão {command.supersedes_version_id}",
                version_id,
                command.author_kind,
                command.author_ref,
                command.content_hash,
                command.note,
                command.created_at,
                command.items,
            )
        else:
            self._insert_items(version_id, command.items)
        return VersionRecorded(
            proposal_id, code, version_id, version_no, command.content_hash, replayed
        )

    def decide(self, command: DecideProposal) -> DecisionRecorded:
        sent = (
            command.shown_hash,
            command.decision.value,
            command.decided_by,
            command.decided_at,
            command.comment,
        )
        row = self._connection.execute(
            _INSERT_DECISION, (command.proposal_version_id, *sent)
        ).fetchone()
        if row is not None:
            return DecisionRecorded(ApprovalDecisionId(row[0]), replayed=False)
        stored = self._one(_SELECT_DECISION, (command.proposal_version_id,))
        _require_same(
            f"decisão da versão {command.proposal_version_id}", stored[1:], sent
        )
        return DecisionRecorded(ApprovalDecisionId(stored[0]), replayed=True)

    def version_status(self, version_id: ProposalVersionId) -> ProposalStatus:
        row = self._connection.execute(_SELECT_STATUS, (version_id,)).fetchone()
        if row is None:
            raise LookupError(f"versão {version_id} não existe")
        return ProposalStatus(row[0])

    def _replay_proposal(self, command: CreateProposal) -> VersionRecorded:
        stored = self._one(_SELECT_PROPOSAL, (command.external_ref,))
        proposal_id, code, version_id = (
            ProposalId(stored[0]),
            str(stored[1]),
            ProposalVersionId(stored[5]),
        )
        _require_same(
            command.external_ref,
            stored[2:5],
            (command.store_id, command.supplier_id, command.created_at),
        )
        self._require_same_version(
            command.external_ref,
            version_id,
            command.author_kind,
            command.author_ref,
            command.content_hash,
            command.note,
            command.created_at,
            command.items,
        )
        return VersionRecorded(
            proposal_id, code, version_id, 1, command.content_hash, replayed=True
        )

    def _insert_version(
        self,
        proposal_id: ProposalId,
        version_no: int,
        supersedes: ProposalVersionId | None,
        author_kind: AuthorKind,
        author_ref: str,
        content_hash: str,
        note: str | None,
        created_at: datetime,
    ) -> ProposalVersionId | None:
        row = self._connection.execute(
            _INSERT_VERSION,
            (
                proposal_id,
                version_no,
                supersedes,
                author_kind.value,
                author_ref,
                content_hash,
                note,
                created_at,
            ),
        ).fetchone()
        return None if row is None else ProposalVersionId(row[0])

    def _insert_items(
        self, version_id: ProposalVersionId, items: Sequence[ProposalItem]
    ) -> None:
        for line_no, item in enumerate(items, start=1):
            item_row = self._one(
                _INSERT_ITEM,
                (
                    version_id,
                    line_no,
                    item.product_id,
                    item.offer_id,
                    item.policy_run_id,
                    item.packs,
                    item.rationale,
                    item.assumptions,
                ),
            )
            for alternative in item.alternatives:
                self._connection.execute(
                    _INSERT_ALTERNATIVE,
                    (item_row[0], alternative.offer_id, alternative.reason_not_chosen),
                )

    def _require_same_version(
        self,
        key: str,
        version_id: ProposalVersionId,
        author_kind: AuthorKind,
        author_ref: str,
        content_hash: str,
        note: str | None,
        created_at: datetime,
        items: Sequence[ProposalItem],
    ) -> None:
        stored = self._one(_SELECT_VERSION, (version_id,))
        stored_items = tuple(
            tuple(row) for row in self._connection.execute(_SELECT_ITEMS, (version_id,))
        )
        _require_same(
            key,
            (*stored, stored_items),
            (
                author_kind.value,
                author_ref,
                content_hash,
                note,
                created_at,
                _items_as_stored(items),
            ),
        )

    def _one(self, query: str, params: tuple[Any, ...]) -> tuple[Any, ...]:
        row = self._connection.execute(query, params).fetchone()
        if row is None:
            raise LookupError("a consulta não devolveu nenhuma linha")
        return row


class PostgresPurchasingTransaction:
    """Unidade de trabalho do domínio com o repositório de compras ligado."""

    def __init__(self, conninfo: str) -> None:
        self._unit = UnitOfWork(conninfo, DatabaseRole.DOMAIN)
        self._repository: PostgresPurchasingRepository | None = None

    def __enter__(self) -> Self:
        self._unit.__enter__()
        self._repository = PostgresPurchasingRepository(self._unit.connection)
        return self

    @property
    def purchasing(self) -> PostgresPurchasingRepository:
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


def postgres_purchasing_transactions(conninfo: str) -> PurchasingTransactions:
    """Fábrica para o PurchasingService: uma transação nova a cada chamada."""
    return lambda: PostgresPurchasingTransaction(conninfo)
