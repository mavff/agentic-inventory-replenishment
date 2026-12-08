"""Unidade de trabalho: uma transação PostgreSQL com o papel certo do banco."""

from enum import StrEnum
from types import TracebackType
from typing import Self

import psycopg
from psycopg import sql
from psycopg.rows import TupleRow


class DatabaseRole(StrEnum):
    """Papéis criados pela migração 0003; o código só assume estes."""

    DOMAIN = "merc_domain"
    SIMULATOR = "merc_simulator"
    REPLENISHMENT_AGENT = "merc_replenishment_agent"
    SUPPLIER_AGENT = "merc_supplier_agent"
    EVAL = "merc_eval"


class UnitOfWork:
    """Uma transação, um papel do banco: tudo é confirmado junto ou nada fica.

        with UnitOfWork(conninfo, DatabaseRole.DOMAIN) as uow:
            ...                 # os repositórios usam uow.connection
            uow.commit()        # sem esta linha, tudo é desfeito ao sair

    Depois do commit a conexão é fechada: continuar usando-a seria rodar fora
    do papel, porque o SET LOCAL ROLE vale só até o fim da transação.
    """

    def __init__(
        self,
        conninfo: str,
        role: DatabaseRole,
        *,
        statement_timeout_ms: int = 5_000,
    ) -> None:
        if statement_timeout_ms <= 0:
            raise ValueError("statement_timeout_ms precisa ser positivo")
        self._conninfo = conninfo
        self._role = role
        self._statement_timeout_ms = statement_timeout_ms
        self._connection: psycopg.Connection[TupleRow] | None = None

    def __enter__(self) -> Self:
        connection = psycopg.connect(self._conninfo, autocommit=False)
        try:
            connection.execute(
                sql.SQL("SET LOCAL ROLE {}").format(sql.Identifier(self._role))
            )
            connection.execute(
                "SELECT set_config('statement_timeout', %s, true)",
                (str(self._statement_timeout_ms),),
            )
        except BaseException:
            connection.close()
            raise
        self._connection = connection
        return self

    @property
    def connection(self) -> psycopg.Connection[TupleRow]:
        """Conexão da transação aberta, para os repositórios."""
        if self._connection is None:
            raise RuntimeError("a unidade de trabalho não está aberta")
        return self._connection

    def commit(self) -> None:
        """Confirma a transação e encerra a unidade."""
        connection = self.connection
        try:
            connection.commit()
        finally:
            self._close()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._connection is not None:
            try:
                self._connection.rollback()
            finally:
                self._close()

    def _close(self) -> None:
        if self._connection is not None:
            self._connection.close()
            self._connection = None
