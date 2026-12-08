"""Carrega o cadastro mestre no banco.

Uso: uv run python -m mercearia.infrastructure.seed [pasta]

Sem pasta, usa data/seed/pilot. O banco é o do .env (POSTGRES_DB, padrão
mercearia), já migrado com `uv run alembic upgrade head`.
"""

import sys
from collections.abc import Sequence
from pathlib import Path

import psycopg
from pydantic import ValidationError

from mercearia.config import DatabaseSettings
from mercearia.infrastructure.seed.master_data import PILOT_FOLDER, read_master_data
from mercearia.infrastructure.seed.postgres import (
    PostgresMasterDataSeeder,
    SeedConflict,
)


def main(argv: Sequence[str]) -> int:
    folder = Path(argv[0]) if argv else PILOT_FOLDER
    try:
        data = read_master_data(folder)
        with psycopg.connect(DatabaseSettings().conninfo()) as connection:
            report = PostgresMasterDataSeeder(connection).apply(data)
    except (FileNotFoundError, ValidationError, SeedConflict) as error:
        print(f"carga recusada: {error}", file=sys.stderr)
        return 1
    print("\n".join(report.lines()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
