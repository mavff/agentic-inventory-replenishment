"""Ambiente do Alembic: conecta ao PostgreSQL usando mercearia.config.

As migrações são SQL explícito (op.execute); não há modelos do SQLAlchemy,
portanto não há autogenerate nem target_metadata. O banco alvo é o de
POSTGRES_DB, a menos que se peça outro:

    alembic -x database=mercearia_test upgrade head    # linha de comando
    config.attributes["database"] = "mercearia_test"   # uso programático (testes)
"""

import logging

from alembic import context
from sqlalchemy import URL, create_engine, pool

from mercearia.config import DatabaseSettings

logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)-5.5s [%(name)s] %(message)s",
)


def _target_database(settings: DatabaseSettings) -> str:
    """Escolhe o banco: atributo programático, -x database=... ou o padrão."""
    requested: str | None = context.config.attributes.get("database")
    if requested is None:
        requested = context.get_x_argument(as_dictionary=True).get("database")
    return requested or settings.db


def _database_url(settings: DatabaseSettings, database: str) -> URL:
    """Monta a URL do SQLAlchemy campo a campo, sem concatenar a senha em texto."""
    return URL.create(
        drivername="postgresql+psycopg",
        username=settings.user,
        password=settings.password.get_secret_value(),
        host=settings.host,
        port=settings.port,
        database=database,
    )


def run_migrations_offline() -> None:
    """Gera o SQL das migrações sem conectar (alembic upgrade head --sql)."""
    context.configure(
        dialect_name="postgresql",
        literal_binds=True,
        transaction_per_migration=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Aplica as migrações no banco, cada uma na sua própria transação."""
    settings = DatabaseSettings()
    engine = create_engine(
        _database_url(settings, _target_database(settings)),
        poolclass=pool.NullPool,
    )
    try:
        with engine.connect() as connection:
            context.configure(connection=connection, transaction_per_migration=True)
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
