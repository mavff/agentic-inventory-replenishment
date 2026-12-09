"""Linha de comando: uv run mercearia sim run --scenario normal --seed 42.

Este módulo só monta as peças e mostra o resultado: lê o cenário, prepara o
banco próprio da execução, liga o motor aos adaptadores PostgreSQL e imprime o
relatório. Nenhuma regra mora aqui.
"""

import logging
from dataclasses import replace
from decimal import Decimal
from typing import Annotated, NoReturn

import psycopg
import typer
from rich.console import Console
from rich.table import Table

from mercearia.config import DatabaseSettings
from mercearia.infrastructure.db.inventory_transaction import (
    postgres_inventory_transactions,
)
from mercearia.infrastructure.db.run_databases import (
    DatabaseAdmin,
    prepare_run_database,
    run_database_name,
)
from mercearia.infrastructure.db.store_catalog import PostgresStoreCatalog
from mercearia.infrastructure.db.store_clock import PostgresStoreClock
from mercearia.infrastructure.db.world_recorder import PostgresWorldRecorder
from mercearia.infrastructure.scenario_file import load_scenario, scenario_path
from mercearia.inventory.service import InventoryService
from mercearia.simulation.engine import SimulationEngine, SimulationReport

app = typer.Typer(
    help="Mercearia autônoma: simulação e avaliação.", no_args_is_help=True
)
sim = typer.Typer(help="Simulação do mundo da loja.", no_args_is_help=True)
app.add_typer(sim, name="sim")
console = Console()


@sim.command("run")
def run(
    scenario: Annotated[str, typer.Option(help="Nome em scenarios/dev.")] = "normal",
    seed: Annotated[int, typer.Option(min=0, help="Semente dos sorteios.")] = 42,
    days: Annotated[
        int | None, typer.Option(min=1, help="Troca o horizonte do cenário.")
    ] = None,
) -> None:
    """Roda um cenário num banco próprio e mostra o que aconteceu por produto."""
    # As migrações registram cada passo em INFO; aqui só avisos e erros.
    logging.basicConfig(level=logging.WARNING)
    path = scenario_path(scenario)
    try:
        chosen = load_scenario(path)
        if days is not None:
            chosen = replace(chosen, horizon_days=days)
        database = run_database_name(chosen.code, seed)
        conninfo = prepare_run_database(
            DatabaseAdmin(DatabaseSettings()), database, chosen.starts_at
        )
        report = _engine(conninfo).run(chosen, seed)
    except FileNotFoundError:
        _fail(f"cenário não encontrado: {path}")
    except psycopg.OperationalError as error:
        _fail(
            f"PostgreSQL indisponível ({error}); suba com: docker compose up -d --wait"
        )
    except (ValueError, LookupError) as error:
        _fail(f"cenário recusado: {error}")
    _show(report, database)


def _engine(conninfo: str) -> SimulationEngine:
    return SimulationEngine(
        PostgresStoreCatalog(conninfo),
        lambda layout: PostgresWorldRecorder(conninfo, layout),
        PostgresStoreClock(conninfo),
        InventoryService(postgres_inventory_transactions(conninfo)),
    )


def _show(report: SimulationReport, database: str) -> None:
    table = Table(
        title=f"Cenário {report.scenario_code} · semente {report.seed} · "
        f"{report.horizon_days} dias"
    )
    table.add_column("Produto")
    for header in ("Inicial", "Procura", "Vendido", "Perdido", "Atendida"):
        table.add_column(header, justify="right")
    table.add_column("R$ perdido", justify="right")
    table.add_column("Final", justify="right")
    for p in report.products:
        table.add_row(
            p.sku,
            str(p.opening_qty),
            str(p.demand_qty),
            str(p.served_qty),
            str(p.lost_qty),
            f"{p.fill_rate:.0%}",
            _money(p.lost_revenue),
            str(p.closing_qty),
        )
    console.print(table)
    demand = sum(p.demand_qty for p in report.products)
    served = sum(p.served_qty for p in report.products)
    console.print(
        f"Procura total: {demand} · vendido: {served} · "
        f"faturamento perdido: R$ {_money(report.lost_revenue)}"
    )
    console.print(f"Hash dos eventos: {report.events_hash}")
    console.print(f"Banco da execução: {database}")


def _money(value: Decimal) -> str:
    """1234.5 -> 1.234,50 (formato brasileiro)."""
    return f"{value:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def _fail(message: str) -> NoReturn:
    # Sem markup: mensagens de validação trazem colchetes, como [type=...].
    console.print(message, style="red", markup=False)
    raise typer.Exit(code=1)
