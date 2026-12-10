"""Porta de compras: o que a aplicação grava e lê, sem dizer como.

Todo registro informa se foi gravado agora ou se já existia (reenvio
idempotente); um reenvio com conteúdo diferente vira IdempotencyConflict.
"""

from dataclasses import dataclass
from typing import Protocol

from mercearia.purchasing.domain import (
    CreateProposal,
    DecideProposal,
    ProposalStatus,
    ReviseProposal,
)
from mercearia.shared.types import ApprovalDecisionId, ProposalId, ProposalVersionId


@dataclass(frozen=True, slots=True)
class VersionRecorded:
    """Versão gravada, com o código da proposta para mostrar ao aprovador."""

    proposal_id: ProposalId
    code: str  # gerado pelo banco, ex. PR-0012
    version_id: ProposalVersionId
    version_no: int
    content_hash: str
    replayed: bool


@dataclass(frozen=True, slots=True)
class DecisionRecorded:
    decision_id: ApprovalDecisionId
    replayed: bool


class PurchasingRepository(Protocol):
    """Persistência de propostas e decisões, dentro de uma transação aberta."""

    def create_proposal(self, command: CreateProposal) -> VersionRecorded:
        """Grava a proposta e a versão 1 com os itens."""
        ...

    def revise_proposal(self, command: ReviseProposal) -> VersionRecorded:
        """Grava a próxima versão no lugar da que ela substitui."""
        ...

    def decide(self, command: DecideProposal) -> DecisionRecorded:
        """Grava a decisão; o banco exige o hash da versão."""
        ...

    def version_status(self, version_id: ProposalVersionId) -> ProposalStatus:
        """Status da versão no relógio da loja; LookupError se não existe."""
        ...
