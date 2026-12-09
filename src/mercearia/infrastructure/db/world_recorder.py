"""Grava a verdade do mundo no schema sim (papel merc_simulator).

Cada método é uma transação. Não há reenvio idempotente: cada execução tem um
banco próprio, e uma execução que falhe recomeça num banco novo (S6).
"""

from collections.abc import Mapping, Sequence
from datetime import datetime

from psycopg.types.json import Jsonb

from mercearia.infrastructure.db.unit_of_work import DatabaseRole, UnitOfWork
from mercearia.shared.types import SaleId
from mercearia.simulation.ports import (
    DemandEventId,
    DemandOutcome,
    RunRecord,
    StoreLayout,
)

_INSERT_RUN = """
    INSERT INTO sim.run (
        scenario_code, seed, variant, starts_at, horizon_days, config
    )
    VALUES (%s, %s, %s, %s, %s, %s)
"""

_INSERT_OPENING = """
    INSERT INTO sim.physical_movements (
        location_id, product_id, kind, qty_delta, occurred_at
    )
    VALUES (%s, %s, 'OPENING', %s, %s)
"""

_INSERT_DEMAND = """
    INSERT INTO sim.demand_events (
        location_id, product_id, occurred_at, requested_qty, fulfilled_qty,
        planned_recorded_at
    )
    VALUES (%s, %s, %s, %s, %s, %s)
    RETURNING id
"""

_INSERT_DEMAND_MOVEMENT = """
    INSERT INTO sim.physical_movements (
        location_id, product_id, kind, qty_delta, occurred_at, demand_event_id
    )
    VALUES (%s, %s, 'DEMAND', %s, %s, %s)
"""

_LINK_SALE = "UPDATE sim.demand_events SET sale_id = %s WHERE id = %s"


class PostgresWorldRecorder:
    def __init__(self, conninfo: str, layout: StoreLayout) -> None:
        self._conninfo = conninfo
        self._layout = layout

    def start_run(self, run: RunRecord) -> None:
        with self._unit() as uow:
            uow.connection.execute(
                _INSERT_RUN,
                (
                    run.scenario_code,
                    run.seed,
                    run.variant,
                    run.starts_at,
                    run.horizon_days,
                    Jsonb(dict(run.config)),
                ),
            )
            uow.commit()

    def open_stock(self, opening: Mapping[str, int], at: datetime) -> None:
        with self._unit() as uow:
            for sku, qty in opening.items():
                uow.connection.execute(
                    _INSERT_OPENING,
                    (self._layout.location_id, self._layout.product_ids[sku], qty, at),
                )
            uow.commit()

    def record_demand(self, outcomes: Sequence[DemandOutcome]) -> list[DemandEventId]:
        """Grava cada procura e, se algo foi levado, a saída física dela."""
        location_id = self._layout.location_id
        demand_ids: list[DemandEventId] = []
        with self._unit() as uow:
            connection = uow.connection
            for outcome in outcomes:
                customer = outcome.customer
                product_id = self._layout.product_ids[customer.sku]
                row = connection.execute(
                    _INSERT_DEMAND,
                    (
                        location_id,
                        product_id,
                        customer.arrives_at,
                        customer.qty,
                        outcome.fulfilled_qty,
                        outcome.planned_recorded_at,
                    ),
                ).fetchone()
                if row is None:
                    raise LookupError("a procura gravada não devolveu o id")
                demand_id = DemandEventId(row[0])
                if outcome.fulfilled_qty:
                    connection.execute(
                        _INSERT_DEMAND_MOVEMENT,
                        (
                            location_id,
                            product_id,
                            -outcome.fulfilled_qty,
                            customer.arrives_at,
                            demand_id,
                        ),
                    )
                demand_ids.append(demand_id)
            uow.commit()
        return demand_ids

    def link_sales(self, links: Mapping[DemandEventId, SaleId]) -> None:
        """Liga cada procura ao cupom que a loja registrou (uma vez só)."""
        with self._unit() as uow:
            for demand_id, sale_id in links.items():
                cursor = uow.connection.execute(_LINK_SALE, (sale_id, demand_id))
                if cursor.rowcount != 1:
                    raise LookupError(f"procura {demand_id} não existe")
            uow.commit()

    def _unit(self) -> UnitOfWork:
        return UnitOfWork(self._conninfo, DatabaseRole.SIMULATOR)
