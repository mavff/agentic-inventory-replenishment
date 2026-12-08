"""Teste de fumaça: confirma que o pacote é importado da pasta src/."""

from pathlib import Path

import mercearia


def test_package_is_imported_from_src_layout() -> None:
    package_dir = Path(mercearia.__file__).parent

    assert package_dir.name == "mercearia"
    assert package_dir.parent.name == "src"
