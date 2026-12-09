# Simulação: a verdade do mundo (incremento 2)

> Modelos lógico e físico do schema `sim` da [visão geral](00-overview.md). Nenhum papel de agente tem acesso a ele. ✅ marca o que já existe na migração 0004; avarias ocultas e contagens entram no incremento que as usar (decidido em 08/12/2026).

## 1. Regras

| # | Regra | Garantida por |
|---|---|---|
| S1 | A verdade do mundo (procura real, estoque físico, avarias ocultas) nunca é visível para a loja nem para os agentes. | permissões ✅ |
| S2 | O estoque físico nunca é negativo: a procura é atendida até o que existe, e o resto é venda perdida. | `CHECK` ✅ |
| S3 | Toda procura atendida vira uma venda registrada, possivelmente com atraso. | motor da simulação ✅ |
| S4 | Uma avaria oculta só aparece para a loja quando é registrada como ajuste. | futura `hidden_damages` |
| S5 | Uma contagem revela o estoque físico do instante (sem erro de contagem no piloto). | futura `count_plans` |
| S6 | Cada execução usa um banco próprio e guarda cenário, semente e variante. | `run.id = 1` ✅ |
| S7 | Cada cliente procura um único produto, então uma procura gera no máximo um cupom. | `demand_events` ✅ |
| S8 | Só o motor da simulação escreve em `sim`. | permissões ✅ |

Cada `uv run mercearia sim run` recria o banco `mercearia_sim_<cenário>_<semente>`; as consultas da seção 5 rodam nele.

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
| RUN(**id**, scenario_code, seed, variant, starts_at, horizon_days, config, created_at) ✅ | {id} | — |
| DEMAND_EVENTS(**id**, *location_id*, *product_id*, occurred_at, requested_qty, fulfilled_qty, planned_recorded_at, *sale_id*) ✅ | {id}, {sale_id}¹ | location_id → core.LOCATIONS; product_id → core.PRODUCTS; sale_id → core.SALES |
| PHYSICAL_MOVEMENTS(**id**, *location_id*, *product_id*, kind, qty_delta, occurred_at, *demand_event_id*) ✅ | {id}, {demand_event_id}¹ | location_id → core.LOCATIONS; product_id → core.PRODUCTS; demand_event_id → DEMAND_EVENTS |
| PHYSICAL_STOCK(***location_id***, ***product_id***, qty, *last_movement_id*) ✅ | {location_id, product_id} | location_id → core.LOCATIONS; product_id → core.PRODUCTS; last_movement_id → PHYSICAL_MOVEMENTS |
| HIDDEN_DAMAGES(**id**, *location_id*, *product_id*, qty, occurred_at, discovered_at, *adjustment_id*) | {id}, {adjustment_id}¹ | location_id → core.LOCATIONS; product_id → core.PRODUCTS; adjustment_id → core.STOCK_ADJUSTMENTS |
| COUNT_PLANS(**id**, *location_id*, *product_id*, counted_at, recorded_at, observed_qty, *physical_count_id*) | {id}, {physical_count_id}¹ | location_id → core.LOCATIONS; product_id → core.PRODUCTS; physical_count_id → core.PHYSICAL_COUNTS |

¹ Chave candidata só entre os valores não nulos.

Todas estão em BCNF. Três pontos explicam o desenho:

1. **`lost_qty` não é guardado à mão:** {requested_qty, fulfilled_qty} → lost_qty quebraria a 3FN, então ele é uma coluna gerada pelo banco, nunca inconsistente.
2. **PHYSICAL_STOCK é derivada** de PHYSICAL_MOVEMENTS, como `core.stock_balances` é derivada do ledger.
3. **`run.config` é um documento:** a cópia dos parâmetros do cenário, para reproduzir a execução. O que é consultado (semente, variante, horizonte) tem coluna própria.

## 4. Modelo físico ✅

Schema `sim`. Tabelas de `core` aparecem com o prefixo `core_` e sem colunas.

```mermaid
erDiagram
    run {
        smallint id PK "sempre 1"
        text scenario_code
        bigint seed "maior ou igual a 0"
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
        bigint sale_id FK "preenchido uma vez, quando registrada"
    }
    physical_movements {
        bigint id PK
        bigint location_id FK
        bigint product_id FK
        text kind "OPENING ou DEMAND"
        integer qty_delta
        timestamptz occurred_at
        bigint demand_event_id FK "único, só em DEMAND"
    }
    physical_stock {
        bigint location_id PK, FK
        bigint product_id PK, FK
        integer qty "nunca negativo"
        bigint last_movement_id FK
    }
    core_locations ||..o{ demand_events : "location_id"
    core_products ||..o{ demand_events : "product_id"
    core_sales |o..o| demand_events : "sale_id"
    core_locations ||..o{ physical_movements : "location_id"
    core_products ||..o{ physical_movements : "product_id"
    demand_events |o..o| physical_movements : "demand_event_id"
    core_locations ||--o{ physical_stock : "location_id"
    core_products ||--o{ physical_stock : "product_id"
    physical_movements ||..o| physical_stock : "last_movement_id"
```

**Ainda não criados:** `hidden_damages` com o tipo `DAMAGE` (cenários de avaria), `count_plans` (contagens; `count_request_id` no incremento 5) e o tipo `DELIVERY` com `receipt_line_id` (incremento 3).

### 4.1 Restrições declarativas

| Tabela | Restrição | Garante |
|---|---|---|
| `run` | `id = 1`; `seed >= 0`; `horizon_days > 0` | uma execução por banco (S6) |
| `demand_events` | `requested_qty > 0`; `fulfilled_qty` entre 0 e `requested_qty`; nada atendido ⇔ `planned_recorded_at` nulo; `planned_recorded_at >= occurred_at`; `sale_id` só se algo foi atendido; `UNIQUE (sale_id)` | S2, S3, S7 |
| `physical_movements` | arco por tipo (abaixo); `UNIQUE (demand_event_id)`; uma abertura por par (índice único parcial) | DB7 |
| `physical_stock` | `qty >= 0` | S2 |

```sql
CONSTRAINT physical_movements_source_check CHECK (
       (kind = 'OPENING' AND qty_delta >= 0 AND demand_event_id IS NULL)
    OR (kind = 'DEMAND'  AND qty_delta <  0 AND demand_event_id IS NOT NULL)
)
```

### 4.2 Triggers

| Trigger | Tabela | Quando | O que faz |
|---|---|---|---|
| `check_physical_source` | `physical_movements` | antes de INSERT | trava a linha do estoque; exige a abertura antes das saídas; confere local, produto, instante e `qty_delta = -fulfilled_qty` com a procura |
| `apply_physical_movement` | `physical_movements` | depois de INSERT | a abertura cria a linha de `physical_stock`; as saídas a atualizam, e o `CHECK (qty >= 0)` recusa estoque negativo |
| `link_demand_to_sale_once` | `demand_events` | antes de UPDATE | só deixa preencher `sale_id`, uma vez; o resto é imutável (DB13) |
| `demand_requires_movement` | `demand_events` | no COMMIT, se algo foi atendido | procura atendida sem saída física é recusada |
| `forbid_mutation` | `run` e `physical_movements` (UPDATE, DELETE, TRUNCATE); `demand_events` (DELETE, TRUNCATE) | antes da operação | histórico do mundo só recebe INSERT |

As duas primeiras rodam como donas das tabelas, porque travam e alteram `physical_stock`, que o simulador só pode ler. A atualização não usa `INSERT ... ON CONFLICT`: o PostgreSQL conferiria o `CHECK (qty >= 0)` na linha proposta, com a quantidade negativa, antes de achar o conflito.

### 4.3 Índices

| Índice | Serve a |
|---|---|
| `physical_movements (location_id, product_id) WHERE kind = 'OPENING'` (único) | uma abertura por par |
| `demand_events (product_id, occurred_at)` | procura por produto e período |
| `demand_events (planned_recorded_at) WHERE sale_id IS NULL AND fulfilled_qty > 0` | vendas ainda não registradas na loja |

### 4.4 Permissões

| Papel | Permissões em `sim` |
|---|---|
| `merc_simulator` | SELECT e INSERT em `run`, `demand_events` e `physical_movements`; SELECT em `physical_stock`; UPDATE só em `demand_events.sale_id` |
| `merc_eval` | SELECT |
| `merc_domain` e papéis de agente | nenhuma: nem acesso ao schema |

## 5. Consultas de referência do avaliador

**E1. Procura atendida por produto (fill rate)**

```sql
SELECT product_id,
       SUM(requested_qty) AS demand,
       SUM(fulfilled_qty) AS served,
       SUM(lost_qty)      AS lost,
       ROUND(SUM(fulfilled_qty)::numeric / NULLIF(SUM(requested_qty), 0), 4) AS fill_rate
FROM sim.demand_events
GROUP BY product_id;
```

**E2. Faturamento perdido** (preço vigente no instante de cada procura, com `LATERAL`)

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

**E3. Mundo × registro** (deve devolver zero linhas): o estoque físico é o saldo oficial menos as vendas que a loja ainda não registrou.

```sql
WITH unsynced AS (
    SELECT location_id, product_id, SUM(fulfilled_qty) AS qty
    FROM sim.demand_events
    WHERE fulfilled_qty > 0 AND sale_id IS NULL
    GROUP BY location_id, product_id
)
SELECT p.location_id, p.product_id, p.qty AS physical_qty, b.on_hand_qty AS book_qty
FROM sim.physical_stock AS p
JOIN core.stock_balances AS b USING (location_id, product_id)
LEFT JOIN unsynced AS u USING (location_id, product_id)
WHERE p.qty <> b.on_hand_qty - COALESCE(u.qty, 0);
```

Uma linha devolvida é um registro que não corresponde ao mundo, como um ajuste sem avaria real: é o erro que o avaliador precisa achar. Quando `hidden_damages` existir, a conta também desconta as avarias ainda ocultas.
