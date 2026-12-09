"""Regras dos bancos de execução que não precisam de servidor."""

from datetime import UTC, datetime

import pytest
from pydantic import SecretStr

from mercearia.config import DatabaseSettings
from mercearia.infrastructure.db.run_databases import (
    DatabaseAdmin,
    prepare_run_database,
    run_database_name,
)


def test_run_database_name_comes_from_scenario_and_seed() -> None:
    assert run_database_name("normal", 42) == "mercearia_sim_normal_42"


def test_only_simulation_databases_are_recreated() -> None:
    admin = DatabaseAdmin(DatabaseSettings(password=SecretStr("nao-usada")))

    # Recusa antes de qualquer conexão: o banco de laboratório fica intocado.
    with pytest.raises(ValueError, match="mercearia_sim_"):
        prepare_run_database(admin, "mercearia", datetime(2026, 1, 5, tzinfo=UTC))
