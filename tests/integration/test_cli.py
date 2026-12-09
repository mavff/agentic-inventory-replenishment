"""sim run de ponta a ponta: mesma semente, mesmo relatório (incremento 2)."""

from collections.abc import Iterator

import psycopg
import pytest
from typer.testing import CliRunner

from mercearia.config import DatabaseSettings
from mercearia.infrastructure.db.run_databases import DatabaseAdmin, run_database_name
from mercearia.interfaces.cli import app

pytestmark = pytest.mark.integration

SEED = 990_001  # semente própria do teste: não colide com execuções manuais


@pytest.fixture
def run_database() -> Iterator[str]:
    name = run_database_name("normal", SEED)
    yield name
    DatabaseAdmin(DatabaseSettings()).drop(name)


def test_same_seed_reproduces_the_same_report(run_database: str) -> None:
    runner = CliRunner()
    arguments = [
        "sim",
        "run",
        "--scenario",
        "normal",
        "--seed",
        str(SEED),
        "--days",
        "3",
    ]

    first = runner.invoke(app, arguments)
    second = runner.invoke(app, arguments)

    assert first.exit_code == 0, first.output
    assert first.output == second.output
    assert "Hash dos eventos" in first.output
    assert run_database in first.output
    conninfo = DatabaseSettings().conninfo(run_database)
    with psycopg.connect(conninfo) as connection:
        row = connection.execute(
            "SELECT scenario_code, seed, horizon_days FROM sim.run"
        )
        assert row.fetchone() == ("normal", SEED, 3)
