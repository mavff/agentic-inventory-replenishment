"""Testes da linha de comando que não precisam do banco."""

from typer.testing import CliRunner

from mercearia.interfaces.cli import app

runner = CliRunner()


def test_sim_run_is_listed_in_the_help() -> None:
    result = runner.invoke(app, ["sim", "--help"])

    assert result.exit_code == 0
    assert "run" in result.output


def test_unknown_scenario_fails_with_a_clear_message() -> None:
    result = runner.invoke(app, ["sim", "run", "--scenario", "inexistente"])

    assert result.exit_code == 1
    assert "cenário não encontrado" in result.output


def test_negative_seed_is_refused() -> None:
    result = runner.invoke(app, ["sim", "run", "--seed", "-1"])

    assert result.exit_code != 0
