"""Leitura dos cenários em YAML (scenarios/dev/*.yaml).

O arquivo é um contrato de entrada: campo desconhecido é recusado, horário
precisa vir como texto ("07:00") e o resultado é um Scenario, que confere as
próprias regras ao nascer. Qualquer recusa sai como ValueError.
"""

from datetime import date, time
from decimal import Decimal
from pathlib import Path
from typing import Annotated

import yaml
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from mercearia.config import PROJECT_ROOT
from mercearia.simulation.scenario import ProductDemand, Scenario

SCENARIOS_FOLDER = PROJECT_ROOT / "scenarios" / "dev"


def _written_as_text(value: object) -> object:
    """Recusa horário que o YAML já converteu em número (7:00 vira 420)."""
    if not isinstance(value, str):
        raise ValueError('escreva o horário entre aspas, como "07:00"')
    return value


ClockTime = Annotated[time, BeforeValidator(_written_as_text)]


class _Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _ProductEntry(_Entry):
    sku: str
    mean_daily: float
    opening_qty: int


class _ScenarioEntry(_Entry):
    # O código entra no nome do banco da execução: curto e sem símbolos.
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{0,27}$")
    store_code: str
    location_code: str
    timezone: str
    starts_on: date
    horizon_days: int
    opens_at: ClockTime
    closes_at: ClockTime
    weekday_factors: tuple[float, ...]
    sync_delay_minutes: tuple[int, int]
    opening_cost_ratio: Decimal
    products: tuple[_ProductEntry, ...]

    def to_scenario(self) -> Scenario:
        fields = self.model_dump(exclude={"products"})
        products = tuple(ProductDemand(**p.model_dump()) for p in self.products)
        return Scenario(**fields, products=products)


def scenario_path(name: str) -> Path:
    """Caminho do cenário de desenvolvimento pelo nome (normal -> normal.yaml)."""
    return SCENARIOS_FOLDER / f"{name}.yaml"


def load_scenario(path: Path) -> Scenario:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    return _ScenarioEntry.model_validate(raw).to_scenario()
