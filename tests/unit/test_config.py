"""Testes da configuração de acesso ao banco."""

from psycopg.conninfo import conninfo_to_dict

from mercearia.config import DatabaseSettings


def test_password_does_not_leak_in_repr() -> None:
    settings = DatabaseSettings(_env_file=None, password="segredo-de-teste")

    assert "segredo-de-teste" not in repr(settings)
    assert "segredo-de-teste" not in str(settings)


def test_conninfo_uses_configured_database_by_default() -> None:
    settings = DatabaseSettings(_env_file=None, password="x", db="mercearia")

    assert conninfo_to_dict(settings.conninfo())["dbname"] == "mercearia"


def test_conninfo_can_target_another_database() -> None:
    settings = DatabaseSettings(_env_file=None, password="x")

    info = conninfo_to_dict(settings.conninfo("mercearia_test"))

    assert info["dbname"] == "mercearia_test"


def test_conninfo_escapes_special_characters_in_password() -> None:
    settings = DatabaseSettings(_env_file=None, password="p@ss word'=")

    assert conninfo_to_dict(settings.conninfo())["password"] == "p@ss word'="
