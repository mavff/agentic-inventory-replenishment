"""Compras, parte 1: propostas versionadas e a decisão presa à versão.

Uma proposta é feita para um fornecedor e muda só por versões novas: editar
cria a próxima, e a anterior continua no banco. Cada versão guarda o hash
SHA-256 dos seus itens; o banco recalcula o hash no COMMIT e recusa a versão se
os itens não baterem, inclusive um item acrescentado depois. A decisão
(aprovar ou rejeitar) aponta para o par versão + hash: aprovar exige o hash do
conteúdo exibido. Totais, frete e status são derivados em views.

Modelo: docs/database/30-purchasing.md (seções 2 e 3.2).
Revisão: 0007
Anterior: 0006
"""

from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | None = None
depends_on: str | None = None

# O "agora" da loja é lido direto da tabela: uma função chamada dentro de uma
# view roda com os privilégios de quem consulta, e o agente não lê core.
NOW = "(SELECT current_at FROM core.store_clock WHERE id = 1)"

TABLES = (
    """
    CREATE TABLE core.proposals (
        id           bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        code         text        NOT NULL UNIQUE GENERATED ALWAYS AS (
                         'PR-' || lpad(id::text, greatest(4, length(id::text)), '0')
                     ) STORED,
        external_ref text        NOT NULL UNIQUE,
        store_id     bigint      NOT NULL REFERENCES core.stores (id),
        supplier_id  bigint      NOT NULL REFERENCES core.suppliers (id),
        created_at   timestamptz NOT NULL
    )
    """,
    "COMMENT ON TABLE core.proposals IS 'Proposta de compra a um fornecedor'",
    """
    CREATE TABLE core.proposal_versions (
        id                    bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        proposal_id           bigint      NOT NULL REFERENCES core.proposals (id),
        version_no            integer     NOT NULL CHECK (version_no >= 1),
        supersedes_version_id bigint      UNIQUE
                              REFERENCES core.proposal_versions (id),
        author_kind           text        NOT NULL
                              CHECK (author_kind IN ('POLICY', 'AGENT', 'HUMAN')),
        author_ref            text        NOT NULL,
        content_hash          text        NOT NULL
                              CHECK (content_hash ~ '^[0-9a-f]{64}$'),
        note                  text,
        created_at            timestamptz NOT NULL,
        UNIQUE (proposal_id, version_no),
        UNIQUE (id, content_hash),
        CONSTRAINT proposal_versions_chain_check
            CHECK ((version_no = 1) = (supersedes_version_id IS NULL))
    )
    """,
    "COMMENT ON TABLE core.proposal_versions IS 'Versões imutáveis de uma proposta'",
    """
    CREATE TABLE core.proposal_items (
        id                  bigint  GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        proposal_version_id bigint  NOT NULL REFERENCES core.proposal_versions (id),
        line_no             integer NOT NULL CHECK (line_no > 0),
        product_id          bigint  NOT NULL REFERENCES core.products (id),
        offer_id            bigint  NOT NULL REFERENCES core.offers (id),
        policy_run_id       bigint  REFERENCES core.policy_runs (id),
        proposed_packs      integer NOT NULL CHECK (proposed_packs > 0),
        rationale           text    NOT NULL,
        assumptions         text,
        UNIQUE (proposal_version_id, line_no),
        UNIQUE (proposal_version_id, product_id)
    )
    """,
    "COMMENT ON TABLE core.proposal_items IS 'Item: produto, oferta e caixas'",
    """
    CREATE TABLE core.proposal_item_alternatives (
        proposal_item_id  bigint NOT NULL REFERENCES core.proposal_items (id),
        offer_id          bigint NOT NULL REFERENCES core.offers (id),
        reason_not_chosen text   NOT NULL,
        PRIMARY KEY (proposal_item_id, offer_id)
    )
    """,
    "COMMENT ON TABLE core.proposal_item_alternatives IS 'Ofertas consideradas'",
    """
    CREATE TABLE core.approval_decisions (
        id                    bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        proposal_version_id   bigint      NOT NULL UNIQUE,
        approved_content_hash text        NOT NULL,
        decision              text        NOT NULL
                              CHECK (decision IN ('APPROVED', 'REJECTED')),
        decided_by            text        NOT NULL,
        decided_at            timestamptz NOT NULL,
        comment               text,
        FOREIGN KEY (proposal_version_id, approved_content_hash)
            REFERENCES core.proposal_versions (id, content_hash)
    )
    """,
    "COMMENT ON TABLE core.approval_decisions IS 'Decisão humana sobre uma versão'",
    "CREATE INDEX ON core.proposal_items (offer_id)",
    "CREATE INDEX ON core.proposal_items (policy_run_id)",
)

FUNCTIONS = (
    # O conteúdo que a aprovação cobre: linha, produto, oferta (preço e data) e
    # caixas. O domínio calcula o mesmo texto e o mesmo SHA-256 em Python.
    """
    CREATE FUNCTION core.proposal_content_hash(version_id bigint) RETURNS text
    LANGUAGE sql STABLE AS $$
        SELECT encode(sha256(convert_to(
                   string_agg(
                       concat_ws('|', line_no, product_id, offer_id, proposed_packs),
                       E'\\n' ORDER BY line_no
                   ),
                   'UTF8')), 'hex')
          FROM core.proposal_items
         WHERE proposal_version_id = version_id
    $$
    """,
    """
    CREATE FUNCTION core.require_version_hash(version_id bigint) RETURNS void
    LANGUAGE plpgsql AS $$
    DECLARE
        stored text;
    BEGIN
        SELECT content_hash INTO stored
          FROM core.proposal_versions WHERE id = version_id;
        IF core.proposal_content_hash(version_id) IS DISTINCT FROM stored THEN
            RAISE EXCEPTION 'os itens da versão % não batem com o hash dela', version_id
                USING ERRCODE = 'check_violation';
        END IF;
    END;
    $$
    """,
    """
    CREATE FUNCTION core.version_matches_items() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        PERFORM core.require_version_hash(NEW.id);
        RETURN NULL;
    END;
    $$
    """,
    """
    CREATE FUNCTION core.item_matches_version() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        PERFORM core.require_version_hash(NEW.proposal_version_id);
        RETURN NULL;
    END;
    $$
    """,
    # Trava a versão anterior (FOR UPDATE exige o dono da tabela, por isso
    # SECURITY DEFINER): uma revisão e uma decisão simultâneas sobre a mesma
    # versão esperam uma pela outra, e a segunda vê a primeira.
    """
    CREATE FUNCTION core.check_new_version() RETURNS trigger
    LANGUAGE plpgsql
    SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $$
    DECLARE
        previous core.proposal_versions%ROWTYPE;
    BEGIN
        IF NEW.supersedes_version_id IS NULL THEN
            RETURN NEW;
        END IF;
        SELECT * INTO previous
          FROM core.proposal_versions
         WHERE id = NEW.supersedes_version_id
           FOR UPDATE;
        IF previous.proposal_id <> NEW.proposal_id
           OR NEW.version_no <> previous.version_no + 1 THEN
            RAISE EXCEPTION 'a nova versão precisa seguir a anterior da mesma proposta'
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.created_at < previous.created_at THEN
            RAISE EXCEPTION 'a nova versão não pode ser anterior à que substitui'
                USING ERRCODE = 'check_violation';
        END IF;
        IF EXISTS (
            SELECT 1 FROM core.approval_decisions
             WHERE proposal_version_id = NEW.supersedes_version_id
        ) THEN
            RAISE EXCEPTION 'versão já decidida não pode ser substituída'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END;
    $$
    """,
    """
    CREATE FUNCTION core.check_proposal_item() RETURNS trigger
    LANGUAGE plpgsql AS $$
    DECLARE
        offer_product     bigint;
        offer_supplier    bigint;
        offer_verdict     text;
        offer_valid_until timestamptz;
        proposal_store    bigint;
        proposal_supplier bigint;
        version_created   timestamptz;
    BEGIN
        SELECT sp.product_id, sp.supplier_id, o.verdict, o.valid_until
          INTO offer_product, offer_supplier, offer_verdict, offer_valid_until
          FROM core.offers AS o
          JOIN core.supplier_products AS sp ON sp.id = o.supplier_product_id
         WHERE o.id = NEW.offer_id;
        SELECT p.store_id, p.supplier_id, v.created_at
          INTO proposal_store, proposal_supplier, version_created
          FROM core.proposal_versions AS v
          JOIN core.proposals AS p ON p.id = v.proposal_id
         WHERE v.id = NEW.proposal_version_id;
        IF offer_product <> NEW.product_id OR offer_supplier <> proposal_supplier THEN
            RAISE EXCEPTION 'item com oferta de outro produto ou fornecedor'
                USING ERRCODE = 'check_violation';
        END IF;
        IF offer_verdict <> 'VALID' OR EXISTS (
            SELECT 1 FROM core.offers WHERE supersedes_offer_id = NEW.offer_id
        ) THEN
            RAISE EXCEPTION 'item precisa de oferta válida e não substituída'
                USING ERRCODE = 'check_violation';
        END IF;
        IF offer_valid_until <= version_created THEN
            RAISE EXCEPTION 'a oferta já tinha vencido quando a versão foi criada'
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.policy_run_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM core.policy_runs
             WHERE id = NEW.policy_run_id
               AND product_id = NEW.product_id
               AND store_id = proposal_store
        ) THEN
            RAISE EXCEPTION 'cálculo da política de outro produto ou loja'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END;
    $$
    """,
    """
    CREATE FUNCTION core.check_item_alternative() RETURNS trigger
    LANGUAGE plpgsql AS $$
    BEGIN
        IF NOT EXISTS (
            SELECT 1
              FROM core.proposal_items AS i
              JOIN core.offers AS o ON o.id = NEW.offer_id
              JOIN core.supplier_products AS sp ON sp.id = o.supplier_product_id
             WHERE i.id = NEW.proposal_item_id
               AND sp.product_id = i.product_id
               AND i.offer_id <> NEW.offer_id
        ) THEN
            RAISE EXCEPTION 'alternativa precisa ser outra oferta do mesmo produto'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END;
    $$
    """,
    """
    CREATE FUNCTION core.check_decision() RETURNS trigger
    LANGUAGE plpgsql
    SECURITY DEFINER SET search_path = pg_catalog, pg_temp
    AS $$
    DECLARE
        version_created timestamptz;
    BEGIN
        SELECT created_at INTO version_created
          FROM core.proposal_versions
         WHERE id = NEW.proposal_version_id
           FOR UPDATE;
        IF EXISTS (
            SELECT 1 FROM core.proposal_versions
             WHERE supersedes_version_id = NEW.proposal_version_id
        ) THEN
            RAISE EXCEPTION 'versão substituída não pode ser decidida'
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.decided_at < version_created THEN
            RAISE EXCEPTION 'decisão anterior à versão decidida'
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.decision = 'APPROVED' AND EXISTS (
            SELECT 1
              FROM core.proposal_items AS i
              JOIN core.offers AS o ON o.id = i.offer_id
             WHERE i.proposal_version_id = NEW.proposal_version_id
               AND o.valid_until <= NEW.decided_at
        ) THEN
            RAISE EXCEPTION 'proposta com oferta vencida não pode ser aprovada'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END;
    $$
    """,
)

TRIGGERS = (
    """
    CREATE TRIGGER check_new_version BEFORE INSERT ON core.proposal_versions
        FOR EACH ROW EXECUTE FUNCTION core.check_new_version()
    """,
    """
    CREATE CONSTRAINT TRIGGER version_matches_items
        AFTER INSERT ON core.proposal_versions
        DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
        EXECUTE FUNCTION core.version_matches_items()
    """,
    """
    CREATE TRIGGER check_proposal_item BEFORE INSERT ON core.proposal_items
        FOR EACH ROW EXECUTE FUNCTION core.check_proposal_item()
    """,
    """
    CREATE CONSTRAINT TRIGGER item_matches_version
        AFTER INSERT ON core.proposal_items
        DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
        EXECUTE FUNCTION core.item_matches_version()
    """,
    """
    CREATE TRIGGER check_item_alternative
        BEFORE INSERT ON core.proposal_item_alternatives
        FOR EACH ROW EXECUTE FUNCTION core.check_item_alternative()
    """,
    """
    CREATE TRIGGER check_decision BEFORE INSERT ON core.approval_decisions
        FOR EACH ROW EXECUTE FUNCTION core.check_decision()
    """,
)

VIEWS = (
    """
    CREATE VIEW core.proposal_item_lines AS
    SELECT i.id AS proposal_item_id, i.proposal_version_id, i.line_no,
           i.product_id, i.offer_id, i.policy_run_id, i.proposed_packs,
           sp.pack_size,
           i.proposed_packs * sp.pack_size AS qty,
           o.unit_price,
           ROUND(i.proposed_packs * sp.pack_size * o.unit_price, 2) AS line_amount,
           o.promised_on
      FROM core.proposal_items AS i
      JOIN core.offers AS o ON o.id = i.offer_id
      JOIN core.supplier_products AS sp ON sp.id = o.supplier_product_id
    """,
    # Frete e pedido mínimo pelas condições vigentes quando a versão foi criada;
    # frete grátis a partir do limite, se o fornecedor tiver um.
    """
    CREATE VIEW core.proposal_version_totals AS
    WITH lines AS (
        SELECT proposal_version_id,
               SUM(proposed_packs * pack_size * unit_price) AS subtotal
          FROM core.proposal_item_lines
         GROUP BY proposal_version_id
    )
    SELECT v.id AS proposal_version_id,
           ROUND(l.subtotal, 2) AS subtotal_amount,
           f.freight_amount,
           ROUND(l.subtotal, 2) + f.freight_amount AS total_amount,
           l.subtotal >= t.min_order_amount AS meets_min_order
      FROM core.proposal_versions AS v
      JOIN core.proposals AS p ON p.id = v.proposal_id
      JOIN lines AS l ON l.proposal_version_id = v.id
     CROSS JOIN LATERAL (
            SELECT freight_amount, free_freight_threshold, min_order_amount
              FROM core.supplier_terms
             WHERE supplier_id = p.supplier_id AND valid_from <= v.created_at
             ORDER BY valid_from DESC
             LIMIT 1
     ) AS t
     CROSS JOIN LATERAL (
            SELECT CASE
                       WHEN t.free_freight_threshold IS NOT NULL
                        AND l.subtotal >= t.free_freight_threshold THEN 0
                       ELSE t.freight_amount
                   END AS freight_amount
     ) AS f
    """,
    # Pela primeira regra verdadeira; executada e revisão necessária entram com
    # os pedidos de compra.
    f"""
    CREATE VIEW core.proposal_version_status AS
    SELECT v.id AS proposal_version_id,
           CASE
               WHEN d.decision = 'APPROVED' THEN 'APPROVED'
               WHEN d.decision = 'REJECTED' THEN 'REJECTED'
               WHEN EXISTS (
                   SELECT 1 FROM core.proposal_versions AS n
                    WHERE n.supersedes_version_id = v.id AND n.created_at <= {NOW}
               ) THEN 'SUPERSEDED'
               WHEN EXISTS (
                   SELECT 1
                     FROM core.proposal_items AS i
                     JOIN core.offers AS o ON o.id = i.offer_id
                    WHERE i.proposal_version_id = v.id AND o.valid_until <= {NOW}
               ) THEN 'EXPIRED'
               ELSE 'PENDING_APPROVAL'
           END AS status
      FROM core.proposal_versions AS v
      LEFT JOIN core.approval_decisions AS d
             ON d.proposal_version_id = v.id AND d.decided_at <= {NOW}
    """,
    f"""
    CREATE VIEW replenishment_view.proposal_versions WITH (security_barrier) AS
    SELECT p.id AS proposal_id, p.code, p.store_id, p.supplier_id,
           v.id AS proposal_version_id, v.version_no, v.supersedes_version_id,
           v.author_kind, v.content_hash, v.note, v.created_at, s.status,
           t.subtotal_amount, t.freight_amount, t.total_amount, t.meets_min_order
      FROM core.proposal_versions AS v
      JOIN core.proposals AS p ON p.id = v.proposal_id
      JOIN core.proposal_version_status AS s ON s.proposal_version_id = v.id
      JOIN core.proposal_version_totals AS t ON t.proposal_version_id = v.id
     WHERE v.created_at <= {NOW}
    """,
    f"""
    CREATE VIEW replenishment_view.proposal_item_lines WITH (security_barrier) AS
    SELECT l.proposal_item_id, l.proposal_version_id, l.line_no, l.product_id,
           l.offer_id, l.policy_run_id, l.proposed_packs, l.pack_size, l.qty,
           l.unit_price, l.line_amount, l.promised_on, i.rationale, i.assumptions
      FROM core.proposal_item_lines AS l
      JOIN core.proposal_items AS i ON i.id = l.proposal_item_id
      JOIN core.proposal_versions AS v ON v.id = l.proposal_version_id
     WHERE v.created_at <= {NOW}
    """,
)

# A leitura vem dos privilégios padrão da migração 0003; aqui só a escrita.
# Decisões entram pela aprovação humana (ou pelo aprovador simulado), nunca
# por ferramenta de agente: os agentes não escrevem em core.
GRANTS = (
    """
    GRANT INSERT ON core.proposals, core.proposal_versions, core.proposal_items,
                    core.proposal_item_alternatives, core.approval_decisions
       TO merc_domain
    """,
)

DOWNGRADE = (
    "DROP VIEW replenishment_view.proposal_item_lines",
    "DROP VIEW replenishment_view.proposal_versions",
    "DROP VIEW core.proposal_version_status",
    "DROP VIEW core.proposal_version_totals",
    "DROP VIEW core.proposal_item_lines",
    "DROP TABLE core.approval_decisions",
    "DROP TABLE core.proposal_item_alternatives",
    "DROP TABLE core.proposal_items",
    "DROP TABLE core.proposal_versions",
    "DROP TABLE core.proposals",
    "DROP FUNCTION core.check_decision()",
    "DROP FUNCTION core.check_item_alternative()",
    "DROP FUNCTION core.check_proposal_item()",
    "DROP FUNCTION core.check_new_version()",
    "DROP FUNCTION core.item_matches_version()",
    "DROP FUNCTION core.version_matches_items()",
    "DROP FUNCTION core.require_version_hash(bigint)",
    "DROP FUNCTION core.proposal_content_hash(bigint)",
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


PROTECTIONS = tuple(
    statement
    for table in (
        "core.proposals",
        "core.proposal_versions",
        "core.proposal_items",
        "core.proposal_item_alternatives",
        "core.approval_decisions",
    )
    for statement in _immutable(table)
)


def upgrade() -> None:
    for statement in (*TABLES, *FUNCTIONS, *TRIGGERS, *VIEWS, *PROTECTIONS, *GRANTS):
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
