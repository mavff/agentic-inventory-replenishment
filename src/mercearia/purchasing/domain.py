"""Domínio de compras: itens, versões e a decisão presa ao conteúdo exibido.

Módulo puro. O hash de uma versão é o SHA-256 do texto "linha|produto|oferta|
caixas", uma linha por item; o banco calcula o mesmo texto e recusa a versão
se não bater (migração 0007). A justificativa fica fora do hash: mudar a
explicação não muda a compra.
"""

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from mercearia.replenishment.packs import PackRule, round_to_packs
from mercearia.replenishment.review import PolicyRun
from mercearia.shared.types import (
    OfferId,
    PolicyRunId,
    ProductId,
    ProposalVersionId,
    StoreId,
    SupplierId,
)

_HASH = re.compile(r"^[0-9a-f]{64}$")


class AuthorKind(StrEnum):
    """Quem escreveu a versão (espelha o CHECK de core.proposal_versions)."""

    POLICY = "POLICY"
    AGENT = "AGENT"
    HUMAN = "HUMAN"


class Decision(StrEnum):
    """Decisão sobre uma versão (espelha o CHECK de core.approval_decisions)."""

    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class ProposalStatus(StrEnum):
    """Status derivado da versão (core.proposal_version_status)."""

    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    SUPERSEDED = "SUPERSEDED"
    EXPIRED = "EXPIRED"


def _require_text(name: str, value: str) -> None:
    if not value.strip():
        raise ValueError(f"{name} não pode ser vazio")


def _require_aware(name: str, value: datetime) -> None:
    if value.utcoffset() is None:
        raise ValueError(f"{name} precisa de fuso horário")


@dataclass(frozen=True, slots=True)
class Alternative:
    """Outra oferta considerada para o item e por que ficou de fora."""

    offer_id: OfferId
    reason_not_chosen: str

    def __post_init__(self) -> None:
        _require_text("reason_not_chosen", self.reason_not_chosen)


@dataclass(frozen=True, slots=True)
class ProposalItem:
    """Um produto da proposta: a oferta escolhida e quantas caixas."""

    product_id: ProductId
    offer_id: OfferId
    packs: int
    rationale: str
    policy_run_id: PolicyRunId | None = None
    assumptions: str | None = None
    alternatives: tuple[Alternative, ...] = ()

    def __post_init__(self) -> None:
        if self.packs <= 0:
            raise ValueError("o item precisa de pelo menos uma caixa")
        _require_text("rationale", self.rationale)
        offers = [alternative.offer_id for alternative in self.alternatives]
        if self.offer_id in offers or len(set(offers)) != len(offers):
            raise ValueError("alternativa repetida ou igual à oferta escolhida")


def content_hash(items: Sequence[ProposalItem]) -> str:
    """SHA-256 do que a aprovação cobre: linha, produto, oferta e caixas."""
    lines = (
        f"{line_no}|{item.product_id}|{item.offer_id}|{item.packs}"
        for line_no, item in enumerate(items, start=1)
    )
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def _check_items(items: Sequence[ProposalItem]) -> None:
    if not items:
        raise ValueError("a versão precisa de pelo menos um item")
    products = [item.product_id for item in items]
    if len(set(products)) != len(products):
        raise ValueError("produto repetido na versão")


@dataclass(frozen=True, slots=True)
class CreateProposal:
    """Nova proposta a um fornecedor, com a versão 1."""

    external_ref: str  # chave de idempotência: a mesma proposta não duplica
    store_id: StoreId
    supplier_id: SupplierId
    author_kind: AuthorKind
    author_ref: str
    created_at: datetime
    items: tuple[ProposalItem, ...]
    note: str | None = None

    def __post_init__(self) -> None:
        _require_text("external_ref", self.external_ref)
        _require_text("author_ref", self.author_ref)
        _require_aware("created_at", self.created_at)
        _check_items(self.items)

    @property
    def content_hash(self) -> str:
        return content_hash(self.items)


@dataclass(frozen=True, slots=True)
class ReviseProposal:
    """Próxima versão: substitui uma versão ainda não decidida."""

    supersedes_version_id: ProposalVersionId
    author_kind: AuthorKind
    author_ref: str
    created_at: datetime
    items: tuple[ProposalItem, ...]
    note: str | None = None

    def __post_init__(self) -> None:
        _require_text("author_ref", self.author_ref)
        _require_aware("created_at", self.created_at)
        _check_items(self.items)

    @property
    def content_hash(self) -> str:
        return content_hash(self.items)


@dataclass(frozen=True, slots=True)
class DecideProposal:
    """Aprovar ou rejeitar o conteúdo exato que foi exibido (versão + hash)."""

    proposal_version_id: ProposalVersionId
    shown_hash: str
    decision: Decision
    decided_by: str
    decided_at: datetime
    comment: str | None = None

    def __post_init__(self) -> None:
        if not _HASH.match(self.shown_hash):
            raise ValueError("o hash exibido precisa ter 64 dígitos hexadecimais")
        _require_text("decided_by", self.decided_by)
        _require_aware("decided_at", self.decided_at)


def item_from_policy(
    run: PolicyRun,
    run_id: PolicyRunId,
    offer_id: OfferId,
    pack_rule: PackRule,
    alternatives: tuple[Alternative, ...] = (),
) -> ProposalItem | None:
    """Item da proposta a partir do cálculo da política; None se nada falta."""
    rounded = round_to_packs(run.net_need_qty, pack_rule)
    if rounded.packs == 0:
        return None
    rationale = rounded.explain(run.demand.mean_daily)
    if run.stockout_risk_on is not None:
        rationale += f"; falta prevista em {run.stockout_risk_on:%d/%m}"
    return ProposalItem(
        product_id=run.product_id,
        offer_id=offer_id,
        packs=rounded.packs,
        rationale=rationale,
        policy_run_id=run_id,
        alternatives=alternatives,
    )
