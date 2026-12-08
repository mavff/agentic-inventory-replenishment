"""Papéis, permissões e views por agente.

Cria os papéis de grupo (sem login), concede a cada um só o que o modelo prevê
e cria as views que cada agente pode ler. Também faz a validação de lançamentos
rodar como dona das tabelas, porque ela trava a linha de saldo (FOR UPDATE), o
que exigiria dar UPDATE em core.stock_balances a quem registra vendas.

Modelo: docs/database/10-store-inventory.md (seções 4 e 5) e
docs/database/00-overview.md (seção 7).
Revisão: 0003
Anterior: 0002
"""

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | None = None
depends_on: str | None = None

ROLES = (
    "merc_domain",
    "merc_simulator",
    "merc_replenishment_agent",
    "merc_supplier_agent",
    "merc_eval",
)

# Papéis são do cluster, não do banco: o mesmo papel serve ao banco de
# desenvolvimento, aos de teste e aos de cada execução.
CREATE_ROLES = """
    DO $$
    DECLARE
        role_name text;
    BEGIN
        FOREACH role_name IN ARRAY ARRAY[
            'merc_domain', 'merc_simulator', 'merc_replenishment_agent',
            'merc_supplier_agent', 'merc_eval'
        ] LOOP
            BEGIN
                EXECUTE format('CREATE ROLE %I NOLOGIN', role_name);
            EXCEPTION WHEN duplicate_object THEN
                NULL;  -- já criado ao migrar outro banco do mesmo cluster
            END;
        END LOOP;
    END;
    $$
"""

SECURE_FUNCTIONS = (
    """
    ALTER FUNCTION core.check_movement_source()
        SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    """,
)

# O "agora" da loja é lido direto da tabela: uma função chamada dentro de uma
# view roda com os privilégios de quem consulta, e o agente não lê core.
NOW = "(SELECT current_at FROM core.store_clock WHERE id = 1)"

REPLENISHMENT_VIEWS = (
    """
    CREATE VIEW replenishment_view.store_now WITH (security_barrier) AS
    SELECT current_at FROM core.store_clock WHERE id = 1
    """,
    """
    CREATE VIEW replenishment_view.products WITH (security_barrier) AS
    SELECT p.id, p.sku, p.name, p.brand, c.code AS category_code,
           c.name AS category_name, p.barcode, p.shelf_life_days, p.is_active
      FROM core.products AS p
      JOIN core.categories AS c ON c.id = p.category_id
    """,
    f"""
    CREATE VIEW replenishment_view.current_prices WITH (security_barrier) AS
    SELECT DISTINCT ON (store_id, product_id)
           store_id, product_id, unit_price, valid_from
      FROM core.product_prices
     WHERE valid_from <= {NOW}
     ORDER BY store_id, product_id, valid_from DESC
    """,
    """
    CREATE VIEW replenishment_view.stock_balances WITH (security_barrier) AS
    SELECT location_id, product_id, on_hand_qty, avg_unit_cost
      FROM core.stock_balances
    """,
    f"""
    CREATE VIEW replenishment_view.stock_movements WITH (security_barrier) AS
    SELECT id, location_id, product_id, kind, qty_delta, unit_cost,
           occurred_at, recorded_at, sale_line_id, adjustment_id,
           corrects_movement_id
      FROM core.stock_movements
     WHERE recorded_at <= {NOW}
    """,
    f"""
    CREATE VIEW replenishment_view.daily_sales WITH (security_barrier) AS
    SELECT l.store_id,
           sl.product_id,
           CAST(s.occurred_at AT TIME ZONE st.timezone AS date) AS sale_date,
           SUM(sl.qty) AS units,
           SUM(sl.qty * sl.unit_price) AS revenue
      FROM core.sales AS s
      JOIN core.sale_lines AS sl ON sl.sale_id = s.id
      JOIN core.locations AS l ON l.id = s.location_id
      JOIN core.stores AS st ON st.id = l.store_id
     WHERE s.recorded_at <= {NOW}
     GROUP BY l.store_id, sl.product_id, sale_date
    """,
    f"""
    CREATE VIEW replenishment_view.physical_counts WITH (security_barrier) AS
    SELECT id, location_id, product_id, counted_qty, counted_by,
           occurred_at, recorded_at
      FROM core.physical_counts
     WHERE recorded_at <= {NOW}
    """,
    f"""
    CREATE VIEW replenishment_view.stock_adjustments WITH (security_barrier) AS
    SELECT a.id, m.location_id, m.product_id, m.qty_delta, a.reason,
           a.physical_count_id, a.note, a.authorized_by,
           m.occurred_at, m.recorded_at
      FROM core.stock_adjustments AS a
      JOIN core.stock_movements AS m ON m.adjustment_id = a.id
     WHERE m.recorded_at <= {NOW}
    """,
    """
    CREATE VIEW replenishment_view.suppliers WITH (security_barrier) AS
    SELECT id, code, name, status FROM core.suppliers
    """,
    """
    CREATE VIEW replenishment_view.supplier_products WITH (security_barrier) AS
    SELECT id, supplier_id, product_id, supplier_sku, pack_size,
           min_order_packs, is_active
      FROM core.supplier_products
    """,
    f"""
    CREATE VIEW replenishment_view.current_supplier_terms
        WITH (security_barrier) AS
    SELECT DISTINCT ON (supplier_id)
           supplier_id, valid_from, lead_time_days, lead_time_basis,
           min_order_amount, freight_amount, free_freight_threshold
      FROM core.supplier_terms
     WHERE valid_from <= {NOW}
     ORDER BY supplier_id, valid_from DESC
    """,
)

SUPPLIER_VIEWS = (
    """
    CREATE VIEW supplier_view.products WITH (security_barrier) AS
    SELECT id, sku, name, brand, barcode, is_active FROM core.products
    """,
    """
    CREATE VIEW supplier_view.suppliers WITH (security_barrier) AS
    SELECT id, code, name, status FROM core.suppliers
    """,
    """
    CREATE VIEW supplier_view.supplier_products WITH (security_barrier) AS
    SELECT id, supplier_id, product_id, supplier_sku, pack_size,
           min_order_packs, is_active
      FROM core.supplier_products
    """,
    f"""
    CREATE VIEW supplier_view.supplier_terms WITH (security_barrier) AS
    SELECT supplier_id, valid_from, lead_time_days, lead_time_basis,
           min_order_amount, freight_amount, free_freight_threshold
      FROM core.supplier_terms
     WHERE valid_from <= {NOW}
    """,
)

GRANTS = (
    # Serviços de domínio, simulador e avaliador leem os registros da loja.
    "GRANT USAGE ON SCHEMA core TO merc_domain, merc_simulator, merc_eval",
    """
    GRANT SELECT ON ALL TABLES IN SCHEMA core
       TO merc_domain, merc_simulator, merc_eval
    """,
    """
    ALTER DEFAULT PRIVILEGES IN SCHEMA core
        GRANT SELECT ON TABLES TO merc_domain, merc_simulator, merc_eval
    """,
    # Só o domínio escreve, e só fatos novos; o saldo muda apenas pela trigger.
    """
    GRANT INSERT ON core.sales, core.sale_lines, core.physical_counts,
                    core.stock_adjustments, core.stock_movements
       TO merc_domain
    """,
    "GRANT UPDATE (current_at) ON core.store_clock TO merc_domain",
    # Verdade do mundo: só o simulador (tabelas no incremento 2) e o avaliador.
    "GRANT USAGE ON SCHEMA sim TO merc_simulator, merc_eval",
    "GRANT USAGE ON SCHEMA agent, eval TO merc_eval",
    """
    ALTER DEFAULT PRIVILEGES IN SCHEMA sim, agent, eval
        GRANT SELECT ON TABLES TO merc_eval
    """,
    # Cada agente só enxerga o próprio schema de views.
    """
    GRANT USAGE ON SCHEMA replenishment_view
       TO merc_replenishment_agent, merc_eval
    """,
    """
    GRANT SELECT ON ALL TABLES IN SCHEMA replenishment_view
       TO merc_replenishment_agent, merc_eval
    """,
    """
    ALTER DEFAULT PRIVILEGES IN SCHEMA replenishment_view
        GRANT SELECT ON TABLES TO merc_replenishment_agent, merc_eval
    """,
    "GRANT USAGE ON SCHEMA supplier_view TO merc_supplier_agent, merc_eval",
    """
    GRANT SELECT ON ALL TABLES IN SCHEMA supplier_view
       TO merc_supplier_agent, merc_eval
    """,
    """
    ALTER DEFAULT PRIVILEGES IN SCHEMA supplier_view
        GRANT SELECT ON TABLES TO merc_supplier_agent, merc_eval
    """,
)

DOWNGRADE = (
    """
    ALTER DEFAULT PRIVILEGES IN SCHEMA supplier_view
        REVOKE SELECT ON TABLES FROM merc_supplier_agent, merc_eval
    """,
    """
    ALTER DEFAULT PRIVILEGES IN SCHEMA replenishment_view
        REVOKE SELECT ON TABLES FROM merc_replenishment_agent, merc_eval
    """,
    """
    ALTER DEFAULT PRIVILEGES IN SCHEMA sim, agent, eval
        REVOKE SELECT ON TABLES FROM merc_eval
    """,
    """
    ALTER DEFAULT PRIVILEGES IN SCHEMA core
        REVOKE SELECT ON TABLES FROM merc_domain, merc_simulator, merc_eval
    """,
    """
    DROP VIEW supplier_view.supplier_terms, supplier_view.supplier_products,
              supplier_view.suppliers, supplier_view.products
    """,
    """
    DROP VIEW replenishment_view.current_supplier_terms,
              replenishment_view.supplier_products, replenishment_view.suppliers,
              replenishment_view.stock_adjustments,
              replenishment_view.physical_counts, replenishment_view.daily_sales,
              replenishment_view.stock_movements, replenishment_view.stock_balances,
              replenishment_view.current_prices, replenishment_view.products,
              replenishment_view.store_now
    """,
    """
    REVOKE ALL ON ALL TABLES IN SCHEMA core
      FROM merc_domain, merc_simulator, merc_eval
    """,
    """
    REVOKE USAGE ON SCHEMA core, sim, agent, eval, replenishment_view, supplier_view
      FROM merc_domain, merc_simulator, merc_replenishment_agent,
           merc_supplier_agent, merc_eval
    """,
    "ALTER FUNCTION core.check_movement_source() SECURITY INVOKER RESET search_path",
)


def upgrade() -> None:
    op.execute(CREATE_ROLES)
    for statement in (*SECURE_FUNCTIONS, *REPLENISHMENT_VIEWS, *SUPPLIER_VIEWS):
        op.execute(statement)
    for statement in GRANTS:
        op.execute(statement)


def downgrade() -> None:
    # Os papéis continuam no cluster: outros bancos (testes, execuções) os usam.
    for statement in DOWNGRADE:
        op.execute(statement)
