"""Fornecimento: cotações, mensagens dos fornecedores e ofertas.

A loja pede preço e prazo (cotação), o fornecedor responde em texto livre
(mensagem) e a resposta vira uma oferta com números conferidos: preço por
unidade, data prometida, validade e um veredito. A oferta guarda a mensagem
de origem; o agente de reposição vê só a oferta, nunca o texto (quarentena).
O status da cotação é derivado: respondida, vencida ou aberta.

Modelo: docs/database/30-purchasing.md (seções 2 e 3.1).
Revisão: 0006
Anterior: 0005
"""

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | None = None
depends_on: str | None = None

# O "agora" da loja é lido direto da tabela: uma função chamada dentro de uma
# view roda com os privilégios de quem consulta, e o agente não lê core.
NOW = "(SELECT current_at FROM core.store_clock WHERE id = 1)"

TABLES = (
    """
    CREATE TABLE core.quote_requests (
        id                bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        store_id          bigint      NOT NULL REFERENCES core.stores (id),
        supplier_id       bigint      NOT NULL REFERENCES core.suppliers (id),
        external_ref      text        NOT NULL UNIQUE,
        requested_by_kind text        NOT NULL
                          CHECK (requested_by_kind IN ('POLICY', 'AGENT', 'HUMAN')),
        requested_at      timestamptz NOT NULL,
        reply_deadline_at timestamptz NOT NULL,
        UNIQUE (id, supplier_id),
        CONSTRAINT quote_requests_deadline_check
            CHECK (reply_deadline_at > requested_at)
    )
    """,
    "COMMENT ON TABLE core.quote_requests IS 'Pedido de preço e prazo a um fornecedor'",
    """
    CREATE TABLE core.quote_request_items (
        id               bigint  GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        quote_request_id bigint  NOT NULL REFERENCES core.quote_requests (id),
        line_no          integer NOT NULL CHECK (line_no > 0),
        product_id       bigint  NOT NULL REFERENCES core.products (id),
        needed_qty       integer NOT NULL CHECK (needed_qty > 0),
        needed_by_on     date,
        UNIQUE (quote_request_id, line_no),
        UNIQUE (quote_request_id, product_id)
    )
    """,
    "COMMENT ON TABLE core.quote_request_items IS 'Produto, quantidade e data cotados'",
    """
    CREATE TABLE core.supplier_messages (
        id                  bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        supplier_id         bigint      NOT NULL REFERENCES core.suppliers (id),
        direction           text        NOT NULL
                            CHECK (direction IN ('OUTBOUND', 'INBOUND')),
        quote_request_id    bigint,
        external_message_id text        NOT NULL UNIQUE,
        body                text        NOT NULL,
        occurred_at         timestamptz NOT NULL,
        recorded_at         timestamptz NOT NULL,
        CHECK (recorded_at >= occurred_at),
        FOREIGN KEY (quote_request_id, supplier_id)
            REFERENCES core.quote_requests (id, supplier_id)
    )
    """,
    "COMMENT ON TABLE core.supplier_messages IS 'Texto trocado com o fornecedor'",
    """
    CREATE TABLE core.offers (
        id                    bigint        GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        supplier_product_id   bigint        NOT NULL
                              REFERENCES core.supplier_products (id),
        quote_request_item_id bigint        REFERENCES core.quote_request_items (id),
        source_message_id     bigint        NOT NULL
                              REFERENCES core.supplier_messages (id),
        unit_price            numeric(12,4) NOT NULL CHECK (unit_price > 0),
        available_qty         integer       CHECK (available_qty >= 0),
        promised_on           date,
        valid_until           timestamptz   NOT NULL,
        verdict               text          NOT NULL
                              CHECK (verdict IN ('VALID', 'AMBIGUOUS', 'REJECTED')),
        verdict_notes         text,
        supersedes_offer_id   bigint        UNIQUE REFERENCES core.offers (id),
        created_at            timestamptz   NOT NULL,
        -- Uma mensagem gera no máximo uma oferta por item: reprocessar a
        -- mesma resposta não duplica a oferta.
        UNIQUE (source_message_id, supplier_product_id),
        CONSTRAINT offers_notes_check
            CHECK (verdict = 'VALID' OR verdict_notes IS NOT NULL),
        CONSTRAINT offers_validity_check CHECK (valid_until > created_at)
    )
    """,
    "COMMENT ON TABLE core.offers IS 'Oferta normalizada a partir de uma mensagem'",
    "CREATE INDEX ON core.supplier_messages (quote_request_id)",
    "CREATE INDEX ON core.offers (quote_request_item_id)",
    "CREATE INDEX ON core.offers (supplier_product_id, valid_until)",
)

FUNCTIONS = (
    """
    CREATE FUNCTION core.check_offer_origin() RETURNS trigger
    LANGUAGE plpgsql AS $$
    DECLARE
        item_supplier   bigint;
        item_product    bigint;
        source_supplier bigint;
        source_inbound  boolean;
        source_recorded timestamptz;
    BEGIN
        SELECT supplier_id, product_id INTO item_supplier, item_product
          FROM core.supplier_products WHERE id = NEW.supplier_product_id;
        SELECT supplier_id, direction = 'INBOUND', recorded_at
          INTO source_supplier, source_inbound, source_recorded
          FROM core.supplier_messages WHERE id = NEW.source_message_id;
        IF NOT source_inbound OR source_supplier <> item_supplier THEN
            RAISE EXCEPTION 'oferta sem mensagem recebida do próprio fornecedor'
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.created_at < source_recorded THEN
            RAISE EXCEPTION 'oferta anterior à mensagem que a originou'
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.quote_request_item_id IS NOT NULL AND NOT EXISTS (
            SELECT 1
              FROM core.quote_request_items AS i
              JOIN core.quote_requests AS q ON q.id = i.quote_request_id
             WHERE i.id = NEW.quote_request_item_id
               AND i.product_id = item_product
               AND q.supplier_id = item_supplier
        ) THEN
            RAISE EXCEPTION 'oferta de outro produto ou fornecedor que o item cotado'
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.supersedes_offer_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM core.offers
             WHERE id = NEW.supersedes_offer_id
               AND supplier_product_id = NEW.supplier_product_id
        ) THEN
            RAISE EXCEPTION 'a oferta substituída é de outro item de fornecedor'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END;
    $$
    """,
)

TRIGGERS = (
    """
    CREATE TRIGGER check_offer_origin BEFORE INSERT ON core.offers
        FOR EACH ROW EXECUTE FUNCTION core.check_offer_origin()
    """,
    """
    CREATE TRIGGER require_available_record BEFORE INSERT ON core.supplier_messages
        FOR EACH ROW EXECUTE FUNCTION core.require_available_record()
    """,
)

VIEWS = (
    f"""
    CREATE VIEW core.quote_request_status AS
    SELECT q.id AS quote_request_id,
           CASE
               WHEN EXISTS (
                   SELECT 1 FROM core.supplier_messages AS m
                    WHERE m.quote_request_id = q.id
                      AND m.direction = 'INBOUND'
                      AND m.recorded_at <= {NOW}
               ) THEN 'ANSWERED'
               WHEN q.reply_deadline_at <= {NOW} THEN 'EXPIRED'
               ELSE 'OPEN'
           END AS status
      FROM core.quote_requests AS q
    """,
    f"""
    CREATE VIEW replenishment_view.quote_requests WITH (security_barrier) AS
    SELECT q.id, q.store_id, q.supplier_id, q.external_ref, q.requested_by_kind,
           q.requested_at, q.reply_deadline_at, s.status
      FROM core.quote_requests AS q
      JOIN core.quote_request_status AS s ON s.quote_request_id = q.id
     WHERE q.requested_at <= {NOW}
    """,
    f"""
    CREATE VIEW replenishment_view.quote_request_items WITH (security_barrier) AS
    SELECT i.id, i.quote_request_id, i.line_no, i.product_id, i.needed_qty,
           i.needed_by_on
      FROM core.quote_request_items AS i
      JOIN core.quote_requests AS q ON q.id = i.quote_request_id
     WHERE q.requested_at <= {NOW}
    """,
    # Só campos tipados: nem o texto da mensagem nem as notas do veredito, que
    # podem repetir o que o fornecedor escreveu.
    f"""
    CREATE VIEW replenishment_view.offers WITH (security_barrier) AS
    SELECT o.id, o.supplier_product_id, o.quote_request_item_id, o.unit_price,
           o.available_qty, o.promised_on, o.valid_until, o.verdict,
           o.supersedes_offer_id, o.created_at,
           EXISTS (
               SELECT 1 FROM core.offers AS n
                WHERE n.supersedes_offer_id = o.id AND n.created_at <= {NOW}
           ) AS superseded
      FROM core.offers AS o
     WHERE o.created_at <= {NOW}
    """,
    f"""
    CREATE VIEW supplier_view.quote_requests WITH (security_barrier) AS
    SELECT q.id, q.store_id, q.supplier_id, q.external_ref, q.requested_at,
           q.reply_deadline_at, s.status
      FROM core.quote_requests AS q
      JOIN core.quote_request_status AS s ON s.quote_request_id = q.id
     WHERE q.requested_at <= {NOW}
    """,
    f"""
    CREATE VIEW supplier_view.quote_request_items WITH (security_barrier) AS
    SELECT i.id, i.quote_request_id, i.line_no, i.product_id, i.needed_qty,
           i.needed_by_on
      FROM core.quote_request_items AS i
      JOIN core.quote_requests AS q ON q.id = i.quote_request_id
     WHERE q.requested_at <= {NOW}
    """,
    f"""
    CREATE VIEW supplier_view.supplier_messages WITH (security_barrier) AS
    SELECT id, supplier_id, direction, quote_request_id, external_message_id,
           body, occurred_at, recorded_at
      FROM core.supplier_messages
     WHERE recorded_at <= {NOW}
    """,
    f"""
    CREATE VIEW supplier_view.offers WITH (security_barrier) AS
    SELECT id, supplier_product_id, quote_request_item_id, source_message_id,
           unit_price, available_qty, promised_on, valid_until, verdict,
           verdict_notes, supersedes_offer_id, created_at
      FROM core.offers
     WHERE created_at <= {NOW}
    """,
)

# A leitura vem dos privilégios padrão da migração 0003; aqui só a escrita.
GRANTS = (
    """
    GRANT INSERT ON core.quote_requests, core.quote_request_items,
                    core.supplier_messages, core.offers
       TO merc_domain
    """,
)

DOWNGRADE = (
    "DROP VIEW supplier_view.offers",
    "DROP VIEW supplier_view.supplier_messages",
    "DROP VIEW supplier_view.quote_request_items",
    "DROP VIEW supplier_view.quote_requests",
    "DROP VIEW replenishment_view.offers",
    "DROP VIEW replenishment_view.quote_request_items",
    "DROP VIEW replenishment_view.quote_requests",
    "DROP VIEW core.quote_request_status",
    "DROP TABLE core.offers",
    "DROP TABLE core.supplier_messages",
    "DROP TABLE core.quote_request_items",
    "DROP TABLE core.quote_requests",
    "DROP FUNCTION core.check_offer_origin()",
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
        "core.quote_requests",
        "core.quote_request_items",
        "core.supplier_messages",
        "core.offers",
    )
    for statement in _immutable(table)
)


def upgrade() -> None:
    for statement in (*TABLES, *FUNCTIONS, *TRIGGERS, *VIEWS, *PROTECTIONS, *GRANTS):
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
