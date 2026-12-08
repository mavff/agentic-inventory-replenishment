"""Vendas, contagens, ajustes, ledger de estoque e saldo.

Cria os fatos que mudam o estoque (cupons e itens, contagens, ajustes), o
livro-razão bitemporal e a projeção de saldo com custo médio ponderado. As
regras que cruzam tabelas ficam em triggers.

Modelo: docs/database/10-store-inventory.md (seções 3.2 a 3.6).
Revisão: 0002
Anterior: 0001
"""

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | None = None
depends_on: str | None = None

TABLES = (
    """
    CREATE TABLE core.sales (
        id           bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        location_id  bigint      NOT NULL REFERENCES core.locations (id),
        external_ref text        NOT NULL UNIQUE,
        channel      text        NOT NULL CHECK (channel IN ('SIMULATED', 'CHECKOUT')),
        occurred_at  timestamptz NOT NULL,
        recorded_at  timestamptz NOT NULL,
        CHECK (recorded_at >= occurred_at)
    )
    """,
    "COMMENT ON TABLE core.sales IS 'Cupons de venda confirmados'",
    """
    CREATE TABLE core.sale_lines (
        id         bigint        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        sale_id    bigint        NOT NULL REFERENCES core.sales (id),
        line_no    integer       NOT NULL CHECK (line_no >= 1),
        product_id bigint        NOT NULL REFERENCES core.products (id),
        qty        integer       NOT NULL CHECK (qty > 0),
        unit_price numeric(12,2) NOT NULL CHECK (unit_price >= 0),
        UNIQUE (sale_id, line_no)
    )
    """,
    "COMMENT ON TABLE core.sale_lines IS 'Itens do cupom, com o preço cobrado'",
    """
    CREATE TABLE core.physical_counts (
        id           bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        location_id  bigint      NOT NULL REFERENCES core.locations (id),
        product_id   bigint      NOT NULL REFERENCES core.products (id),
        counted_qty  integer     NOT NULL CHECK (counted_qty >= 0),
        counted_by   text        NOT NULL,
        external_ref text        NOT NULL UNIQUE,
        occurred_at  timestamptz NOT NULL,
        recorded_at  timestamptz NOT NULL,
        CHECK (recorded_at >= occurred_at)
    )
    """,
    "COMMENT ON TABLE core.physical_counts IS 'Contagens físicas: observações'",
    """
    CREATE TABLE core.stock_adjustments (
        id                bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        reason            text   NOT NULL,
        physical_count_id bigint REFERENCES core.physical_counts (id),
        note              text,
        authorized_by     text   NOT NULL,
        CONSTRAINT stock_adjustments_reason_check CHECK (
            reason IN ('DAMAGE', 'EXPIRY', 'LOSS', 'FOUND', 'COUNT_DIFFERENCE')
        ),
        CONSTRAINT stock_adjustments_count_check CHECK (
            reason <> 'COUNT_DIFFERENCE' OR physical_count_id IS NOT NULL
        )
    )
    """,
    "COMMENT ON TABLE core.stock_adjustments IS 'Motivo e evidência de cada ajuste'",
    """
    CREATE TABLE core.stock_movements (
        id                   bigint        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        location_id          bigint        NOT NULL REFERENCES core.locations (id),
        product_id           bigint        NOT NULL REFERENCES core.products (id),
        kind                 text          NOT NULL,
        qty_delta            integer       NOT NULL,
        unit_cost            numeric(12,4) NOT NULL CHECK (unit_cost >= 0),
        occurred_at          timestamptz   NOT NULL,
        recorded_at          timestamptz   NOT NULL,
        idempotency_key      text          NOT NULL UNIQUE,
        sale_line_id         bigint        REFERENCES core.sale_lines (id),
        adjustment_id        bigint        REFERENCES core.stock_adjustments (id),
        corrects_movement_id bigint        REFERENCES core.stock_movements (id),
        UNIQUE (sale_line_id),
        UNIQUE (adjustment_id),
        CHECK (recorded_at >= occurred_at),
        CONSTRAINT stock_movements_source_check CHECK (
               (kind = 'OPENING' AND qty_delta >= 0
                AND sale_line_id IS NULL AND adjustment_id IS NULL
                AND corrects_movement_id IS NULL)
            OR (kind = 'SALE' AND qty_delta < 0
                AND sale_line_id IS NOT NULL AND adjustment_id IS NULL
                AND corrects_movement_id IS NULL)
            OR (kind = 'ADJUSTMENT' AND qty_delta <> 0
                AND adjustment_id IS NOT NULL AND sale_line_id IS NULL
                AND corrects_movement_id IS NULL)
            OR (kind = 'CORRECTION' AND qty_delta <> 0
                AND corrects_movement_id IS NOT NULL AND sale_line_id IS NULL
                AND adjustment_id IS NULL)
        )
    )
    """,
    "COMMENT ON TABLE core.stock_movements IS 'Livro-razão de estoque; só INSERT'",
    """
    CREATE TABLE core.stock_balances (
        location_id      bigint        NOT NULL REFERENCES core.locations (id),
        product_id       bigint        NOT NULL REFERENCES core.products (id),
        on_hand_qty      integer       NOT NULL,
        avg_unit_cost    numeric(12,4) NOT NULL CHECK (avg_unit_cost >= 0),
        last_movement_id bigint        NOT NULL REFERENCES core.stock_movements (id),
        PRIMARY KEY (location_id, product_id)
    )
    """,
    "COMMENT ON TABLE core.stock_balances IS 'Saldo derivado do ledger por trigger'",
)

FUNCTIONS = (
    """
    CREATE FUNCTION core.require_available_record() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        IF NEW.recorded_at > core.store_now() THEN
            RAISE EXCEPTION 'registro em %.% ainda indisponível: % > agora (%)',
                TG_TABLE_SCHEMA, TG_TABLE_NAME, NEW.recorded_at, core.store_now()
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END;
    $$
    """,
    """
    CREATE FUNCTION core.require_reference() RETURNS trigger
    LANGUAGE plpgsql AS $$
    DECLARE
        has_reference boolean;
    BEGIN
        -- TG_ARGV[0]: tabela que deve apontar para a linha nova (constante da DDL)
        -- TG_ARGV[1]: coluna dessa tabela que guarda a referência
        EXECUTE format(
            'SELECT EXISTS (SELECT 1 FROM %s WHERE %I = $1)', TG_ARGV[0], TG_ARGV[1]
        ) INTO has_reference USING NEW.id;
        IF NOT has_reference THEN
            RAISE EXCEPTION '%.% % sem registro correspondente em %.%',
                TG_TABLE_SCHEMA, TG_TABLE_NAME, NEW.id, TG_ARGV[0], TG_ARGV[1]
                USING ERRCODE = 'integrity_constraint_violation';
        END IF;
        RETURN NULL;
    END;
    $$
    """,
    """
    CREATE FUNCTION core.check_movement_source() RETURNS trigger
    LANGUAGE plpgsql AS $$
    DECLARE
        balance     core.stock_balances%ROWTYPE;
        has_balance boolean;
        src         record;
    BEGIN
        -- Trava o saldo do par local x produto até o fim da transação: lançamentos
        -- concorrentes do mesmo produto passam a ser aplicados um de cada vez.
        SELECT * INTO balance
          FROM core.stock_balances
         WHERE location_id = NEW.location_id AND product_id = NEW.product_id
           FOR UPDATE;
        has_balance := FOUND;

        IF NEW.kind = 'OPENING' THEN
            IF NEW.unit_cost IS NULL THEN
                RAISE EXCEPTION 'o lançamento de abertura exige unit_cost'
                    USING ERRCODE = 'not_null_violation';
            END IF;
            RETURN NEW;
        END IF;

        IF NOT has_balance THEN
            RAISE EXCEPTION 'produto % no local % sem lançamento de abertura',
                NEW.product_id, NEW.location_id
                USING ERRCODE = 'check_violation';
        END IF;

        IF NEW.kind = 'SALE' THEN
            SELECT sl.product_id, sl.qty, s.location_id, s.occurred_at, s.recorded_at
              INTO src
              FROM core.sale_lines AS sl
              JOIN core.sales AS s ON s.id = sl.sale_id
             WHERE sl.id = NEW.sale_line_id;
            IF src.product_id IS DISTINCT FROM NEW.product_id
               OR src.location_id IS DISTINCT FROM NEW.location_id
               OR src.qty IS DISTINCT FROM -NEW.qty_delta
               OR src.occurred_at IS DISTINCT FROM NEW.occurred_at
               OR src.recorded_at IS DISTINCT FROM NEW.recorded_at THEN
                RAISE EXCEPTION 'movimento não confere com o item de venda %',
                    NEW.sale_line_id
                    USING ERRCODE = 'check_violation';
            END IF;
            NEW.unit_cost := balance.avg_unit_cost;

        ELSIF NEW.kind = 'ADJUSTMENT' THEN
            SELECT a.reason, c.product_id, c.location_id
              INTO src
              FROM core.stock_adjustments AS a
              LEFT JOIN core.physical_counts AS c ON c.id = a.physical_count_id
             WHERE a.id = NEW.adjustment_id;
            IF (src.reason IN ('DAMAGE', 'EXPIRY', 'LOSS') AND NEW.qty_delta > 0)
               OR (src.reason = 'FOUND' AND NEW.qty_delta < 0) THEN
                RAISE EXCEPTION 'quantidade % incompatível com o motivo %',
                    NEW.qty_delta, src.reason
                    USING ERRCODE = 'check_violation';
            END IF;
            IF src.product_id IS NOT NULL
               AND (src.product_id <> NEW.product_id
                    OR src.location_id <> NEW.location_id) THEN
                RAISE EXCEPTION 'ajuste não confere com a contagem que o motivou'
                    USING ERRCODE = 'check_violation';
            END IF;
            NEW.unit_cost := balance.avg_unit_cost;

        ELSIF NEW.kind = 'CORRECTION' THEN
            SELECT m.product_id, m.location_id, m.unit_cost, m.recorded_at
              INTO src
              FROM core.stock_movements AS m
             WHERE m.id = NEW.corrects_movement_id;
            IF src.product_id IS DISTINCT FROM NEW.product_id
               OR src.location_id IS DISTINCT FROM NEW.location_id
               OR src.recorded_at > NEW.recorded_at THEN
                RAISE EXCEPTION 'correção não confere com o lançamento %',
                    NEW.corrects_movement_id
                    USING ERRCODE = 'check_violation';
            END IF;
            NEW.unit_cost := src.unit_cost;
        END IF;

        RETURN NEW;
    END;
    $$
    """,
    """
    CREATE FUNCTION core.apply_movement_to_balance() RETURNS trigger
    LANGUAGE plpgsql
    SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $$
    BEGIN
        INSERT INTO core.stock_balances AS b (
            location_id, product_id, on_hand_qty, avg_unit_cost, last_movement_id
        )
        VALUES (NEW.location_id, NEW.product_id, NEW.qty_delta, NEW.unit_cost, NEW.id)
        ON CONFLICT (location_id, product_id) DO UPDATE SET
            on_hand_qty = b.on_hand_qty + NEW.qty_delta,
            avg_unit_cost = CASE
                WHEN NEW.qty_delta > 0 AND b.on_hand_qty <= 0 THEN NEW.unit_cost
                WHEN NEW.qty_delta > 0 THEN round(
                    (b.on_hand_qty * b.avg_unit_cost + NEW.qty_delta * NEW.unit_cost)
                    / (b.on_hand_qty + NEW.qty_delta),
                    4
                )
                ELSE b.avg_unit_cost
            END,
            last_movement_id = NEW.id;
        RETURN NULL;
    END;
    $$
    """,
)

TRIGGERS = (
    """
    CREATE TRIGGER check_movement_source BEFORE INSERT ON core.stock_movements
        FOR EACH ROW EXECUTE FUNCTION core.check_movement_source()
    """,
    """
    CREATE TRIGGER apply_movement_to_balance AFTER INSERT ON core.stock_movements
        FOR EACH ROW EXECUTE FUNCTION core.apply_movement_to_balance()
    """,
    """
    CREATE CONSTRAINT TRIGGER sale_requires_lines
        AFTER INSERT ON core.sales
        DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
        EXECUTE FUNCTION core.require_reference('core.sale_lines', 'sale_id')
    """,
    """
    CREATE CONSTRAINT TRIGGER sale_line_requires_movement
        AFTER INSERT ON core.sale_lines
        DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
        EXECUTE FUNCTION core.require_reference('core.stock_movements', 'sale_line_id')
    """,
    """
    CREATE CONSTRAINT TRIGGER adjustment_requires_movement
        AFTER INSERT ON core.stock_adjustments
        DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
        EXECUTE FUNCTION core.require_reference('core.stock_movements', 'adjustment_id')
    """,
)

INDEXES = (
    """
    CREATE UNIQUE INDEX stock_movements_one_opening_idx
        ON core.stock_movements (location_id, product_id) WHERE kind = 'OPENING'
    """,
    """
    CREATE INDEX stock_movements_known_at_idx
        ON core.stock_movements (product_id, location_id, recorded_at)
    """,
    """
    CREATE INDEX stock_movements_fact_at_idx
        ON core.stock_movements (product_id, location_id, occurred_at)
    """,
    """
    CREATE INDEX stock_movements_corrects_idx
        ON core.stock_movements (corrects_movement_id)
    """,
    "CREATE INDEX sales_location_time_idx ON core.sales (location_id, occurred_at)",
    "CREATE INDEX sale_lines_product_idx ON core.sale_lines (product_id)",
    """
    CREATE INDEX physical_counts_product_time_idx
        ON core.physical_counts (product_id, location_id, occurred_at)
    """,
)

AVAILABLE_ONLY_TABLES = ("core.sales", "core.physical_counts", "core.stock_movements")

IMMUTABLE_TABLES = (
    "core.sales",
    "core.sale_lines",
    "core.physical_counts",
    "core.stock_adjustments",
    "core.stock_movements",
)

DOWNGRADE = (
    "DROP TABLE core.stock_balances",
    "DROP TABLE core.stock_movements",
    "DROP TABLE core.stock_adjustments",
    "DROP TABLE core.physical_counts",
    "DROP TABLE core.sale_lines",
    "DROP TABLE core.sales",
    "DROP FUNCTION core.apply_movement_to_balance()",
    "DROP FUNCTION core.check_movement_source()",
    "DROP FUNCTION core.require_reference()",
    "DROP FUNCTION core.require_available_record()",
)


def _available_only(table: str) -> str:
    """Trigger que recusa registros ainda não disponíveis para a loja (R28)."""
    return f"""
        CREATE TRIGGER require_available_record BEFORE INSERT ON {table}
            FOR EACH ROW EXECUTE FUNCTION core.require_available_record()
    """


def _immutable(table: str) -> tuple[str, str]:
    """Triggers que recusam UPDATE, DELETE e TRUNCATE na tabela (DB4).

    `table` vem sempre de uma constante desta migração, nunca de entrada externa.
    """
    return (
        f"""
        CREATE TRIGGER forbid_mutation BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION core.forbid_mutation()
        """,
        f"""
        CREATE TRIGGER forbid_truncate BEFORE TRUNCATE ON {table}
            FOR EACH STATEMENT EXECUTE FUNCTION core.forbid_mutation()
        """,
    )


def upgrade() -> None:
    for statement in (*TABLES, *FUNCTIONS, *TRIGGERS, *INDEXES):
        op.execute(statement)
    for table in AVAILABLE_ONLY_TABLES:
        op.execute(_available_only(table))
    for table in IMMUTABLE_TABLES:
        for statement in _immutable(table):
            op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
