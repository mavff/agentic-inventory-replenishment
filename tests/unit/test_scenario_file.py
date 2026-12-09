"""Testes da leitura dos cenários em YAML (sem banco)."""

from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from mercearia.infrastructure.scenario_file import load_scenario, scenario_path
from mercearia.infrastructure.seed.master_data import PILOT_FOLDER, read_master_data

NORMAL = scenario_path("normal")


def write_variant(folder: Path, **changes: object) -> Path:
    data = yaml.safe_load(NORMAL.read_text(encoding="utf-8"))
    data.update(changes)
    path = folder / "variante.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    return path


def test_normal_scenario_covers_the_whole_pilot_catalog() -> None:
    scenario = load_scenario(NORMAL)

    catalog = {product.sku for product in read_master_data(PILOT_FOLDER).products}
    assert {product.sku for product in scenario.products} == catalog
    assert sum(product.opening_qty for product in scenario.products) == 500
    weekdays, weekend = scenario.weekday_factors[:5], scenario.weekday_factors[5:]
    assert min(weekend) > max(weekdays)
    assert scenario.opening_cost_ratio == Decimal("0.65")


def test_unknown_field_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="extra"):
        load_scenario(write_variant(tmp_path, seed=42))


def test_time_written_without_quotes_is_refused(tmp_path: Path) -> None:
    path = write_variant(tmp_path)
    path.write_text(
        path.read_text(encoding="utf-8").replace("opens_at: 07:00", "opens_at: 7:00"),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="aspas"):
        load_scenario(path)


def test_domain_rules_still_apply(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="horizonte"):
        load_scenario(write_variant(tmp_path, horizon_days=0))


def test_code_must_fit_a_database_name(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="code"):
        load_scenario(write_variant(tmp_path, code="Normal Grande!"))
