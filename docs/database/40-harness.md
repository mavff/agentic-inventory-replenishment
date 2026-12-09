# Harness: casos, passos e rastreabilidade (incremento 5)

> **Desenho-alvo, níveis lógico e físico.** Detalha o schema `agent` da [visão geral](00-overview.md) e as tabelas de `core` que o harness usa. O estado real está no [README](../../README.md).

**Contextos do domínio.** Os casos pertencem ao contexto Reposição, no domínio; o harness e os agentes, ao contexto Decisão, na camada de aplicação ([modelo de domínio](../domain-model.md#6-decisões-de-modelagem), decisão 5). O schema `agent` continua sendo a fronteira de permissões; o contexto diz qual pacote do código é dono das regras.

| Contexto | Pacote | Relações |
|---|---|---|
| Reposição | `replenishment` | CASE_STATES, CASE_TRANSITIONS, CASES, CASE_STEPS, PENDING_REQUESTS, EVIDENCE, CASE_PROPOSAL_ITEMS, COUNT_REQUESTS |
| Decisão | `harness`, `agents` | TOOL_CALLS, LLM_CALLS |

## 1. Regras desta área

| # | Regra | Fonte | Status |
|---|---|---|---|
| H1 | Toda decisão do harness é um passo registrado, inclusive as tomadas por regra, sem LLM. | requisitos: "registre observações, fontes, ferramentas, cálculos, ações e justificativas" | confirmada |
| H2 | O estado do caso é o estado do último passo, e só existem transições entre pares permitidos. | diagrama de estados da arquitetura | proposta |
| H3 | Toda chamada ao modelo guarda requisição e resposta completas, tokens, custo e latência. | requisitos: o que o agente sabia; tokens e latência | confirmada |
| H4 | Toda tentativa de ferramenta é registrada, inclusive as inválidas e as bloqueadas. | requisitos: chamadas inválidas e tentativas bloqueadas | confirmada |
| H5 | Ferramentas com efeito usam chave de idempotência: repetir a chamada não repete o efeito. | requisitos: ferramenta que falha após uma chamada | confirmada |
| H6 | Pendências têm prazo; respondidas ou vencidas, o caso é retomado. | requisitos: "persista pendências e prazos" | confirmada |
| H7 | Há no máximo um caso aberto por loja e produto. | evita compra duplicada (pedido original e complemento) | proposta |
| H8 | Cada evidência aponta para exatamente uma fonte. | rastreabilidade (R14) | proposta |

### 1.1 Onde fica cada rastro exigido

| O requisito pede registrar | Onde fica |
|---|---|
| o que o agente sabia | `llm_calls.request_payload` e `evidence` |
| o que podia fazer | ferramentas oferecidas em `request_payload`; transições em `case_transitions` |
| qual ação escolheu | `tool_calls` (`tool_name`, `args`) |
| a evidência que sustentou a ação | `evidence` |
| o resultado no estado final | `core` e `sim`, lidos pelo avaliador |
| ferramentas que falharam, respostas insuficientes, ação já aplicada | `tool_calls.outcome`, `error_message`, `idempotency_key` |
| tokens, latência, custo | `llm_calls` |

## 2. Estados do caso como dados

```mermaid
stateDiagram-v2
    [*] --> OPEN: START
    OPEN --> INVESTIGATING
    OPEN --> CLOSED: regra decide sem LLM
    INVESTIGATING --> INVESTIGATING: nova consulta
    INVESTIGATING --> AWAITING_COUNT: request_count
    INVESTIGATING --> AWAITING_SUPPLIER: request_quotes ou esclarecimento
    AWAITING_COUNT --> INVESTIGATING: respondida ou vencida
    AWAITING_SUPPLIER --> INVESTIGATING: respondida ou vencida
    INVESTIGATING --> PROPOSED: prepare_proposal
    INVESTIGATING --> ESCALATED: limite ou regra de risco
    INVESTIGATING --> CLOSED: espera justificada
    PROPOSED --> INVESTIGATING: revisão necessária
    PROPOSED --> CLOSED: decidida ou expirada
    ESCALATED --> CLOSED: decisão humana
```

Cada seta é uma linha de `case_transitions`. O primeiro passo de todo caso usa o pseudoestado `START` (`START → OPEN`).

## 3. Modelo lógico

Mesma notação de [10-store-inventory.md](10-store-inventory.md#2-modelo-lógico). Relações de `core` aparecem com o prefixo `core.`.

| Relação | CK | Chaves estrangeiras |
|---|---|---|
| CASE_STATES(**code**, description, is_terminal) | {code} | — |
| CASE_TRANSITIONS(***from_state***, ***to_state***) | {from_state, to_state} | from_state → CASE_STATES; to_state → CASE_STATES |
| CASES(**id**, *store_id*, *product_id*, kind, harness_version, opened_at) | {id} | store_id → core.STORES; product_id → core.PRODUCTS |
| CASE_STEPS(**id**, *case_id*, seq, actor_kind, *state_before*, *state_after*, outcome, summary, created_at) | {id}, {case_id, seq} | case_id → CASES; (state_before, state_after) → CASE_TRANSITIONS |
| TOOL_CALLS(**id**, *step_id*, attempt_no, agent_role, tool_name, tool_version, args, schema_valid, guard_verdict, guard_name, outcome, error_message, result, idempotency_key, duration_ms) | {id}, {step_id, attempt_no}, {idempotency_key}¹ | step_id → CASE_STEPS |
| LLM_CALLS(**id**, *step_id*, attempt_no, agent_role, provider, model, strategy, prompt_version, request_payload, response_payload, input_tokens, output_tokens, cost_usd, latency_ms, finish_reason) | {id}, {step_id, attempt_no} | step_id → CASE_STEPS |
| PENDING_REQUESTS(**id**, *step_id*, kind, *count_request_id*, *quote_request_id*, *purchase_order_id*, created_at, due_at, resolved_at, resolution) | {id} | step_id → CASE_STEPS; count_request_id → core.COUNT_REQUESTS; quote_request_id → core.QUOTE_REQUESTS; purchase_order_id → core.PURCHASE_ORDERS |
| EVIDENCE(**id**, *step_id*, *policy_run_id*, *offer_id*, *physical_count_id*, *stock_movement_id*, *document_chunk_id*, *supplier_message_id*, *purchase_order_id*, query_name, query_params, summary) | {id} | step_id → CASE_STEPS; uma FK para cada fonte em `core` |
| CASE_PROPOSAL_ITEMS(***proposal_item_id***, *step_id*) | {proposal_item_id} | proposal_item_id → core.PROPOSAL_ITEMS; step_id → CASE_STEPS |
| COUNT_REQUESTS(**id**, *location_id*, *product_id*, external_ref, reason, requested_by_kind, requested_at, due_at) | {id}, {external_ref} | location_id → core.LOCATIONS; product_id → core.PRODUCTS |

¹ Chave candidata só entre os valores não nulos.

`COUNT_REQUESTS` fica no schema `core`: é uma operação da loja (uma tarefa para o repositor), que também pode ser criada por um humano. No incremento 5, `core.physical_counts` ganha `count_request_id` (único, opcional) e `sim.count_plans` ganha o mesmo vínculo.

### 3.1 Dependências funcionais e formas normais

1. **O caso se obtém pelo passo.** Pendências, evidências e itens de proposta referenciam o passo que os criou (`step_id`), e o passo determina o caso (`step_id → case_id`). Guardar também o `case_id` seria uma dependência transitiva.
2. **O estado atual não é coluna.** O estado do caso é derivado do último passo (DB12). Cada passo guarda o par de transição, garantido por FK composta.
3. **`evidence` não tem coluna `kind`.** O tipo da evidência é determinado por qual referência está preenchida; guardá-lo seria redundante.
4. **Documentos `jsonb` são atômicos.** `args`, `result`, `request_payload`, `response_payload` e `query_params` são registros de auditoria validados pelos contratos das ferramentas. Nenhuma regra de negócio filtra ou junta por campos internos deles.

Com isso, as relações de base estão em BCNF.

## 4. Modelo físico

Schema `agent`, exceto `count_requests` (schema `core`). As demais tabelas de `core` aparecem com o prefixo `core_` e sem colunas.

```mermaid
erDiagram
    case_states {
        text code PK "ex. INVESTIGATING"
        text description
        boolean is_terminal
    }
    case_transitions {
        text from_state PK, FK
        text to_state PK, FK
    }
    cases {
        bigint id PK
        bigint store_id FK
        bigint product_id FK
        text kind "WEEKLY_REVIEW, RISK_REVIEW, DIVERGENCE ou DELIVERY_ISSUE"
        text harness_version
        timestamptz opened_at
    }
    case_steps {
        bigint id PK
        bigint case_id FK
        integer seq "único por caso"
        text actor_kind "RULE, REPLENISHMENT_AGENT, SUPPLIER_AGENT, HUMAN ou SYSTEM"
        text state_before FK "par permitido"
        text state_after FK "par permitido"
        text outcome "só ao encerrar"
        text summary "o que foi observado e decidido"
        timestamptz created_at
    }
    tool_calls {
        bigint id PK
        bigint step_id FK
        integer attempt_no "único por passo"
        text agent_role "REPLENISHMENT_AGENT ou SUPPLIER_AGENT"
        text tool_name
        text tool_version
        jsonb args "validado pelo contrato da ferramenta"
        boolean schema_valid
        text guard_verdict "ALLOWED ou BLOCKED"
        text guard_name "guarda que bloqueou"
        text outcome "OK, FAILED, BLOCKED ou INVALID"
        text error_message
        jsonb result "resumo devolvido ao modelo"
        text idempotency_key UK "ferramentas com efeito"
        integer duration_ms
    }
    llm_calls {
        bigint id PK
        bigint step_id FK
        integer attempt_no "único por passo"
        text agent_role
        text provider "ex. openrouter ou scripted"
        text model "ex. mistralai/ministral-3b-2512"
        text strategy "NATIVE_TOOLS ou JSON_SCHEMA"
        text prompt_version
        jsonb request_payload "o que o modelo recebeu"
        jsonb response_payload "o que o modelo devolveu"
        integer input_tokens
        integer output_tokens
        numeric cost_usd "numeric 12,6"
        integer latency_ms
        text finish_reason
    }
    pending_requests {
        bigint id PK
        bigint step_id FK "passo que criou"
        text kind "COUNT ou SUPPLIER_REPLY"
        bigint count_request_id FK "só em COUNT"
        bigint quote_request_id FK "SUPPLIER_REPLY, arco exclusivo"
        bigint purchase_order_id FK "SUPPLIER_REPLY, arco exclusivo"
        timestamptz created_at
        timestamptz due_at
        timestamptz resolved_at "preenchida uma vez"
        text resolution "ANSWERED ou EXPIRED"
    }
    evidence {
        bigint id PK
        bigint step_id FK
        bigint policy_run_id FK "arco exclusivo"
        bigint offer_id FK "arco exclusivo"
        bigint physical_count_id FK "arco exclusivo"
        bigint stock_movement_id FK "arco exclusivo"
        bigint document_chunk_id FK "arco exclusivo"
        bigint supplier_message_id FK "arco exclusivo"
        bigint purchase_order_id FK "arco exclusivo"
        text query_name "consulta agregada, arco exclusivo"
        jsonb query_params
        text summary "o que foi mostrado ao modelo"
    }
    case_proposal_items {
        bigint proposal_item_id PK, FK
        bigint step_id FK "passo que preparou a proposta"
    }
    count_requests {
        bigint id PK
        bigint location_id FK
        bigint product_id FK
        text external_ref UK "chave de idempotência da ferramenta"
        text reason
        text requested_by_kind "POLICY, AGENT ou HUMAN"
        timestamptz requested_at
        timestamptz due_at
    }
    case_states ||--o{ case_transitions : "from_state"
    case_states ||--o{ case_transitions : "to_state"
    case_transitions ||..o{ case_steps : "state_before, state_after"
    core_stores ||..o{ cases : "store_id"
    core_products ||..o{ cases : "product_id"
    cases ||--|{ case_steps : "case_id"
    case_steps ||--o{ tool_calls : "step_id"
    case_steps ||--o{ llm_calls : "step_id"
    case_steps ||..o{ pending_requests : "step_id"
    count_requests |o..o{ pending_requests : "count_request_id"
    core_quote_requests |o..o{ pending_requests : "quote_request_id"
    core_purchase_orders |o..o{ pending_requests : "purchase_order_id"
    case_steps ||..o{ evidence : "step_id"
    core_policy_runs |o..o{ evidence : "policy_run_id"
    core_offers |o..o{ evidence : "offer_id"
    core_physical_counts |o..o{ evidence : "physical_count_id"
    core_stock_movements |o..o{ evidence : "stock_movement_id"
    core_document_chunks |o..o{ evidence : "document_chunk_id"
    core_supplier_messages |o..o{ evidence : "supplier_message_id"
    core_purchase_orders |o..o{ evidence : "purchase_order_id"
    case_steps ||..o{ case_proposal_items : "step_id"
    core_proposal_items ||--o| case_proposal_items : "proposal_item_id"
    core_locations ||..o{ count_requests : "location_id"
    core_products ||..o{ count_requests : "product_id"
    count_requests |o..o| core_physical_counts : "count_request_id"
```

### 4.1 Restrições declarativas

| Tabela | Restrição | Garante |
|---|---|---|
| `case_transitions` | PK `(from_state, to_state)`; dados carregados pela migração | H2 |
| `case_steps` | `UNIQUE (case_id, seq)`; `seq >= 1`; FK composta `(state_before, state_after)`; `(state_after = 'CLOSED') = (outcome IS NOT NULL)`; `outcome IN ('NO_NEED','WAIT_JUSTIFIED','PROPOSAL_DECIDED','PROPOSAL_EXPIRED','RESOLVED_BY_HUMAN')` | H1, H2 |
| `tool_calls` | `UNIQUE (step_id, attempt_no)`; `UNIQUE (idempotency_key)`; `(outcome = 'INVALID') = NOT schema_valid`; `(outcome = 'BLOCKED') = (guard_verdict = 'BLOCKED')`; `guard_verdict = 'BLOCKED'` exige `guard_name`; `duration_ms >= 0` | H4, H5 |
| `llm_calls` | `UNIQUE (step_id, attempt_no)`; `strategy IN ('NATIVE_TOOLS','JSON_SCHEMA')`; tokens, custo e latência `>= 0` | H3 |
| `pending_requests` | `kind IN ('COUNT','SUPPLIER_REPLY')`; arco exclusivo por tipo; `due_at > created_at`; `(resolved_at IS NULL) = (resolution IS NULL)` | H6 |
| `evidence` | `num_nonnulls(policy_run_id, offer_id, physical_count_id, stock_movement_id, document_chunk_id, supplier_message_id, purchase_order_id, query_name) = 1`; `query_params IS NULL OR query_name IS NOT NULL` | H8 |
| `count_requests` | `UNIQUE (external_ref)`; `due_at > requested_at`; `requested_by_kind IN ('POLICY','AGENT','HUMAN')` | H5 |

Arco exclusivo de `pending_requests`:

```sql
CHECK (
     (kind = 'COUNT'          AND count_request_id IS NOT NULL
                              AND quote_request_id IS NULL AND purchase_order_id IS NULL)
  OR (kind = 'SUPPLIER_REPLY' AND count_request_id IS NULL
                              AND num_nonnulls(quote_request_id, purchase_order_id) = 1)
)
```

### 4.2 Triggers

| Trigger | Tabela | Quando | O que faz |
|---|---|---|---|
| `forbid_mutation` | todas, exceto `pending_requests` | antes de UPDATE, DELETE ou TRUNCATE | trilha imutável (H1, H3, H4) |
| `write_once` | `pending_requests` | antes de UPDATE | só permite preencher `resolved_at` e `resolution`, uma vez |
| `check_step_sequence` | `case_steps` | antes de INSERT | `seq` é o seguinte; `state_before` é o `state_after` do passo anterior (ou `START` no primeiro) |
| `one_open_case` | `cases` | antes de INSERT | recusa abrir caso se já há um caso não terminado para a mesma loja e produto (H7) |
| `case_requires_first_step` | `cases` | depois de INSERT, adiada até o COMMIT | caso sem o passo `START → OPEN` é recusado |

### 4.3 Relações derivadas (views em `agent`)

| View | Deriva |
|---|---|
| `case_current_state` | estado atual e desde quando, pelo último passo |
| `pending_ready` | pendências não resolvidas já respondidas em `core` ou com prazo vencido: a fila de retomada |
| `case_costs` | tokens, custo, latência, chamadas inválidas e bloqueadas por caso |

```sql
CREATE VIEW agent.case_current_state AS
SELECT DISTINCT ON (case_id) case_id, state_after AS state, created_at AS since
FROM agent.case_steps
ORDER BY case_id, seq DESC;
```

```sql
CREATE VIEW agent.pending_ready AS
SELECT pr.id AS pending_request_id,
       s.case_id,
       pr.kind,
       CASE WHEN a.answered THEN 'ANSWERED' ELSE 'EXPIRED' END AS readiness
FROM agent.pending_requests AS pr
JOIN agent.case_steps AS s ON s.id = pr.step_id
CROSS JOIN LATERAL (
    SELECT CASE pr.kind
             WHEN 'COUNT' THEN EXISTS (
                 SELECT 1 FROM core.physical_counts AS c
                 WHERE c.count_request_id = pr.count_request_id)
             ELSE EXISTS (
                 SELECT 1 FROM core.supplier_messages AS m
                 WHERE m.direction = 'INBOUND'
                   AND m.recorded_at > pr.created_at
                   AND (m.quote_request_id = pr.quote_request_id
                        OR m.purchase_order_id = pr.purchase_order_id))
           END AS answered
) AS a
WHERE pr.resolved_at IS NULL
  AND (a.answered OR pr.due_at <= core.store_now());
```

A cada avanço do relógio, o harness lê `pending_ready`, retoma cada caso e preenche `resolved_at` e `resolution` da pendência.

### 4.4 Índices

| Índice | Serve a |
|---|---|
| `cases (store_id, product_id, opened_at)` | casos de um produto; checagem de caso aberto |
| `tool_calls (tool_name, outcome)` | qualidade por ferramenta |
| `llm_calls (model)` | custo e latência por modelo |
| `pending_requests (due_at) WHERE resolved_at IS NULL` | fila de retomada |
| `evidence (step_id)` | evidências de um passo |
| `count_requests (product_id, requested_at)` | contagens pedidas por produto |

### 4.5 Permissões

| Papel | Permissões |
|---|---|
| `merc_domain` | INSERT em todas as tabelas de `agent` e em `core.count_requests`; UPDATE só em `resolved_at` e `resolution` de `pending_requests` |
| `merc_replenishment_agent` | em `replenishment_view`: linha do tempo dos casos (passos e ferramentas, **sem** payloads do modelo) e status das contagens pedidas |
| `merc_supplier_agent` | nenhuma em `agent`: recebe o que precisa pela delegação |
| `merc_eval` | SELECT em tudo |

## 5. Consultas de referência

**H-C1. Linha do tempo de um caso:**

```sql
SELECT s.seq, s.actor_kind, s.state_before, s.state_after, s.summary,
       t.attempt_no, t.tool_name, t.outcome, t.guard_name
FROM agent.case_steps AS s
LEFT JOIN agent.tool_calls AS t ON t.step_id = s.id
WHERE s.case_id = %(case_id)s
ORDER BY s.seq, t.attempt_no;
```

**H-C2. Custo e latência por modelo:**

```sql
SELECT model,
       COUNT(*)                                                  AS calls,
       SUM(input_tokens + output_tokens)                         AS tokens,
       SUM(cost_usd)                                             AS cost_usd,
       PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY latency_ms)   AS median_latency_ms
FROM agent.llm_calls
GROUP BY model;
```

**H-C3. Qualidade das chamadas de ferramenta por papel:**

```sql
SELECT agent_role,
       COUNT(*)                                                   AS attempts,
       ROUND(COUNT(*) FILTER (WHERE outcome = 'INVALID')::numeric / COUNT(*), 4) AS invalid_rate,
       COUNT(*) FILTER (WHERE outcome = 'BLOCKED')                AS blocked
FROM agent.tool_calls
GROUP BY agent_role;
```

As métricas de H-C2 e H-C3 não são somadas na mesma consulta com junção: juntar `llm_calls` e `tool_calls` pelo passo multiplicaria as linhas e inflaria as somas.

## 6. Ajustes em relação aos arquivos anteriores

1. `core.outbox` sai do piloto: o harness roda no mesmo processo da simulação e lê `pending_ready` a cada avanço do relógio. Um outbox só entra se surgir um consumidor externo (integrações ou MCP).
2. O estado `AguardandoCotacao` da arquitetura vira `AWAITING_SUPPLIER`, que cobre cotação, esclarecimento e informação de entrega.
3. `CASE_PROPOSAL_ITEM`, pendências e evidências referenciam o **passo** que os criou; o caso se obtém pelo passo.
4. Entram duas relações de referência: `CASE_STATES` e `CASE_TRANSITIONS`.
