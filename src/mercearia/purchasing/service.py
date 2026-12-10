"""Casos de uso das propostas: cada registro numa transação própria.

O hash de cada versão é conferido pelo banco no COMMIT: se os itens gravados
não baterem com ele, a transação inteira é desfeita.
"""

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Protocol

from mercearia.purchasing.domain import (
    CreateProposal,
    DecideProposal,
    ProposalStatus,
    ReviseProposal,
)
from mercearia.purchasing.ports import (
    DecisionRecorded,
    PurchasingRepository,
    VersionRecorded,
)
from mercearia.shared.types import ProposalVersionId


class PurchasingTransaction(Protocol):
    """Transação aberta com acesso ao repositório de compras."""

    @property
    def purchasing(self) -> PurchasingRepository: ...

    def commit(self) -> None: ...


PurchasingTransactions = Callable[[], AbstractContextManager[PurchasingTransaction]]


class PurchasingService:
    """Cria e revisa propostas, grava decisões e lê o status das versões."""

    def __init__(self, transactions: PurchasingTransactions) -> None:
        self._transactions = transactions

    def create_proposal(self, command: CreateProposal) -> VersionRecorded:
        return self._write(lambda purchasing: purchasing.create_proposal(command))

    def revise_proposal(self, command: ReviseProposal) -> VersionRecorded:
        return self._write(lambda purchasing: purchasing.revise_proposal(command))

    def decide(self, command: DecideProposal) -> DecisionRecorded:
        return self._write(lambda purchasing: purchasing.decide(command))

    def version_status(self, version_id: ProposalVersionId) -> ProposalStatus:
        return self._read(lambda purchasing: purchasing.version_status(version_id))

    def _write[T](self, action: Callable[[PurchasingRepository], T]) -> T:
        """Executa e confirma; qualquer erro desfaz a transação inteira."""
        with self._transactions() as transaction:
            result = action(transaction.purchasing)
            transaction.commit()
        return result

    def _read[T](self, action: Callable[[PurchasingRepository], T]) -> T:
        """Executa sem confirmar: uma leitura não deixa rastro no banco."""
        with self._transactions() as transaction:
            return action(transaction.purchasing)
