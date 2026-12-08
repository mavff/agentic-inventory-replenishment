"""Schemas, relógio da loja e catálogo.

Cria os seis schemas do banco, a função que torna tabelas imutáveis, o relógio
da loja e as tabelas de loja, locais, categorias, produtos, preços,
fornecedores, condições comerciais e itens de fornecedor.

Modelo: docs/database/10-store-inventory.md (seções 3.1, 3.3 e 3.4).
Revisão: 0001
Anterior: nenhuma
"""

from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | None = None
depends_on: str | None = None

SCHEMAS = (
    ("core", "Registros oficiais da loja"),
    ("agent", "Casos, passos e rastros do harness"),
    ("sim", "Verdade do mundo simulado; invisível aos agentes"),
    ("eval", "Resultados de avaliação da execução"),
    ("replenishment_view", "Views do agente de abastecimento"),
    ("supplier_view", "Views do agente de fornecedores"),
)

FUNCTIONS = (
    """
    CREATE FUNCTION core.forbid_mutation() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        RAISE EXCEPTION '% em %.% é proibido: o registro é imutável',
            TG_OP, TG_TABLE_SCHEMA, TG_TABLE_NAME
            USING ERRCODE = 'restrict_violation';
    END;
    $$
    """,
)

CLOCK = (
    """
    CREATE TABLE core.store_clock (
        id         smallint    PRIMARY KEY DEFAULT 1 CHECK (id = 1),
        current_at timestamptz NOT NULL
    )
    """,
    "COMMENT ON TABLE core.store_clock IS 'O agora da loja (simulado)'",
    """
    CREATE FUNCTION core.store_now() RETURNS timestamptz
    LANGUAGE plpgsql STABLE AS $$
    DECLARE
        instant timestamptz;
    BEGIN
        SELECT current_at INTO instant FROM core.store_clock WHERE id = 1;
        IF instant IS NULL THEN
            RAISE EXCEPTION 'relógio da loja não inicializado'
                USING ERRCODE = 'object_not_in_prerequisite_state';
        END IF;
        RETURN instant;
    END;
    $$
    """,
    """
    CREATE FUNCTION core.clock_never_goes_back() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        IF NEW.current_at < OLD.current_at THEN
            RAISE EXCEPTION 'o relógio da loja não volta no tempo: % < %',
                NEW.current_at, OLD.current_at
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END;
    $$
    """,
    """
    CREATE TRIGGER clock_never_goes_back BEFORE UPDATE ON core.store_clock
        FOR EACH ROW EXECUTE FUNCTION core.clock_never_goes_back()
    """,
    """
    CREATE TRIGGER forbid_delete BEFORE DELETE ON core.store_clock
        FOR EACH ROW EXECUTE FUNCTION core.forbid_mutation()
    """,
    """
    CREATE TRIGGER forbid_truncate BEFORE TRUNCATE ON core.store_clock
        FOR EACH STATEMENT EXECUTE FUNCTION core.forbid_mutation()
    """,
)

CATALOG = (
    """
    CREATE TABLE core.stores (
        id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        code     text   NOT NULL UNIQUE,
        name     text   NOT NULL,
        timezone text   NOT NULL
    )
    """,
    "COMMENT ON TABLE core.stores IS 'Lojas'",
    """
    CREATE TABLE core.locations (
        id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        store_id bigint NOT NULL REFERENCES core.stores (id),
        code     text   NOT NULL,
        name     text   NOT NULL,
        kind     text   NOT NULL CHECK (kind IN ('SALES_FLOOR', 'BACKROOM')),
        UNIQUE (store_id, code)
    )
    """,
    "COMMENT ON TABLE core.locations IS 'Locais de estoque de cada loja'",
    """
    CREATE TABLE core.categories (
        id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        code text   NOT NULL UNIQUE,
        name text   NOT NULL
    )
    """,
    "COMMENT ON TABLE core.categories IS 'Categorias de produto'",
    """
    CREATE TABLE core.products (
        id              bigint  GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        sku             text    NOT NULL UNIQUE,
        name            text    NOT NULL,
        brand           text,
        category_id     bigint  NOT NULL REFERENCES core.categories (id),
        barcode         text    UNIQUE CHECK (barcode ~ '^2[0-9]{12}$'),
        shelf_life_days integer NOT NULL CHECK (shelf_life_days > 0),
        is_active       boolean NOT NULL DEFAULT true
    )
    """,
    "COMMENT ON TABLE core.products IS 'Catálogo; preços e IDs são de simulação'",
    """
    CREATE TABLE core.product_prices (
        id         bigint        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        store_id   bigint        NOT NULL REFERENCES core.stores (id),
        product_id bigint        NOT NULL REFERENCES core.products (id),
        unit_price numeric(12,2) NOT NULL CHECK (unit_price >= 0),
        valid_from timestamptz   NOT NULL,
        UNIQUE (store_id, product_id, valid_from)
    )
    """,
    "COMMENT ON TABLE core.product_prices IS 'Preço de venda vigente a partir de'",
    """
    CREATE TABLE core.suppliers (
        id            bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        code          text        NOT NULL UNIQUE,
        name          text        NOT NULL,
        status        text        NOT NULL
                      CHECK (status IN ('ACTIVE', 'CANDIDATE', 'INACTIVE')),
        registered_at timestamptz NOT NULL
    )
    """,
    "COMMENT ON TABLE core.suppliers IS 'Fornecedores cadastrados ou candidatos'",
    """
    CREATE TABLE core.supplier_terms (
        id                     bigint        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        supplier_id            bigint        NOT NULL REFERENCES core.suppliers (id),
        valid_from             timestamptz   NOT NULL,
        lead_time_days         integer       NOT NULL CHECK (lead_time_days > 0),
        lead_time_basis        text          NOT NULL
                               CHECK (lead_time_basis IN ('CALENDAR', 'BUSINESS')),
        min_order_amount       numeric(12,2) NOT NULL CHECK (min_order_amount >= 0),
        freight_amount         numeric(12,2) NOT NULL CHECK (freight_amount >= 0),
        free_freight_threshold numeric(12,2) CHECK (free_freight_threshold > 0),
        UNIQUE (supplier_id, valid_from)
    )
    """,
    "COMMENT ON TABLE core.supplier_terms IS 'Condições comerciais versionadas'",
    """
    CREATE TABLE core.supplier_products (
        id              bigint  GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        supplier_id     bigint  NOT NULL REFERENCES core.suppliers (id),
        product_id      bigint  NOT NULL REFERENCES core.products (id),
        supplier_sku    text    NOT NULL,
        pack_size       integer NOT NULL CHECK (pack_size > 0),
        min_order_packs integer NOT NULL CHECK (min_order_packs >= 1),
        is_active       boolean NOT NULL DEFAULT true,
        UNIQUE (supplier_id, supplier_sku),
        UNIQUE (supplier_id, product_id, pack_size)
    )
    """,
    "COMMENT ON TABLE core.supplier_products IS 'Itens de cada fornecedor'",
)

IMMUTABLE_TABLES = ("core.product_prices", "core.supplier_terms")

DOWNGRADE = (
    "DROP TABLE core.supplier_products",
    "DROP TABLE core.supplier_terms",
    "DROP TABLE core.suppliers",
    "DROP TABLE core.product_prices",
    "DROP TABLE core.products",
    "DROP TABLE core.categories",
    "DROP TABLE core.locations",
    "DROP TABLE core.stores",
    "DROP TABLE core.store_clock",
    "DROP FUNCTION core.clock_never_goes_back()",
    "DROP FUNCTION core.store_now()",
    "DROP FUNCTION core.forbid_mutation()",
)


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
    for name, description in SCHEMAS:
        op.execute(f"CREATE SCHEMA {name}")
        op.execute(f"COMMENT ON SCHEMA {name} IS '{description}'")
    for statement in (*FUNCTIONS, *CLOCK, *CATALOG):
        op.execute(statement)
    for table in IMMUTABLE_TABLES:
        for statement in _immutable(table):
            op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
    for name, _ in reversed(SCHEMAS):
        op.execute(f"DROP SCHEMA {name}")
