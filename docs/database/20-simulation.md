# Simulação: a verdade do mundo (incremento 2)

> **Desenho-alvo, níveis lógico e físico.** Detalha o schema `sim` da [visão geral](00-overview.md). Nenhum papel de agente tem acesso a ele. O estado real está no [README](../../README.md).

**Escopo do incremento 2** (decidido em 08/12/2026): entram `run`, `demand_events`, `physical_movements` (tipos `OPENING` e `DEMAND`) e `physical_stock`. As tabelas `hidden_damages` e `count_plans`, com o tipo `DAMAGE`, entram no incremento que as usar; até lá, S4 e S5 continuam como desenho-alvo.

## 1. Regras desta área

| # | Regra | Fonte | Status |
|---|---|---|---|
| S1 | A verdade do mundo (procura real, estoque físico, avarias ocultas) nunca é visível para a loja nem para os agentes. | requisitos, Estoque (R17) | confirmada |
| S2 | O estoque físico nunca é negativo: a procura é atendida até o que existe fisicamente, e o resto é venda perdida. | consequência física | confirmada |
| S3 | Toda procura atendida vira uma venda registrada, possivelmente com atraso de sincronização. | requisitos, Estoque | confirmada |
| S4 | Uma avaria oculta só aparece para a loja quando é registrada como ajuste. | requisitos, Estoque | confirmada |
| S5 | Uma contagem revela o estoque físico no instante em que é feita (sem erro de contagem no piloto). | requisitos, Estoque | confirmada |
| S6 | Cada execução usa um banco próprio e guarda cenário, semente e variante. | decisão D3 do plano | validada |
| S7 | No piloto, cada cliente simulado procura um único produto (uma procura gera no máximo um cupom). | simplificação do simulador; cestas ficam para depois | proposta |
| S8 | O motor da simulação é o único que escreve em `sim`. | menor privilégio | proposta |

## 2. Ciclo de uma procura

```mermaid
sequenceDiagram
    participant E as Motor da simulação
    participant S as Schema sim
    participant C as Schema core
    E->>S: demand_events (procura 3, atendida 2, perdida 1)
    E->>S: physical_movements DEMAND -2
    Note over S: o estoque físico cai na hora, é a verdade do mundo
    E->>C: store_clock avança até planned_recorded_at
    E->>C: sales + sale_lines + stock_movements SALE -2
    E->>S: demand_events.sale_id recebe o cupom registrado
```

Entre o passo 2 e o passo 5, o estoque físico já caiu e o saldo oficial ainda não: é a janela em que a loja "não sabe" da venda (R28).

## 3. Modelo lógico

Mesma notação de [10-store-inventory.md](10-store-inventory.md#2-modelo-lógico). Relações de `core` aparecem com o prefixo `core.`.

| Relação | CK | Chaves estrangeiras |
|---|---|---|
| RUN(**id**, scenario_code, seed, variant, starts_at, horizon_days, config, created_at) | {id} | — |
| DEMAND_EVENTS(**id**, *location_id*, *product_id*, occurred_at, requested_qty, fulfilled_qty, planned_recorded_at, *sale_id*) | {id}, {sale_id}¹ | location_id → core.LOCATIONS; product_id → core.PRODUCTS; sale_id → core.SALES |
| PHYSICAL_MOVEMENTS(**id**, *location_id*, *product_id*, kind, qty_delta, occurred_at, *demand_event_id*, *hidden_damage_id*) | {id}, {demand_event_id}¹, {hidden_damage_id}¹ | location_id → core.LOCATIONS; product_id → core.PRODUCTS; demand_event_id → DEMAND_EVENTS; hidden_damage_id → HIDDEN_DAMAGES |
| PHYSICAL_STOCK(***location_id***, ***product_id***, qty, *last_movement_id*) | {location_id, product_id} | location_id → core.LOCATIONS; product_id → core.PRODUCTS; last_movement_id → PHYSICAL_MOVEMENTS |
| HIDDEN_DAMAGES(**id**, *location_id*, *product_id*, qty, occurred_at, discovered_at, *adjustment_id*) | {id}, {adjustment_id}¹ | location_id → core.LOCATIONS; product_id → core.PRODUCTS; adjustment_id → core.STOCK_ADJUSTMENTS |
| COUNT_PLANS(**id**, *location_id*, *product_id*, counted_at, recorded_at, observed_qty, *physical_count_id*) | {id}, {physical_count_id}¹ | location_id → core.LOCATIONS; product_id → core.PRODUCTS; physical_count_id → core.PHYSICAL_COUNTS |

¹ Chave candidata só entre os valores não nulos.

### 3.1 Dependências funcionais e formas normais

- Em todas as relações, o `id` determina os demais atributos, e as chaves alternativas (`sale_id`, `adjustment_id`, `physical_count_id`, `demand_event_id`, `hidden_damage_id`) determinam o `id`.
- **`lost_qty` não é atributo de base.** A dependência {requested_qty, fulfilled_qty} → lost_qty tem lado esquerdo que não é superchave e quebraria a 3FN. No físico, ela vira coluna gerada (`GENERATED ALWAYS AS (requested_qty - fulfilled_qty) STORED`): calculada pelo banco, nunca inconsistente.
- **PHYSICAL_STOCK é derivada** de PHYSICAL_MOVEMENTS, pelo mesmo padrão de `core.stock_balances`.
- **`run.config` (jsonb) é um documento atômico:** a cópia dos parâmetros do cenário, para reprodução. Ninguém consulta seus campos relacionalmente; os parâmetros usados em consultas (semente, variante, horizonte) são colunas próprias.

Com essas observações, as relações de base estão em BCNF.

## 4. Modelo físico

Schema `sim`. Tabelas de `core` aparecem com o prefixo `core_` e sem colunas.

```mermaid
erDiagram
    run {
        smallint id PK "sempre 1"
        text scenario_code
        bigint seed
        text variant "ex. BASELINE ou HARNESS"
        timestamptz starts_at
        integer horizon_days "maior que 0"
        jsonb config "parâmetros do cenário"
        timestamptz created_at "relógio real"
    }
    demand_events {
        bigint id PK
        bigint location_id FK
        bigint product_id FK
        timestamptz occurred_at
        integer requested_qty "maior que 0"
        integer fulfilled_qty "entre 0 e requested_qty"
        integer lost_qty "gerada, requested menos fulfilled"
        timestamptz planned_recorded_at "nulo se nada foi atendido"
        bigint sale_id FK "preenchido quando registrada"
    }
    physical_movements {
        bigint id PK
        bigint location_id FK
        bigint product_id FK
        text kind "OPENING, DEMAND ou DAMAGE"
        integer qty_delta
        timestamptz occurred_at
        bigint demand_event_id FK "único, só em DEMAND"
        bigint hidden_damage_id FK "único, só em DAMAGE"
    }
    physical_stock {
        bigint location_id PK, FK
        bigint product_id PK, FK
        integer qty "nunca negativo"
        bigint last_movement_id FK
    }
    hidden_damages {
        bigint id PK
        bigint location_id FK
        bigint product_id FK
        integer qty "maior que 0"
        timestamptz occurred_at
        timestamptz discovered_at "nulo enquanto oculta"
        bigint adjustment_id FK "ajuste que a registrou"
    }
    count_plans {
        bigint id PK
        bigint location_id FK
        bigint product_id FK
        timestamptz counted_at
        timestamptz recorded_at "chegada do resultado"
        integer observed_qty "preenchida no instante da contagem"
        bigint physical_count_id FK "preenchido quando registrada"
    }
    core_locations ||..o{ demand_events : "location_id"
    core_products ||..o{ demand_events : "product_id"
    core_sales |o..o| demand_events : "sale_id"
    core_locations ||..o{ physical_movements : "location_id"
    core_products ||..o{ physical_movements : "product_id"
    demand_events |o..o| physical_movements : "demand_event_id"
    hidden_damages |o..|| physical_movements : "hidden_damage_id"
    core_locations ||--o{ physical_stock : "location_id"
    core_products ||--o{ physical_stock : "product_id"
    physical_movements ||..o| physical_stock : "last_movement_id"
    core_locations ||..o{ hidden_damages : "location_id"
    core_products ||..o{ hidden_damages : "product_id"
    core_stock_adjustments |o..o| hidden_damages : "adjustment_id"
    core_locations ||..o{ count_plans : "location_id"
    core_products ||..o{ count_plans : "product_id"
    core_physical_counts |o..o| count_plans : "physical_count_id"
```

O tipo `DELIVERY` (com `receipt_line_id`) entra em `physical_movements` no incremento 3, e `count_request_id` entra em `count_plans` no incremento 5.

### 4.1 Restrições declarativas

| Tabela | Restrição | Garante |
|---|---|---|
| `run` | `CHECK (id = 1)`; `horizon_days > 0` | uma execução por banco (S6) |
| `demand_events` | `requested_qty > 0`; `fulfilled_qty BETWEEN 0 AND requested_qty`; `(fulfilled_qty = 0) = (planned_recorded_at IS NULL)`; `planned_recorded_at >= occurred_at`; `sale_id IS NULL OR fulfilled_qty > 0`; `UNIQUE (sale_id)` | S2, S3, S7 |
| `physical_movements` | `UNIQUE (demand_event_id)`; `UNIQUE (hidden_damage_id)`; índice único parcial `(location_id, product_id) WHERE kind = 'OPENING'`; arco exclusivo por tipo | DB7 |
| `physical_stock` | `qty >= 0` | S2 |
| `hidden_damages` | `qty > 0`; `(discovered_at IS NULL) = (adjustment_id IS NULL)`; `discovered_at >= occurred_at`; `UNIQUE (adjustment_id)` | S4 |
| `count_plans` | `recorded_at >= counted_at`; `physical_count_id IS NULL OR observed_qty IS NOT NULL`; `observed_qty IS NULL OR observed_qty >= 0`; `UNIQUE (physical_count_id)` | S5 |

Arco exclusivo de `physical_movements`:

```sql
CHECK (
     (kind = 'OPENING' AND qty_delta >= 0 AND demand_event_id IS NULL     AND hidden_damage_id IS NULL)
  OR (kind = 'DEMAND'  AND qty_delta <  0 AND demand_event_id IS NOT NULL AND hidden_damage_id IS NULL)
  OR (kind = 'DAMAGE'  AND qty_delta <  0 AND hidden_damage_id IS NOT NULL AND demand_event_id IS NULL)
)
```

### 4.2 Triggers

| Trigger | Tabela | Quando | O que faz |
|---|---|---|---|
| `forbid_mutation` | `physical_movements` | antes de UPDATE, DELETE ou TRUNCATE | o histórico físico também é só de inserção |
| `write_once` | `demand_events`, `hidden_damages`, `count_plans` | antes de UPDATE | só permite preencher, uma vez, as colunas de vínculo (`sale_id`; `discovered_at` e `adjustment_id`; `observed_qty` e `physical_count_id`); o resto é imutável |
| `check_physical_source` | `physical_movements` | antes de INSERT | `DEMAND` com `qty_delta = -fulfilled_qty` e o mesmo produto e local da procura; `DAMAGE` com `qty_delta = -qty` da avaria |
| `apply_physical_movement` | `physical_movements` | depois de INSERT | atualiza `physical_stock`; o `CHECK (qty >= 0)` recusa estoque físico negativo |
| `demand_requires_movement` | `demand_events` | depois de INSERT, adiada até o COMMIT | procura atendida sem movimento físico é recusada |
| `damage_requires_movement` | `hidden_damages` | depois de INSERT, adiada até o COMMIT | avaria sem movimento físico é recusada |

### 4.3 Índices

| Índice | Serve a |
|---|---|
| `demand_events (product_id, occurred_at)` | procura por produto e período |
| `demand_events (planned_recorded_at) WHERE sale_id IS NULL AND fulfilled_qty > 0` | fila de vendas a sincronizar |
| `count_plans (recorded_at) WHERE physical_count_id IS NULL` | fila de contagens a registrar |
| `hidden_damages (location_id, product_id) WHERE adjustment_id IS NULL` | avarias ainda ocultas |

### 4.4 Permissões

| Papel | Permissões em `sim` |
|---|---|
| `merc_simulator` | SELECT e INSERT em todas as tabelas; UPDATE só nas colunas de vínculo (`write_once`) |
| `merc_eval` | SELECT |
| papéis de agente | nenhuma: nem USAGE no schema |

## 5. Consultas de referência do avaliador

**E1. Demanda atendida por produto (fill rate):**

```sql
SELECT product_id,
       SUM(requested_qty) AS demand,
       SUM(fulfilled_qty) AS served,
       SUM(lost_qty)      AS lost,
       ROUND(SUM(fulfilled_qty)::numeric / NULLIF(SUM(requested_qty), 0), 4) AS fill_rate
FROM sim.demand_events
GROUP BY product_id;
```

**E2. Faturamento perdido** (preço vigente no instante de cada procura, com `LATERAL`):

```sql
SELECT d.product_id, SUM(d.lost_qty * pp.unit_price) AS lost_revenue
FROM sim.demand_events AS d
JOIN core.locations AS l ON l.id = d.location_id
CROSS JOIN LATERAL (
    SELECT unit_price
    FROM core.product_prices
    WHERE store_id = l.store_id
      AND product_id = d.product_id
      AND valid_from <= d.occurred_at
    ORDER BY valid_from DESC
    LIMIT 1
) AS pp
WHERE d.lost_qty > 0
GROUP BY d.product_id;
```

**E3. Identidade entre o mundo e os registros** (deve devolver zero linhas). O físico é igual ao saldo oficial menos as vendas ainda não sincronizadas e as avarias ainda ocultas:

```sql
WITH unsynced AS (
    SELECT location_id, product_id, SUM(fulfilled_qty) AS qty
    FROM sim.demand_events
    WHERE fulfilled_qty > 0 AND sale_id IS NULL
    GROUP BY location_id, product_id
), hidden AS (
    SELECT location_id, product_id, SUM(qty) AS qty
    FROM sim.hidden_damages
    WHERE adjustment_id IS NULL
    GROUP BY location_id, product_id
)
SELECT p.location_id, p.product_id, p.qty AS physical_qty, b.on_hand_qty AS book_qty
FROM sim.physical_stock AS p
JOIN core.stock_balances AS b USING (location_id, product_id)
LEFT JOIN unsynced AS u USING (location_id, product_id)
LEFT JOIN hidden AS h USING (location_id, product_id)
WHERE p.qty <> b.on_hand_qty - COALESCE(u.qty, 0) - COALESCE(h.qty, 0);
```

Uma linha devolvida significa um registro que não corresponde ao mundo, por exemplo um ajuste de estoque sem avaria real. É exatamente o tipo de erro que o avaliador precisa encontrar.

## 6. Ajustes em relação à visão geral

1. A fila genérica `sim.scheduled_event` foi substituída por pendências tipadas (`demand_events.planned_recorded_at` e `count_plans`): toda referência passa a ter FK, e o motor da simulação calcula o próximo evento a partir delas.
2. O relacionamento `DEMAND_EVENT – SALE` é 1:1 porque cada cliente simulado procura um único produto (S7). Cestas com vários produtos mudariam para `DEMAND_EVENT – SALE_LINE`.
