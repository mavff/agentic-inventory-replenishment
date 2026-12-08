"""Infraestrutura dos testes de integração: um banco novo por sessão.

Cada sessão de testes cria um database com nome aleatório, aplica todas as
migrações com o Alembic (as mesmas da aplicação) e o apaga no final. Os testes
nunca tocam o banco de desenvolvimento.
"""

from collections.abc import Iterator
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from psycopg import sql
from psycopg.rows import TupleRow

from mercearia.config import PROJECT_ROOT, DatabaseSettings
from tests.integration.helpers import Shelf, create_shelf


@pytest.fixture(scope="session")
def database_conninfo() -> Iterator[str]:
    """String de conexão de um banco de teste migrado do zero."""
    settings = DatabaseSettings()
    name = f"mercearia_test_{uuid4().hex[:8]}"
    maintenance = settings.conninfo("postgres")
    try:
        with psycopg.connect(maintenance, autocommit=True) as admin:
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    except psycopg.OperationalError as error:
        pytest.fail(
            f"PostgreSQL indisponível ({error}); suba com: docker compose up -d --wait"
        )
    try:
        config = Config(toml_file=str(PROJECT_ROOT / "pyproject.toml"))
        config.attributes["database"] = name
        command.upgrade(config, "head")
        yield settings.conninfo(name)
    finally:
        with psycopg.connect(maintenance, autocommit=True) as admin:
            admin.execute(
                sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name))
            )


@pytest.fixture
def admin(database_conninfo: str) -> Iterator[psycopg.Connection[TupleRow]]:
    """Conexão de administrador em autocommit, para preparar e conferir dados."""
    with psycopg.connect(database_conninfo, autocommit=True) as connection:
        yield connection


@pytest.fixture
def shelf(admin: psycopg.Connection[TupleRow]) -> Shelf:
    """Par local x produto novo para o teste (veja helpers.create_shelf)."""
    return create_shelf(admin)
