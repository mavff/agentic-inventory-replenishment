"""Infraestrutura dos testes de integração: bancos temporários e isolados.

Cada sessão de testes cria um database com nome aleatório e aplica todas as
migrações com o Alembic (as mesmas da aplicação). Para os testes da simulação,
cria também um molde (migrado e com o cadastro do piloto) e copia dele um banco
novo por teste, como cada execução real terá o seu. Tudo é apagado no final;
os testes nunca tocam o banco de desenvolvimento.
"""

from collections.abc import Iterator
from functools import cache
from uuid import uuid4

import psycopg
import pytest
from psycopg.rows import TupleRow

from mercearia.config import DatabaseSettings
from mercearia.infrastructure.db.run_databases import DatabaseAdmin
from tests.integration.helpers import Shelf, create_shelf


@cache
def _admin() -> DatabaseAdmin:
    return DatabaseAdmin(DatabaseSettings())


def _create(name: str, *, template: str | None = None) -> None:
    try:
        _admin().create(name, template=template)
    except psycopg.OperationalError as error:
        pytest.fail(
            f"PostgreSQL indisponível ({error}); suba com: docker compose up -d --wait"
        )


@pytest.fixture(scope="session")
def database_conninfo() -> Iterator[str]:
    """String de conexão de um banco de teste migrado do zero."""
    name = f"mercearia_test_{uuid4().hex[:8]}"
    _create(name)
    try:
        _admin().migrate(name)
        yield _admin().conninfo(name)
    finally:
        _admin().drop(name)


@pytest.fixture(scope="session")
def pilot_template() -> Iterator[str]:
    """Nome de um banco migrado e com o cadastro do piloto, usado como molde."""
    name = f"mercearia_tpl_{uuid4().hex[:8]}"
    _create(name)
    try:
        _admin().migrate(name)
        _admin().seed(name)
        yield name
    finally:
        _admin().drop(name)


@pytest.fixture
def run_conninfo(pilot_template: str) -> Iterator[str]:
    """Banco novo, copiado do molde: como o de cada execução da simulação."""
    name = f"mercearia_run_{uuid4().hex[:8]}"
    _create(name, template=pilot_template)
    try:
        yield _admin().conninfo(name)
    finally:
        _admin().drop(name)


@pytest.fixture
def admin(database_conninfo: str) -> Iterator[psycopg.Connection[TupleRow]]:
    """Conexão de administrador em autocommit, para preparar e conferir dados."""
    with psycopg.connect(database_conninfo, autocommit=True) as connection:
        yield connection


@pytest.fixture
def shelf(admin: psycopg.Connection[TupleRow]) -> Shelf:
    """Par local x produto novo para o teste (veja helpers.create_shelf)."""
    return create_shelf(admin)
