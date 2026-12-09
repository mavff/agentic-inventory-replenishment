"""Política de reposição: parâmetros da loja e o registro de cada cálculo.

`store_policies` guarda os parâmetros da política (R,S) por loja, com vigência:
mudar um parâmetro é uma linha nova, nunca uma edição. `policy_runs` guarda
cada cálculo com as entradas e o resultado, como foram mostrados ao aprovador;
o banco confere que a posição e a necessidade batem com as próprias entradas.
Orçamento, margem, cobertura máxima e exceções por produto entram com as
regras que os usarem.

Modelo: docs/database/30-purchasing.md (seções 2 e 3.1).
Revisão: 0005
Anterior: 0004
"""

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | None = None
depends_on: str | None = None

# O "agora" da loja é lido direto da tabela: uma função chamada dentro de uma
# view roda com os privilégios de quem consulta, e o agente não lê core.
NOW = "(SELECT current_at FROM core.store_clock WHERE id = 1)"

TABLES = (
    """
    CREATE TABLE core.store_policies (
        id                 bigint       GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        store_id           bigint       NOT NULL REFERENCES core.stores (id),
        valid_from         timestamptz  NOT NULL,
        review_period_days integer      NOT NULL CHECK (review_period_days > 0),
        review_weekday     smallint     NOT NULL
                           CHECK (review_weekday BETWEEN 1 AND 7),
        service_level      numeric(4,3) NOT NULL
                           CHECK (service_level >= 0.5 AND service_level < 1),
        UNIQUE (store_id, valid_from)
    )
    """,
    "COMMENT ON TABLE core.store_policies IS 'Parâmetros da política (R,S) por loja'",
    "COMMENT ON COLUMN core.store_policies.review_weekday IS 'segunda = 1'",
    """
    CREATE TABLE core.policy_runs (
        id                 bigint        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        store_id           bigint        NOT NULL REFERENCES core.stores (id),
        product_id         bigint        NOT NULL REFERENCES core.products (id),
        supplier_id        bigint        NOT NULL REFERENCES core.suppliers (id),
        policy_version     text          NOT NULL,
        computed_at        timestamptz   NOT NULL,
        review_period_days integer       NOT NULL CHECK (review_period_days > 0),
        service_level      numeric(4,3)  NOT NULL
                           CHECK (service_level >= 0.5 AND service_level < 1),
        z_value            numeric(6,4)  NOT NULL CHECK (z_value >= 0),
        demand_window_days integer       NOT NULL CHECK (demand_window_days > 0),
        available_days     integer       NOT NULL,
        mean_daily_demand  numeric(10,4) NOT NULL CHECK (mean_daily_demand >= 0),
        std_daily_demand   numeric(10,4) NOT NULL CHECK (std_daily_demand >= 0),
        lead_time_days     integer       NOT NULL CHECK (lead_time_days >= 0),
        lead_time_std_days numeric(6,3)  NOT NULL CHECK (lead_time_std_days >= 0),
        safety_stock       numeric(10,4) NOT NULL CHECK (safety_stock >= 0),
        target_level       integer       NOT NULL CHECK (target_level >= 0),
        on_hand_qty        integer       NOT NULL,
        on_order_qty       integer       NOT NULL CHECK (on_order_qty >= 0),
        committed_qty      integer       NOT NULL CHECK (committed_qty >= 0),
        inventory_position integer       NOT NULL,
        net_need_qty       integer       NOT NULL,
        stockout_risk_on   date,
        lost_units_if_wait numeric(10,2) NOT NULL CHECK (lost_units_if_wait >= 0),
        CONSTRAINT policy_runs_window_check
            CHECK (available_days BETWEEN 0 AND demand_window_days),
        CONSTRAINT policy_runs_position_check
            CHECK (inventory_position = on_hand_qty + on_order_qty - committed_qty),
        CONSTRAINT policy_runs_need_check
            CHECK (net_need_qty = GREATEST(0, target_level - inventory_position)),
        CONSTRAINT policy_runs_risk_check
            CHECK (lost_units_if_wait = 0 OR stockout_risk_on IS NOT NULL)
    )
    """,
    "COMMENT ON TABLE core.policy_runs IS 'Cada cálculo da política, como foi exibido'",
    "CREATE INDEX ON core.policy_runs (product_id, computed_at)",
)

VIEWS = (
    f"""
    CREATE VIEW replenishment_view.current_store_policies
        WITH (security_barrier) AS
    SELECT DISTINCT ON (store_id)
           store_id, valid_from, review_period_days, review_weekday, service_level
      FROM core.store_policies
     WHERE valid_from <= {NOW}
     ORDER BY store_id, valid_from DESC
    """,
    f"""
    CREATE VIEW replenishment_view.policy_runs WITH (security_barrier) AS
    SELECT id, store_id, product_id, supplier_id, policy_version, computed_at,
           review_period_days, service_level, z_value, demand_window_days,
           available_days, mean_daily_demand, std_daily_demand, lead_time_days,
           lead_time_std_days, safety_stock, target_level, on_hand_qty,
           on_order_qty, committed_qty, inventory_position, net_need_qty,
           stockout_risk_on, lost_units_if_wait
      FROM core.policy_runs
     WHERE computed_at <= {NOW}
    """,
)

# A leitura vem dos privilégios padrão da migração 0003 (core e
# replenishment_view); aqui só a escrita do domínio.
GRANTS = ("GRANT INSERT ON core.store_policies, core.policy_runs TO merc_domain",)

DOWNGRADE = (
    "DROP VIEW replenishment_view.policy_runs",
    "DROP VIEW replenishment_view.current_store_policies",
    "DROP TABLE core.policy_runs",
    "DROP TABLE core.store_policies",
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


PROTECTIONS = (*_immutable("core.store_policies"), *_immutable("core.policy_runs"))


def upgrade() -> None:
    for statement in (*TABLES, *VIEWS, *PROTECTIONS, *GRANTS):
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
