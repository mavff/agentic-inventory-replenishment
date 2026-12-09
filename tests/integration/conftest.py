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
from alembic import command
from alembic.config import Config
from psycopg import sql
from psycopg.rows import TupleRow

from mercearia.config import PROJECT_ROOT, DatabaseSettings
from mercearia.infrastructure.seed.master_data import PILOT_FOLDER, read_master_data
from mercearia.infrastructure.seed.postgres import PostgresMasterDataSeeder
from tests.integration.helpers import Shelf, create_shelf


@cache
def _settings() -> DatabaseSettings:
    return DatabaseSettings()


def _maintenance(statement: sql.Composed) -> None:
    try:
        with psycopg.connect(
            _settings().conninfo("postgres"), autocommit=True
        ) as admin:
            admin.execute(statement)
    except psycopg.OperationalError as error:
        pytest.fail(
            f"PostgreSQL indisponível ({error}); suba com: docker compose up -d --wait"
        )


def _create(name: str, *, template: str | None = None) -> None:
    statement = sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name))
    if template is not None:
        statement = sql.SQL("{} TEMPLATE {}").format(
            statement, sql.Identifier(template)
        )
    _maintenance(statement)


def _drop(name: str) -> None:
    _maintenance(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


def _migrate(name: str) -> None:
    config = Config(toml_file=str(PROJECT_ROOT / "pyproject.toml"))
    config.attributes["database"] = name
    command.upgrade(config, "head")


@pytest.fixture(scope="session")
def database_conninfo() -> Iterator[str]:
    """String de conexão de um banco de teste migrado do zero."""
    name = f"mercearia_test_{uuid4().hex[:8]}"
    _create(name)
    try:
        _migrate(name)
        yield _settings().conninfo(name)
    finally:
        _drop(name)


@pytest.fixture(scope="session")
def pilot_template() -> Iterator[str]:
    """Nome de um banco migrado e com o cadastro do piloto, usado como molde."""
    name = f"mercearia_tpl_{uuid4().hex[:8]}"
    _create(name)
    try:
        _migrate(name)
        with psycopg.connect(_settings().conninfo(name)) as connection:
            PostgresMasterDataSeeder(connection).apply(read_master_data(PILOT_FOLDER))
        yield name
    finally:
        _drop(name)


@pytest.fixture
def run_conninfo(pilot_template: str) -> Iterator[str]:
    """Banco novo, copiado do molde: como o de cada execução da simulação."""
    name = f"mercearia_run_{uuid4().hex[:8]}"
    _create(name, template=pilot_template)
    try:
        yield _settings().conninfo(name)
    finally:
        _drop(name)


@pytest.fixture
def admin(database_conninfo: str) -> Iterator[psycopg.Connection[TupleRow]]:
    """Conexão de administrador em autocommit, para preparar e conferir dados."""
    with psycopg.connect(database_conninfo, autocommit=True) as connection:
        yield connection


@pytest.fixture
def shelf(admin: psycopg.Connection[TupleRow]) -> Shelf:
    """Par local x produto novo para o teste (veja helpers.create_shelf)."""
    return create_shelf(admin)
