"""Carga do cadastro no PostgreSQL: idempotência e atomicidade."""

from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import TupleRow

from mercearia.infrastructure.seed.__main__ import main
from mercearia.infrastructure.seed.master_data import (
    PILOT_FOLDER,
    MasterData,
    read_master_data,
)
from mercearia.infrastructure.seed.postgres import (
    PostgresMasterDataSeeder,
    SeedConflict,
)
from tests.samples import master_data_rows

pytestmark = pytest.mark.integration

Admin = psycopg.Connection[TupleRow]


def new_tag() -> str:
    return uuid4().hex[:8].upper()


def test_pilot_seed_can_run_twice(admin: Admin) -> None:
    seeder = PostgresMasterDataSeeder(admin)
    pilot = read_master_data(PILOT_FOLDER)

    seeder.apply(pilot)
    second = seeder.apply(pilot)

    assert sum(second.created.values()) == 0
    assert second.unchanged["products"] == 38
    assert second.unchanged["store_policies"] == 1
    beta_items = admin.execute(
        "SELECT count(*) FROM core.supplier_products sp"
        " JOIN core.suppliers s ON s.id = sp.supplier_id WHERE s.code = 'FOR-BETA'"
    ).fetchone()
    assert beta_items == (23,)


def test_changed_row_undoes_the_whole_load(admin: Admin) -> None:
    tag = new_tag()
    PostgresMasterDataSeeder(admin).apply(
        MasterData.model_validate(master_data_rows(tag))
    )
    changed = master_data_rows(tag)
    changed["categories"].append({"code": f"NOVA-{tag}", "name": "Nova"})
    changed["supplier_terms"][0]["freight_amount"] = "25.00"

    with pytest.raises(SeedConflict, match="freight_amount"):
        PostgresMasterDataSeeder(admin).apply(MasterData.model_validate(changed))

    created = admin.execute(
        "SELECT count(*) FROM core.categories WHERE code = %s", (f"NOVA-{tag}",)
    ).fetchone()
    assert created == (0,)


def test_row_colliding_on_another_unique_key_is_a_conflict(admin: Admin) -> None:
    tag = new_tag()
    PostgresMasterDataSeeder(admin).apply(
        MasterData.model_validate(master_data_rows(tag))
    )
    renamed = master_data_rows(tag)
    renamed["supplier_products"][0]["supplier_sku"] = f"OUTRO-{tag}"

    with pytest.raises(SeedConflict, match="colide com outro registro único"):
        PostgresMasterDataSeeder(admin).apply(MasterData.model_validate(renamed))


def test_command_loads_the_pilot_and_refuses_a_missing_folder(
    database_conninfo: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    monkeypatch.setenv(
        "POSTGRES_DB", str(conninfo_to_dict(database_conninfo)["dbname"])
    )

    assert main([]) == 0
    assert "products: " in capsys.readouterr().out
    assert main([str(tmp_path / "nao-existe")]) == 1
    assert "carga recusada" in capsys.readouterr().err
