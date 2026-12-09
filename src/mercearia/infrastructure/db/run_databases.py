"""Bancos próprios: cada execução da simulação roda num database novo.

O banco de laboratório (POSTGRES_DB) nunca é tocado. O banco da execução é
criado do zero, migrado com as mesmas migrações da aplicação, carregado com o
cadastro do piloto e tem o relógio da loja posto no primeiro instante da
simulação. Os testes usam as mesmas operações e copiam um molde pronto.
"""

from datetime import datetime
from pathlib import Path

import psycopg
from alembic import command
from alembic.config import Config
from psycopg import sql

from mercearia.config import PROJECT_ROOT, DatabaseSettings
from mercearia.infrastructure.seed.master_data import PILOT_FOLDER, read_master_data
from mercearia.infrastructure.seed.postgres import PostgresMasterDataSeeder

RUN_PREFIX = "mercearia_sim_"


class DatabaseAdmin:
    """Cria, migra, carrega e apaga databases no servidor do .env."""

    def __init__(self, settings: DatabaseSettings) -> None:
        self._settings = settings

    def conninfo(self, name: str) -> str:
        return self._settings.conninfo(name)

    def create(self, name: str, *, template: str | None = None) -> None:
        statement = sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name))
        if template is not None:
            statement = sql.SQL("{} TEMPLATE {}").format(
                statement, sql.Identifier(template)
            )
        self._maintenance(statement)

    def drop(self, name: str) -> None:
        self._maintenance(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(
                sql.Identifier(name)
            )
        )

    def migrate(self, name: str) -> None:
        config = Config(toml_file=str(PROJECT_ROOT / "pyproject.toml"))
        config.attributes["database"] = name
        command.upgrade(config, "head")

    def seed(self, name: str, folder: Path = PILOT_FOLDER) -> None:
        with psycopg.connect(self.conninfo(name)) as connection:
            PostgresMasterDataSeeder(connection).apply(read_master_data(folder))

    def _maintenance(self, statement: sql.Composed) -> None:
        """CREATE e DROP DATABASE não rodam em transação: autocommit."""
        with psycopg.connect(self.conninfo("postgres"), autocommit=True) as server:
            server.execute(statement)


def run_database_name(scenario_code: str, seed: int) -> str:
    """Nome fixo por cenário e semente: repetir a execução recria o mesmo banco."""
    return f"{RUN_PREFIX}{scenario_code}_{seed}"


def prepare_run_database(admin: DatabaseAdmin, name: str, starts_at: datetime) -> str:
    """Recria o banco da execução do zero e devolve a string de conexão."""
    if not name.startswith(RUN_PREFIX):
        raise ValueError(f"a simulação só recria bancos {RUN_PREFIX}*: {name}")
    admin.drop(name)
    admin.create(name)
    admin.migrate(name)
    admin.seed(name)
    conninfo = admin.conninfo(name)
    with psycopg.connect(conninfo) as connection:
        connection.execute(
            "INSERT INTO core.store_clock (current_at) VALUES (%s)", (starts_at,)
        )
    return conninfo
