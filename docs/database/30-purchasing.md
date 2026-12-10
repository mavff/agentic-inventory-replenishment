# Política, cotações e compras (incrementos 3, 4 e 6)

> **Desenho-alvo, níveis lógico e físico.** Detalha as entidades de política e compras da [visão geral](00-overview.md), no schema `core`. O estado real está no [README](../../README.md). ✅ marca o que já existe nas migrações 0005 (política), 0006 (cotações e ofertas) e 0007 (propostas e aprovações).

**Contextos do domínio.** As tabelas desta área pertencem a três contextos do [modelo de domínio](../domain-model.md). Elas ficam juntas neste arquivo porque se ligam por chaves estrangeiras e entram nos mesmos incrementos.

| Contexto | Pacote | Relações |
|---|---|---|
| Reposição | `replenishment` | STORE_POLICIES, PRODUCT_POLICIES, POLICY_RUNS |
| Fornecimento | `sourcing` | QUOTE_REQUESTS, QUOTE_REQUEST_ITEMS, SUPPLIER_MESSAGES, OFFERS, SUPPLIER_DOCUMENTS, DOCUMENT_CHUNKS; também SUPPLIERS, SUPPLIER_TERMS e SUPPLIER_PRODUCTS, descritas em [10-store-inventory.md](10-store-inventory.md) |
| Compras | `purchasing` | PROPOSALS, PROPOSAL_VERSIONS, PROPOSAL_ITEMS, PROPOSAL_ITEM_ALTERNATIVES, APPROVAL_DECISIONS, EXECUTION_ATTEMPTS, PURCHASE_ORDERS, PO_LINES, PO_CONFIRMATIONS, RECEIPTS, RECEIPT_LINES, PO_CHANGE_REQUESTS |

## 1. Regras desta área

| # | Regra | Fonte | Status |
|---|---|---|---|
| P1 | Ofertas são imutáveis; negociação ou esclarecimento gera uma nova oferta que substitui a anterior. | requisitos, Cotação (R14) | ✅ 0006 |
| P2 | Frete, frete grátis e pedido mínimo vêm de `supplier_terms`; uma cotação com condição diferente é marcada como divergente. | R21; requisitos: "mostre condições divergentes" | proposta |
| P3 | O status de cotação, proposta e pedido é derivado dos fatos, nunca editado. | DB12 abaixo | cotação ✅ 0006; proposta ✅ 0007 |
| P4 | Uma versão de proposta tem no máximo um item por produto. | consolidação por fornecedor (R11) | ✅ 0007 |
| P5 | Qualquer mudança de preço, quantidade ou prazo depois da aprovação exige nova versão (tolerância zero no piloto). | requisitos, Cotação (R12) | ✅ 0007, pelo hash dos itens |
| P6 | Toda tentativa de executar uma aprovação é registrada, inclusive as repetidas. | mede ações duplicadas (avaliação) | proposta |
| P7 | A quantidade aceita em um recebimento nunca passa do pendente da linha do pedido. | R10 | proposta |
| P8 | Uma versão já decidida não pode ser substituída; editar uma versão pendente cria a próxima. | R11, R12 | ✅ 0007 |

Nova decisão de modelagem:

| # | Decisão | Motivo |
|---|---|---|
| DB12 | Status, totais, quantidades pedidas e ocorrências são relações derivadas (views) dos fatos; não existe coluna de status atualizável. | evita anomalia de atualização: o status não pode divergir dos fatos que o determinam |

## 2. Modelo lógico

Mesma notação de [10-store-inventory.md](10-store-inventory.md#2-modelo-lógico).

| Relação | CK | Chaves estrangeiras |
|---|---|---|
| STORE_POLICIES(**id**, *store_id*, valid_from, review_period_days, review_weekday, service_level, max_coverage_days, weekly_budget_amount, margin_floor_rate, loss_limit_rate) ✅² | {id}, {store_id, valid_from} | store_id → STORES |
| PRODUCT_POLICIES(**id**, *store_id*, *product_id*, valid_from, max_on_hand_qty, service_level_override, is_mandatory) | {id}, {store_id, product_id, valid_from} | store_id → STORES; product_id → PRODUCTS |
| POLICY_RUNS(**id**, *store_id*, *product_id*, *supplier_id*, policy_version, computed_at, review_period_days, service_level, z_value, demand_window_days, available_days, mean_daily_demand, std_daily_demand, lead_time_days, lead_time_std_days, safety_stock, target_level, on_hand_qty, on_order_qty, committed_qty, inventory_position, net_need_qty, stockout_risk_on, lost_units_if_wait) ✅ | {id} | store_id → STORES; product_id → PRODUCTS; supplier_id → SUPPLIERS |
| QUOTE_REQUESTS(**id**, *store_id*, *supplier_id*, external_ref, requested_by_kind, requested_at, reply_deadline_at) ✅ | {id}, {external_ref} | store_id → STORES; supplier_id → SUPPLIERS |
| QUOTE_REQUEST_ITEMS(**id**, *quote_request_id*, line_no, *product_id*, needed_qty, needed_by_on) ✅ | {id}, {quote_request_id, line_no}, {quote_request_id, product_id} | quote_request_id → QUOTE_REQUESTS; product_id → PRODUCTS |
| SUPPLIER_MESSAGES(**id**, *supplier_id*, direction, *quote_request_id*, *purchase_order_id*, external_message_id, body, occurred_at, recorded_at) ✅³ | {id}, {external_message_id} | supplier_id → SUPPLIERS; (quote_request_id, supplier_id) → QUOTE_REQUESTS(id, supplier_id); (purchase_order_id, supplier_id) → PURCHASE_ORDERS(id, supplier_id) |
| OFFERS(**id**, *supplier_product_id*, *quote_request_item_id*, *source_message_id*, *source_document_id*, unit_price, available_qty, promised_on, valid_until, verdict, verdict_notes, *supersedes_offer_id*, created_at) ✅⁴ | {id}, {source_message_id, supplier_product_id}, {supersedes_offer_id}¹ | supplier_product_id → SUPPLIER_PRODUCTS; quote_request_item_id → QUOTE_REQUEST_ITEMS; source_message_id → SUPPLIER_MESSAGES; source_document_id → SUPPLIER_DOCUMENTS; supersedes_offer_id → OFFERS |
| PROPOSALS(**id**, code, external_ref, *store_id*, *supplier_id*, created_at) ✅ | {id}, {code}, {external_ref} | store_id → STORES; supplier_id → SUPPLIERS |
| PROPOSAL_VERSIONS(**id**, *proposal_id*, version_no, *supersedes_version_id*, author_kind, author_ref, content_hash, note, created_at) ✅ | {id}, {proposal_id, version_no}, {supersedes_version_id}¹ | proposal_id → PROPOSALS; supersedes_version_id → PROPOSAL_VERSIONS |
| PROPOSAL_ITEMS(**id**, *proposal_version_id*, line_no, *product_id*, *offer_id*, *policy_run_id*, proposed_packs, rationale, assumptions) ✅ | {id}, {proposal_version_id, line_no}, {proposal_version_id, product_id} | proposal_version_id → PROPOSAL_VERSIONS; product_id → PRODUCTS; offer_id → OFFERS; policy_run_id → POLICY_RUNS |
| PROPOSAL_ITEM_ALTERNATIVES(***proposal_item_id***, ***offer_id***, reason_not_chosen) ✅ | {proposal_item_id, offer_id} | proposal_item_id → PROPOSAL_ITEMS; offer_id → OFFERS |
| APPROVAL_DECISIONS(**id**, *proposal_version_id*, approved_content_hash, decision, decided_by, decided_at, comment) ✅ | {id}, {proposal_version_id} | (proposal_version_id, approved_content_hash) → PROPOSAL_VERSIONS(id, content_hash) |
| EXECUTION_ATTEMPTS(**id**, *approval_decision_id*, attempted_at, outcome, blocked_reason, *purchase_order_id*) | {id} | approval_decision_id → APPROVAL_DECISIONS; purchase_order_id → PURCHASE_ORDERS |
| PURCHASE_ORDERS(**id**, code, *approval_decision_id*, *store_id*, *supplier_id*, issued_at) | {id}, {code}, {approval_decision_id} | approval_decision_id → APPROVAL_DECISIONS; store_id → STORES; supplier_id → SUPPLIERS |
| PO_LINES(**id**, *purchase_order_id*, line_no, *proposal_item_id*) | {id}, {purchase_order_id, line_no}, {proposal_item_id} | purchase_order_id → PURCHASE_ORDERS; proposal_item_id → PROPOSAL_ITEMS |
| PO_CONFIRMATIONS(**id**, *po_line_id*, *source_message_id*, confirmed_qty, expected_on, occurred_at, recorded_at) | {id}, {po_line_id, source_message_id} | po_line_id → PO_LINES; source_message_id → SUPPLIER_MESSAGES |
| RECEIPTS(**id**, *purchase_order_id*, external_ref, occurred_at, recorded_at) | {id}, {external_ref} | purchase_order_id → PURCHASE_ORDERS |
| RECEIPT_LINES(**id**, *receipt_id*, *purchase_order_id*, line_no, *po_line_id*, accepted_qty, damaged_qty) | {id}, {receipt_id, line_no} | (receipt_id, purchase_order_id) → RECEIPTS(id, purchase_order_id); (po_line_id, purchase_order_id) → PO_LINES(id, purchase_order_id) |
| PO_CHANGE_REQUESTS(**id**, *po_line_id*, kind, qty, *substitute_offer_id*, reason, requested_by, requested_at, decision, decided_by, decided_at) | {id} | po_line_id → PO_LINES; substitute_offer_id → OFFERS |
| SUPPLIER_DOCUMENTS(**id**, *supplier_id*, kind, title, version_label, valid_from, source_ref, body, received_at) | {id} | supplier_id → SUPPLIERS |
| DOCUMENT_CHUNKS(**id**, *document_id*, chunk_no, content) | {id}, {document_id, chunk_no} | document_id → SUPPLIER_DOCUMENTS |

¹ Chave candidata só entre os valores não nulos.

² Já criada só com `review_period_days`, `review_weekday` e `service_level`. As outras colunas e PRODUCT_POLICIES entram com as regras que as usarem (orçamento, margem, cobertura, perdas e exceções por produto).

³ Já criada sem `purchase_order_id`, que entra com os pedidos de compra (B2).

⁴ Já criada sem `source_document_id` (incremento 6): por ora toda oferta vem de uma mensagem.

### 2.1 Dependências funcionais e formas normais

1. **Não guardar o que se deriva (DB12).** Quantidade pedida (`proposed_packs × pack_size`), preço (da oferta, imutável), totais e frete (das condições vigentes), status e ocorrências são calculados em views. Guardá-los criaria dependências entre atributos não-chave e anomalias de atualização.
2. **Chave propagada com garantia declarativa.** `receipt_lines.purchase_order_id` repete o pedido do recebimento, mas duas FKs compostas obrigam o recebimento e a linha do pedido a pertencerem ao **mesmo** pedido. Sem essa coluna, a regra só caberia em trigger. Pelo mesmo motivo, `supplier_messages.supplier_id` entra nas FKs compostas para a cotação e o pedido.
3. **`approval_decisions` referencia o par (versão, hash).** A FK composta garante que a decisão aprovou exatamente o conteúdo exibido (R12): um hash diferente é recusado pelo banco. E o hash não é só confiado à aplicação: no COMMIT, o banco o recalcula a partir dos itens (linha, produto, oferta e caixas, função `core.proposal_content_hash`) e recusa a versão se não bater, inclusive quando um item é acrescentado depois.
4. **`policy_runs` é um instantâneo de evidência.** Guarda as entradas e as saídas do cálculo como foram mostradas ao aprovador. A dependência entradas → saídas é intencional: o registro prova o que foi calculado com aquela `policy_version`, mesmo que a fórmula mude depois. Um teste recalcula as saídas a partir das entradas.
5. **Redundâncias conferidas por trigger:** `proposal_items.product_id` (do produto da oferta, necessário para a chave {versão, produto}) e `purchase_orders.store_id`/`supplier_id` (os da proposta aprovada).
6. **`search_vector` não é atributo de base:** depende de `content` e, no físico, é coluna gerada.

Com isso, as relações de base estão em BCNF; os desvios intencionais estão listados acima e protegidos por restrições.

## 3. Modelo físico

Schema `core`. Tabelas de [10-store-inventory.md](10-store-inventory.md) aparecem sem colunas.

### 3.1 Política, cotações, ofertas e documentos

```mermaid
erDiagram
    store_policies {
        bigint id PK
        bigint store_id FK
        timestamptz valid_from "único por loja"
        integer review_period_days "R, ex. 7"
        smallint review_weekday "1 a 7, segunda = 1"
        numeric service_level "de 0,5 a 1, ex. 0.950"
        integer max_coverage_days "futuro: teto de cobertura"
        numeric weekly_budget_amount "futuro: numeric 12,2"
        numeric margin_floor_rate "futuro: ex. 0.18"
        numeric loss_limit_rate "futuro: ex. 0.02"
    }
    product_policies {
        bigint id PK
        bigint store_id FK
        bigint product_id FK
        timestamptz valid_from "único por loja e produto"
        integer max_on_hand_qty "espaço"
        numeric service_level_override "opcional"
        boolean is_mandatory "sortimento obrigatório"
    }
    policy_runs {
        bigint id PK
        bigint store_id FK
        bigint product_id FK
        bigint supplier_id FK "fornecedor cujo prazo foi usado"
        text policy_version
        timestamptz computed_at
        integer review_period_days
        numeric service_level
        numeric z_value
        integer demand_window_days
        integer available_days "dias com estoque usados na média"
        numeric mean_daily_demand
        numeric std_daily_demand
        integer lead_time_days "dias corridos para o pedido de hoje"
        numeric lead_time_std_days
        numeric safety_stock
        integer target_level "S"
        integer on_hand_qty
        integer on_order_qty
        integer committed_qty
        integer inventory_position
        integer net_need_qty "maior ou igual a 0"
        date stockout_risk_on "nulo se não há risco no horizonte"
        numeric lost_units_if_wait "esperado, 2 casas: efeito de esperar"
    }
    quote_requests {
        bigint id PK
        bigint store_id FK
        bigint supplier_id FK
        text external_ref UK
        text requested_by_kind "POLICY, AGENT ou HUMAN"
        timestamptz requested_at
        timestamptz reply_deadline_at
    }
    quote_request_items {
        bigint id PK
        bigint quote_request_id FK
        integer line_no "único por cotação"
        bigint product_id FK
        integer needed_qty "maior que 0"
        date needed_by_on
    }
    supplier_messages {
        bigint id PK
        bigint supplier_id FK
        text direction "OUTBOUND ou INBOUND"
        bigint quote_request_id FK "opcional"
        bigint purchase_order_id FK "opcional"
        text external_message_id UK "deduplica reenvios"
        text body "texto bruto, só em supplier_view"
        timestamptz occurred_at
        timestamptz recorded_at
    }
    offers {
        bigint id PK
        bigint supplier_product_id FK
        bigint quote_request_item_id FK "opcional"
        bigint source_message_id FK "fonte, arco exclusivo"
        bigint source_document_id FK "fonte, arco exclusivo"
        numeric unit_price "numeric 12,4, por unidade"
        integer available_qty "opcional"
        date promised_on "opcional, senão prazo das condições"
        timestamptz valid_until
        text verdict "VALID, AMBIGUOUS ou REJECTED"
        text verdict_notes
        bigint supersedes_offer_id FK "negociação ou esclarecimento"
        timestamptz created_at
    }
    supplier_documents {
        bigint id PK
        bigint supplier_id FK
        text kind "TERMS, CATALOG, PACKAGING ou DELIVERY"
        text title
        text version_label
        timestamptz valid_from
        text source_ref
        text body
        timestamptz received_at
    }
    document_chunks {
        bigint id PK
        bigint document_id FK
        integer chunk_no "único por documento"
        text content
        tsvector search_vector "gerada, dicionário português"
    }
    stores ||--o{ store_policies : "store_id"
    stores ||--o{ product_policies : "store_id"
    products ||--o{ product_policies : "product_id"
    stores ||..o{ policy_runs : "store_id"
    products ||..o{ policy_runs : "product_id"
    suppliers ||..o{ policy_runs : "supplier_id"
    stores ||..o{ quote_requests : "store_id"
    suppliers ||..o{ quote_requests : "supplier_id"
    quote_requests ||--|{ quote_request_items : "quote_request_id"
    products ||..o{ quote_request_items : "product_id"
    suppliers ||..o{ supplier_messages : "supplier_id"
    quote_requests |o..o{ supplier_messages : "quote_request_id"
    supplier_products ||..o{ offers : "supplier_product_id"
    quote_request_items |o..o{ offers : "quote_request_item_id"
    supplier_messages |o..o{ offers : "source_message_id"
    supplier_documents |o..o{ offers : "source_document_id"
    offers |o..o{ offers : "supersedes_offer_id"
    suppliers ||..o{ supplier_documents : "supplier_id"
    supplier_documents ||--|{ document_chunks : "document_id"
```

Já existem `store_policies` (sem as colunas marcadas como futuro), `policy_runs`, `quote_requests`, `quote_request_items`, `supplier_messages` (sem `purchase_order_id`) e `offers` (sem `source_document_id`); `product_policies` ainda não. `supplier_documents`, `document_chunks` e a coluna `offers.source_document_id` entram no incremento 6; a coluna de embeddings do RAG híbrido, no incremento 8.

### 3.2 Propostas, aprovações, pedidos e recebimentos

```mermaid
erDiagram
    proposals {
        bigint id PK
        text code UK "gerada, ex. PR-0012"
        text external_ref UK "idempotência"
        bigint store_id FK
        bigint supplier_id FK
        timestamptz created_at
    }
    proposal_versions {
        bigint id PK
        bigint proposal_id FK
        integer version_no "único por proposta"
        bigint supersedes_version_id FK "versão anterior"
        text author_kind "POLICY, AGENT ou HUMAN"
        text author_ref
        text content_hash "SHA-256 do conteúdo"
        text note
        timestamptz created_at
    }
    proposal_items {
        bigint id PK
        bigint proposal_version_id FK
        integer line_no
        bigint product_id FK "um item por produto"
        bigint offer_id FK
        bigint policy_run_id FK
        integer proposed_packs "maior que 0"
        text rationale "justificativa em pt-BR"
        text assumptions "premissas e incertezas"
    }
    proposal_item_alternatives {
        bigint proposal_item_id PK, FK
        bigint offer_id PK, FK
        text reason_not_chosen
    }
    approval_decisions {
        bigint id PK
        bigint proposal_version_id FK, UK
        text approved_content_hash FK "igual ao da versão"
        text decision "APPROVED ou REJECTED"
        text decided_by
        timestamptz decided_at
        text comment
    }
    execution_attempts {
        bigint id PK
        bigint approval_decision_id FK
        timestamptz attempted_at
        text outcome "EXECUTED, ALREADY_EXECUTED ou BLOCKED"
        text blocked_reason "preço, validade, disponibilidade ou concorrência"
        bigint purchase_order_id FK "nulo se BLOCKED"
    }
    purchase_orders {
        bigint id PK
        text code UK "gerada, ex. PO-0013"
        bigint approval_decision_id FK, UK "idempotência"
        bigint store_id FK
        bigint supplier_id FK
        timestamptz issued_at
    }
    po_lines {
        bigint id PK
        bigint purchase_order_id FK
        integer line_no
        bigint proposal_item_id FK, UK
    }
    po_confirmations {
        bigint id PK
        bigint po_line_id FK
        bigint source_message_id FK "único com a linha"
        integer confirmed_qty "maior ou igual a 0"
        date expected_on
        timestamptz occurred_at
        timestamptz recorded_at
    }
    receipts {
        bigint id PK
        bigint purchase_order_id FK
        text external_ref UK
        timestamptz occurred_at
        timestamptz recorded_at
    }
    receipt_lines {
        bigint id PK
        bigint receipt_id FK
        bigint purchase_order_id FK "garante o mesmo pedido"
        integer line_no
        bigint po_line_id FK
        integer accepted_qty "maior ou igual a 0"
        integer damaged_qty "maior ou igual a 0"
    }
    po_change_requests {
        bigint id PK
        bigint po_line_id FK
        text kind "CANCEL_REMAINDER ou ACCEPT_SUBSTITUTE"
        integer qty "maior que 0"
        bigint substitute_offer_id FK "só em ACCEPT_SUBSTITUTE"
        text reason
        text requested_by
        timestamptz requested_at
        text decision "APPROVED ou REJECTED, preenchida uma vez"
        text decided_by
        timestamptz decided_at
    }
    stores ||..o{ proposals : "store_id"
    suppliers ||..o{ proposals : "supplier_id"
    proposals ||--|{ proposal_versions : "proposal_id"
    proposal_versions |o..o| proposal_versions : "supersedes_version_id"
    proposal_versions ||--|{ proposal_items : "proposal_version_id"
    products ||..o{ proposal_items : "product_id"
    offers ||..o{ proposal_items : "offer_id"
    policy_runs ||..o{ proposal_items : "policy_run_id"
    proposal_items ||--o{ proposal_item_alternatives : "proposal_item_id"
    offers ||--o{ proposal_item_alternatives : "offer_id"
    proposal_versions ||--o| approval_decisions : "proposal_version_id"
    approval_decisions ||..o{ execution_attempts : "approval_decision_id"
    approval_decisions ||..o| purchase_orders : "approval_decision_id"
    purchase_orders |o..o{ execution_attempts : "purchase_order_id"
    stores ||..o{ purchase_orders : "store_id"
    suppliers ||..o{ purchase_orders : "supplier_id"
    purchase_orders ||--|{ po_lines : "purchase_order_id"
    proposal_items ||..o| po_lines : "proposal_item_id"
    po_lines ||..o{ po_confirmations : "po_line_id"
    supplier_messages ||..o{ po_confirmations : "source_message_id"
    purchase_orders |o..o{ supplier_messages : "purchase_order_id"
    purchase_orders ||..o{ receipts : "purchase_order_id"
    receipts ||--|{ receipt_lines : "receipt_id"
    po_lines ||..o{ receipt_lines : "po_line_id"
    receipt_lines |o..o| stock_movements : "receipt_line_id"
    po_lines ||..o{ po_change_requests : "po_line_id"
    offers |o..o{ po_change_requests : "substitute_offer_id"
```

Já existem `proposals`, `proposal_versions`, `proposal_items`, `proposal_item_alternatives` e `approval_decisions` (migração 0007). No incremento 3, o ledger ganha o tipo `RECEIPT` com a coluna `stock_movements.receipt_line_id` (única); o custo unitário do recebimento é o preço da oferta. O simulador ganha o tipo físico `DELIVERY`. `po_change_requests` entra no incremento 4.

### 3.3 Restrições declarativas

| Tabela | Restrição | Garante |
|---|---|---|
| `store_policies` ✅ | `UNIQUE (store_id, valid_from)`; `review_period_days > 0`; `review_weekday BETWEEN 1 AND 7`; `service_level >= 0.5 AND service_level < 1` (abaixo de 50% o z fica negativo); taxas entre 0 e 1; valores `>= 0` | R16 |
| `product_policies` | `UNIQUE (store_id, product_id, valid_from)`; `max_on_hand_qty > 0`; `service_level_override` nulo ou entre 0 e 1 | R16 |
| `policy_runs` ✅ | `inventory_position = on_hand_qty + on_order_qty - committed_qty`; `net_need_qty = GREATEST(0, target_level - inventory_position)`; `available_days BETWEEN 0 AND demand_window_days`; `lost_units_if_wait = 0 OR stockout_risk_on IS NOT NULL` | coerência interna do instantâneo |
| `quote_requests` ✅ | `UNIQUE (external_ref)`; `UNIQUE (id, supplier_id)`; `reply_deadline_at > requested_at`; `requested_by_kind IN ('POLICY','AGENT','HUMAN')` | alvo da FK composta das mensagens |
| `quote_request_items` ✅ | `UNIQUE (quote_request_id, line_no)`; `UNIQUE (quote_request_id, product_id)`; `needed_qty > 0` | um item por produto na cotação |
| `supplier_messages` ✅ | `UNIQUE (external_message_id)`; `direction IN ('OUTBOUND','INBOUND')`; `recorded_at >= occurred_at`; `num_nonnulls(quote_request_id, purchase_order_id) <= 1` (no B2) | deduplicação (R12); mensagem ligada a no máximo um assunto |
| `offers` ✅ | `num_nonnulls(source_message_id, source_document_id) = 1` (por ora, `source_message_id NOT NULL`); `UNIQUE (source_message_id, supplier_product_id)`; `UNIQUE (supersedes_offer_id)`; `unit_price > 0`; `available_qty IS NULL OR available_qty >= 0`; `verdict IN ('VALID','AMBIGUOUS','REJECTED')`; `verdict = 'VALID' OR verdict_notes IS NOT NULL`; `valid_until > created_at` | origem sempre preservada (R14); reprocessar a mesma resposta não duplica a oferta; substituição em cadeia linear; recusa e ambiguidade explicadas |
| `proposals` ✅ | `UNIQUE (code)`, gerado do id (`PR-0001`); `UNIQUE (external_ref)` | reenvio da mesma proposta não a duplica |
| `proposal_versions` ✅ | `UNIQUE (proposal_id, version_no)`; `UNIQUE (supersedes_version_id)`; `UNIQUE (id, content_hash)`; `version_no >= 1`; `(version_no = 1) = (supersedes_version_id IS NULL)`; `content_hash` com 64 dígitos hexadecimais; `author_kind IN ('POLICY','AGENT','HUMAN')` | cadeia linear de versões; alvo da FK da decisão |
| `proposal_items` ✅ | `UNIQUE (proposal_version_id, line_no)`; `UNIQUE (proposal_version_id, product_id)`; `proposed_packs > 0`; `policy_run_id` opcional (item incluído à mão) | P4 |
| `approval_decisions` ✅ | `UNIQUE (proposal_version_id)`; FK composta `(proposal_version_id, approved_content_hash)`; `decision IN ('APPROVED','REJECTED')` | R12, R25 |
| `execution_attempts` | `outcome IN ('EXECUTED','ALREADY_EXECUTED','BLOCKED')`; `(outcome = 'BLOCKED') = (blocked_reason IS NOT NULL)`; `(outcome = 'BLOCKED') = (purchase_order_id IS NULL)` | P6 |
| `purchase_orders` | `UNIQUE (approval_decision_id)`; `UNIQUE (id, supplier_id)` | uma ordem por aprovação (R12) |
| `po_lines` | `UNIQUE (purchase_order_id, line_no)`; `UNIQUE (proposal_item_id)`; `UNIQUE (id, purchase_order_id)` | alvo da FK composta dos recebimentos |
| `po_confirmations` | `UNIQUE (po_line_id, source_message_id)`; `confirmed_qty >= 0` | confirmação duplicada não duplica (R12) |
| `receipts` | `UNIQUE (external_ref)`; `UNIQUE (id, purchase_order_id)` | — |
| `receipt_lines` | `UNIQUE (receipt_id, line_no)`; FKs compostas para o mesmo pedido; `accepted_qty >= 0`; `damaged_qty >= 0`; `accepted_qty + damaged_qty > 0` | R6 |
| `po_change_requests` | `kind IN ('CANCEL_REMAINDER','ACCEPT_SUBSTITUTE')`; `qty > 0`; `(kind = 'ACCEPT_SUBSTITUTE') = (substitute_offer_id IS NOT NULL)`; decisão, autor e instante preenchidos juntos | R10 |
| `document_chunks` | `UNIQUE (document_id, chunk_no)`; `search_vector GENERATED ALWAYS AS (to_tsvector('portuguese', content)) STORED` | busca textual em português |

### 3.4 Triggers

| Trigger | Tabela | Quando | O que faz |
|---|---|---|---|
| `forbid_mutation` | todas as tabelas deste arquivo, exceto `po_change_requests` (✅ nas já criadas) | antes de UPDATE, DELETE ou TRUNCATE | fatos e versões são imutáveis (DB4) |
| `write_once` | `po_change_requests` | antes de UPDATE | só permite preencher a decisão uma vez |
| `require_available_record` | `supplier_messages` ✅, `po_confirmations`, `receipts` | antes de INSERT | R28 |
| `check_offer_origin` ✅ | `offers` | antes de INSERT | produto do item cotado = produto da oferta; a fonte é mensagem `INBOUND` do fornecedor da oferta; a oferta não é anterior à mensagem; a substituída é do mesmo item de fornecedor |
| `check_proposal_item` ✅ | `proposal_items` | antes de INSERT | produto = produto da oferta; fornecedor da oferta = fornecedor da proposta; oferta `VALID`, não substituída e ainda válida quando a versão foi criada; execução da política do mesmo produto e loja |
| `check_new_version` ✅ | `proposal_versions` | antes de INSERT | trava a versão anterior; ela é da mesma proposta, não tem decisão, não é posterior à nova e `version_no` é o seguinte (P8) |
| `version_matches_items` e `item_matches_version` ✅ | `proposal_versions` e `proposal_items` | depois de INSERT, adiadas até o COMMIT | recalculam o hash a partir dos itens e recusam se não bater: versão sem item, hash errado ou item acrescentado depois (substituem `version_requires_items`) |
| `check_item_alternative` ✅ | `proposal_item_alternatives` | antes de INSERT | a alternativa é outra oferta do mesmo produto do item |
| `check_decision` ✅ | `approval_decisions` | antes de INSERT | trava a versão; recusa decidir uma versão substituída, decidir antes da versão existir e aprovar com oferta vencida (rejeitar pode) |
| `check_po_origin` | `purchase_orders` | antes de INSERT | decisão `APPROVED`; loja e fornecedor iguais aos da proposta |
| `po_requires_all_items` | `purchase_orders` | depois de INSERT, adiada até o COMMIT | cada item da versão aprovada tem exatamente uma linha no pedido |
| `check_confirmation` | `po_confirmations` | antes de INSERT | mensagem `INBOUND` do fornecedor do pedido; `confirmed_qty` ≤ quantidade pedida |
| `check_receipt_line` | `receipt_lines` | antes de INSERT | `accepted_qty` ≤ pendente da linha (P7) |
| `receipt_requires_lines` | `receipts` | depois de INSERT, adiada até o COMMIT | recebimento sem linha é recusado |
| `receipt_line_requires_movement` | `receipt_lines` | depois de INSERT, adiada até o COMMIT | linha com aceitas sem movimento `RECEIPT` é recusada |
| `check_change_request` | `po_change_requests` | antes de INSERT | `qty` ≤ pendente da linha |

### 3.5 Relações derivadas (views em `core`)

| View | Deriva | Regra |
|---|---|---|
| `proposal_item_lines` ✅ | quantidade, preço e total por item | `qty = proposed_packs × pack_size`; `unit_price` da oferta |
| `proposal_version_totals` ✅ | subtotal, frete, total, pedido mínimo atendido | condições vigentes em `created_at` da versão |
| `proposal_version_status` ✅ | status da versão | precedência abaixo; `EXECUTED` e `REVISION_REQUIRED` entram com os pedidos de compra |
| `po_line_status` | pedido, confirmado, aceito, avariado, cancelado, pendente, data prevista | SQL abaixo |
| `purchase_order_status` | status do pedido | a partir das linhas |
| `quote_request_status` ✅ | `OPEN`, `ANSWERED` ou `EXPIRED` | mensagem `INBOUND` ligada; prazo × agora |
| `occurrences` | avaria no recebimento e atraso de entrega | `damaged_qty > 0`; `expected_on` < hoje com pendente > 0 |

Cobranças ao fornecedor não são uma tabela própria: são mensagens `OUTBOUND` ligadas ao pedido.

Status da versão, pela primeira regra verdadeira:

| Ordem | Status | Condição |
|---|---|---|
| 1 | `EXECUTED` | existe pedido com a decisão desta versão |
| 2 | `REVISION_REQUIRED` | decisão `APPROVED` e última tentativa de execução `BLOCKED` |
| 3 | `APPROVED` | decisão `APPROVED` |
| 4 | `REJECTED` | decisão `REJECTED` |
| 5 | `SUPERSEDED` | outra versão a substitui |
| 6 | `EXPIRED` | alguma oferta dos itens com `valid_until` < agora |
| 7 | `PENDING_APPROVAL` | nenhuma das anteriores |

Status do pedido: `RECEIVED` (todo pendente zerado, sem cancelamento), `CLOSED_SHORT` (pendente zerado com cancelamento), `PARTIALLY_RECEIVED` (algo aceito e algo pendente), `CONFIRMED` (todas as linhas confirmadas, nada aceito) ou `ISSUED`.

View `po_line_status`, a mais consultada (pendente = pedido − aceito − cancelado; avariadas continuam pendentes, R6 e R10):

```sql
CREATE VIEW core.po_line_status AS
SELECT pl.id                                AS po_line_id,
       po.id                                AS purchase_order_id,
       po.store_id,
       po.supplier_id,
       pi.product_id,
       pi.proposed_packs * sp.pack_size     AS ordered_qty,
       lc.confirmed_qty,
       lc.expected_on,
       COALESCE(r.accepted_qty, 0)          AS accepted_qty,
       COALESCE(r.damaged_qty, 0)           AS damaged_qty,
       COALESCE(c.cancelled_qty, 0)         AS cancelled_qty,
       pi.proposed_packs * sp.pack_size
         - COALESCE(r.accepted_qty, 0)
         - COALESCE(c.cancelled_qty, 0)     AS pending_qty
FROM core.po_lines AS pl
JOIN core.purchase_orders AS po ON po.id = pl.purchase_order_id
JOIN core.proposal_items AS pi ON pi.id = pl.proposal_item_id
JOIN core.offers AS o ON o.id = pi.offer_id
JOIN core.supplier_products AS sp ON sp.id = o.supplier_product_id
LEFT JOIN LATERAL (
    SELECT confirmed_qty, expected_on
    FROM core.po_confirmations
    WHERE po_line_id = pl.id
    ORDER BY recorded_at DESC, id DESC
    LIMIT 1
) AS lc ON true
LEFT JOIN (
    SELECT po_line_id, SUM(accepted_qty) AS accepted_qty, SUM(damaged_qty) AS damaged_qty
    FROM core.receipt_lines
    GROUP BY po_line_id
) AS r ON r.po_line_id = pl.id
LEFT JOIN (
    SELECT po_line_id, SUM(qty) AS cancelled_qty
    FROM core.po_change_requests
    WHERE kind = 'CANCEL_REMAINDER' AND decision = 'APPROVED'
    GROUP BY po_line_id
) AS c ON c.po_line_id = pl.id;
```

View `proposal_version_totals` (frete grátis acima do limite das condições vigentes):

```sql
CREATE VIEW core.proposal_version_totals AS
WITH lines AS (
    SELECT pi.proposal_version_id,
           SUM(pi.proposed_packs * sp.pack_size * o.unit_price) AS subtotal
    FROM core.proposal_items AS pi
    JOIN core.offers AS o ON o.id = pi.offer_id
    JOIN core.supplier_products AS sp ON sp.id = o.supplier_product_id
    GROUP BY pi.proposal_version_id
)
SELECT v.id                                   AS proposal_version_id,
       ROUND(l.subtotal, 2)                   AS subtotal_amount,
       f.freight_amount,
       ROUND(l.subtotal, 2) + f.freight_amount AS total_amount,
       l.subtotal >= t.min_order_amount       AS meets_min_order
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
) AS f;
```

### 3.6 Índices

Além dos gerados por `PRIMARY KEY` e `UNIQUE`:

| Índice | Serve a |
|---|---|
| `policy_runs (product_id, computed_at)` ✅ | última execução da política por produto |
| `offers (quote_request_item_id)`; `offers (supplier_product_id, valid_until)` ✅ | ofertas de uma cotação; ofertas válidas |
| `supplier_messages (quote_request_id)` ✅; `supplier_messages (purchase_order_id)` | conversa de uma cotação ou pedido |
| `proposal_items (offer_id)`; `proposal_items (policy_run_id)` ✅ | rastrear evidências |
| `execution_attempts (approval_decision_id, attempted_at)` | última tentativa |
| `po_confirmations (po_line_id, recorded_at)` | confirmação vigente |
| `receipt_lines (po_line_id)` | quantidades recebidas |
| `document_chunks USING gin (search_vector)` | busca textual do RAG |

### 3.7 Permissões e views por papel

| Papel | Permissões |
|---|---|
| `merc_domain` | INSERT em todas as tabelas deste arquivo; UPDATE só em `decision`, `decided_by` e `decided_at` de `po_change_requests` |
| `merc_replenishment_agent` | em `replenishment_view`: política vigente da loja e execuções da política (`current_store_policies` e `policy_runs` ✅), cotações com status e ofertas normalizadas (**sem** o texto das mensagens nem as notas do veredito) ✅, linhas, totais e status de propostas (`proposal_versions` e `proposal_item_lines` ✅), `po_line_status`, ocorrências |
| `merc_supplier_agent` | em `supplier_view`: cotações e itens, mensagens **com** texto bruto e ofertas ✅, documentos e trechos, `po_line_status` dos pedidos do fornecedor |

Decisões humanas (`approval_decisions` e a decisão de `po_change_requests`) só entram pela interface de aprovação, ou pelo aprovador simulado na avaliação; nenhuma ferramenta de agente as cria.

## 4. Consultas de referência

**P1. Posição de estoque por produto** (saldo + pendente em pedidos − compromissos, que são zero no piloto):

```sql
WITH on_hand AS (
    SELECT b.product_id, SUM(b.on_hand_qty) AS qty
    FROM core.stock_balances AS b
    JOIN core.locations AS l ON l.id = b.location_id
    WHERE l.store_id = %(store_id)s
    GROUP BY b.product_id
), on_order AS (
    SELECT product_id, SUM(pending_qty) AS qty
    FROM core.po_line_status
    WHERE store_id = %(store_id)s
    GROUP BY product_id
)
SELECT p.id AS product_id,
       COALESCE(h.qty, 0)                      AS on_hand_qty,
       COALESCE(o.qty, 0)                      AS on_order_qty,
       COALESCE(h.qty, 0) + COALESCE(o.qty, 0) AS inventory_position
FROM core.products AS p
LEFT JOIN on_hand AS h ON h.product_id = p.id
LEFT JOIN on_order AS o ON o.product_id = p.id;
```

**P2. Chegadas previstas por data** (base da projeção de estoque; `expected_on` nulo significa pedido ainda não confirmado, e a política usa o prazo das condições):

```sql
SELECT product_id, expected_on, SUM(pending_qty) AS arriving_qty
FROM core.po_line_status
WHERE store_id = %(store_id)s AND pending_qty > 0
GROUP BY product_id, expected_on
ORDER BY product_id, expected_on;
```

**P3. Aprovar exatamente o que foi exibido** (o banco recusa se o hash não for o da versão):

```sql
INSERT INTO core.approval_decisions
       (proposal_version_id, approved_content_hash, decision, decided_by, decided_at)
VALUES (%(version_id)s, %(hash_shown)s, 'APPROVED', %(approver)s, core.store_now());
```

**P4. Executar uma aprovação de forma idempotente**:

```sql
INSERT INTO core.purchase_orders (approval_decision_id, store_id, supplier_id, issued_at)
VALUES (%(decision_id)s, %(store_id)s, %(supplier_id)s, core.store_now())
ON CONFLICT (approval_decision_id) DO NOTHING
RETURNING id;
```

Se nada voltar, o pedido já existia: a aplicação o lê e registra uma tentativa `ALREADY_EXECUTED`. Duas execuções simultâneas também se resolvem aqui: o `UNIQUE` faz a segunda esperar a primeira e não inserir nada.
