"""Simulação mínima: execução, procura, movimentos e estoque físico.

Cria a verdade do mundo no schema `sim`: a procura de cada cliente, o que foi
atendido ou perdido, e o estoque físico, que nunca fica negativo (S2). Só o
simulador escreve aqui, o avaliador lê, e os agentes nem enxergam o schema (S1).
Avarias ocultas e contagens entram no incremento que as usar.

Modelo: docs/database/20-simulation.md (seções 3 e 4).
Revisão: 0004
Anterior: 0003
"""

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | None = None
depends_on: str | None = None

TABLES = (
    """
    CREATE TABLE sim.run (
        id            smallint    PRIMARY KEY DEFAULT 1 CHECK (id = 1),
        scenario_code text        NOT NULL,
        seed          bigint      NOT NULL CHECK (seed >= 0),
        variant       text        NOT NULL,
        starts_at     timestamptz NOT NULL,
        horizon_days  integer     NOT NULL CHECK (horizon_days > 0),
        config        jsonb       NOT NULL,
        created_at    timestamptz NOT NULL DEFAULT now()
    )
    """,
    "COMMENT ON TABLE sim.run IS 'A execução deste banco: cenário, semente, variante'",
    """
    CREATE TABLE sim.demand_events (
        id                  bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        location_id         bigint      NOT NULL REFERENCES core.locations (id),
        product_id          bigint      NOT NULL REFERENCES core.products (id),
        occurred_at         timestamptz NOT NULL,
        requested_qty       integer     NOT NULL CHECK (requested_qty > 0),
        fulfilled_qty       integer     NOT NULL,
        lost_qty            integer     NOT NULL
                            GENERATED ALWAYS AS (requested_qty - fulfilled_qty) STORED,
        planned_recorded_at timestamptz,
        sale_id             bigint      UNIQUE REFERENCES core.sales (id),
        CONSTRAINT demand_events_fulfilled_check
            CHECK (fulfilled_qty BETWEEN 0 AND requested_qty),
        CONSTRAINT demand_events_recording_check CHECK (
            (fulfilled_qty = 0) = (planned_recorded_at IS NULL)
            AND planned_recorded_at >= occurred_at
        ),
        CONSTRAINT demand_events_sale_check
            CHECK (sale_id IS NULL OR fulfilled_qty > 0)
    )
    """,
    "COMMENT ON TABLE sim.demand_events IS 'Procura real: atendida ou perdida'",
    """
    CREATE TABLE sim.physical_movements (
        id              bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        location_id     bigint      NOT NULL REFERENCES core.locations (id),
        product_id      bigint      NOT NULL REFERENCES core.products (id),
        kind            text        NOT NULL,
        qty_delta       integer     NOT NULL,
        occurred_at     timestamptz NOT NULL,
        demand_event_id bigint      UNIQUE REFERENCES sim.demand_events (id),
        CONSTRAINT physical_movements_source_check CHECK (
               (kind = 'OPENING' AND qty_delta >= 0 AND demand_event_id IS NULL)
            OR (kind = 'DEMAND' AND qty_delta < 0 AND demand_event_id IS NOT NULL)
        )
    )
    """,
    "COMMENT ON TABLE sim.physical_movements IS 'Histórico físico; só INSERT'",
    """
    CREATE TABLE sim.physical_stock (
        location_id      bigint  NOT NULL REFERENCES core.locations (id),
        product_id       bigint  NOT NULL REFERENCES core.products (id),
        qty              integer NOT NULL CHECK (qty >= 0),
        last_movement_id bigint  NOT NULL REFERENCES sim.physical_movements (id),
        PRIMARY KEY (location_id, product_id)
    )
    """,
    "COMMENT ON TABLE sim.physical_stock IS 'Estoque físico derivado por trigger'",
)

# As duas primeiras rodam como donas das tabelas: travam e atualizam o estoque
# físico, que o simulador só pode ler.
FUNCTIONS = (
    """
    CREATE FUNCTION sim.check_physical_source() RETURNS trigger
    LANGUAGE plpgsql
    SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $$
    DECLARE
        has_stock boolean;
        demand    record;
    BEGIN
        -- Trava o estoque físico do par até o fim da transação, como no ledger.
        PERFORM 1
          FROM sim.physical_stock
         WHERE location_id = NEW.location_id AND product_id = NEW.product_id
           FOR UPDATE;
        has_stock := FOUND;

        IF NEW.kind = 'OPENING' THEN
            RETURN NEW;
        END IF;

        IF NOT has_stock THEN
            RAISE EXCEPTION 'produto % no local % sem estoque físico inicial',
                NEW.product_id, NEW.location_id
                USING ERRCODE = 'check_violation';
        END IF;

        SELECT d.location_id, d.product_id, d.fulfilled_qty, d.occurred_at
          INTO demand
          FROM sim.demand_events AS d
         WHERE d.id = NEW.demand_event_id;
        IF demand.location_id IS DISTINCT FROM NEW.location_id
           OR demand.product_id IS DISTINCT FROM NEW.product_id
           OR demand.fulfilled_qty IS DISTINCT FROM -NEW.qty_delta
           OR demand.occurred_at IS DISTINCT FROM NEW.occurred_at THEN
            RAISE EXCEPTION 'movimento físico não confere com a procura %',
                NEW.demand_event_id
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END;
    $$
    """,
    """
    CREATE FUNCTION sim.apply_physical_movement() RETURNS trigger
    LANGUAGE plpgsql
    SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $$
    BEGIN
        -- Sem ON CONFLICT: ele conferiria o CHECK (qty >= 0) na linha proposta
        -- para inserção, com a quantidade negativa, antes de achar o conflito.
        -- A abertura é única por par, e as saídas exigem o estoque inicial.
        IF NEW.kind = 'OPENING' THEN
            INSERT INTO sim.physical_stock (
                location_id, product_id, qty, last_movement_id
            )
            VALUES (NEW.location_id, NEW.product_id, NEW.qty_delta, NEW.id);
        ELSE
            -- Estoque negativo é recusado pelo CHECK (qty >= 0) da tabela (S2).
            UPDATE sim.physical_stock
               SET qty = qty + NEW.qty_delta, last_movement_id = NEW.id
             WHERE location_id = NEW.location_id AND product_id = NEW.product_id;
        END IF;
        RETURN NULL;
    END;
    $$
    """,
    """
    CREATE FUNCTION sim.link_demand_to_sale_once() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        -- Só o vínculo com o cupom pode ser preenchido, e uma única vez (DB13).
        IF OLD.sale_id IS NOT NULL
           OR ROW(NEW.id, NEW.location_id, NEW.product_id, NEW.occurred_at,
                  NEW.requested_qty, NEW.fulfilled_qty, NEW.planned_recorded_at)
              IS DISTINCT FROM
              ROW(OLD.id, OLD.location_id, OLD.product_id, OLD.occurred_at,
                  OLD.requested_qty, OLD.fulfilled_qty, OLD.planned_recorded_at)
        THEN
            RAISE EXCEPTION 'procura %: só o cupom pode ser vinculado, uma vez', OLD.id
                USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN NEW;
    END;
    $$
    """,
)

TRIGGERS = (
    """
    CREATE TRIGGER check_physical_source BEFORE INSERT ON sim.physical_movements
        FOR EACH ROW EXECUTE FUNCTION sim.check_physical_source()
    """,
    """
    CREATE TRIGGER apply_physical_movement AFTER INSERT ON sim.physical_movements
        FOR EACH ROW EXECUTE FUNCTION sim.apply_physical_movement()
    """,
    """
    CREATE TRIGGER link_demand_to_sale_once BEFORE UPDATE ON sim.demand_events
        FOR EACH ROW EXECUTE FUNCTION sim.link_demand_to_sale_once()
    """,
    # Procura atendida sem movimento físico é recusada no COMMIT.
    """
    CREATE CONSTRAINT TRIGGER demand_requires_movement
        AFTER INSERT ON sim.demand_events
        DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
        WHEN (NEW.fulfilled_qty > 0)
        EXECUTE FUNCTION core.require_reference(
            'sim.physical_movements', 'demand_event_id'
        )
    """,
)

INDEXES = (
    """
    CREATE UNIQUE INDEX physical_movements_one_opening_idx
        ON sim.physical_movements (location_id, product_id) WHERE kind = 'OPENING'
    """,
    """
    CREATE INDEX demand_events_product_time_idx
        ON sim.demand_events (product_id, occurred_at)
    """,
    """
    CREATE INDEX demand_events_pending_sync_idx
        ON sim.demand_events (planned_recorded_at)
     WHERE sale_id IS NULL AND fulfilled_qty > 0
    """,
)

# O avaliador já lê o schema sim pelos privilégios padrão da migração 0003.
GRANTS = (
    """
    GRANT SELECT, INSERT ON sim.run, sim.demand_events, sim.physical_movements
       TO merc_simulator
    """,
    "GRANT SELECT ON sim.physical_stock TO merc_simulator",
    "GRANT UPDATE (sale_id) ON sim.demand_events TO merc_simulator",
)

DOWNGRADE = (
    "DROP TABLE sim.physical_stock",
    "DROP TABLE sim.physical_movements",
    "DROP TABLE sim.demand_events",
    "DROP TABLE sim.run",
    "DROP FUNCTION sim.link_demand_to_sale_once()",
    "DROP FUNCTION sim.apply_physical_movement()",
    "DROP FUNCTION sim.check_physical_source()",
)


def _forbid(table: str, *, update: bool) -> tuple[str, ...]:
    """Triggers que recusam DELETE e TRUNCATE (e UPDATE, se pedido) (DB4).

    `table` vem sempre de uma constante desta migração, nunca de entrada externa.
    """
    events = "UPDATE OR DELETE" if update else "DELETE"
    return (
        f"""
        CREATE TRIGGER forbid_mutation BEFORE {events} ON {table}
            FOR EACH ROW EXECUTE FUNCTION core.forbid_mutation()
        """,
        f"""
        CREATE TRIGGER forbid_truncate BEFORE TRUNCATE ON {table}
            FOR EACH STATEMENT EXECUTE FUNCTION core.forbid_mutation()
        """,
    )


# Na procura, o UPDATE fica a cargo de link_demand_to_sale_once.
PROTECTIONS = (
    *_forbid("sim.run", update=True),
    *_forbid("sim.physical_movements", update=True),
    *_forbid("sim.demand_events", update=False),
)


def upgrade() -> None:
    for statement in (*TABLES, *FUNCTIONS, *TRIGGERS, *INDEXES, *PROTECTIONS):
        op.execute(statement)
    for statement in GRANTS:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
