# Loja, catálogo, estoque e vendas (incremento 1)

> **Desenho-alvo, níveis lógico e físico.** Detalha as entidades do incremento 1 da [visão geral](00-overview.md). Tudo fica no schema `core`, salvo as views por papel. O estado real está no [README](../../README.md).

## 1. Regras adicionais desta área

Complementam R1–R25 da visão geral.

| # | Regra | Motivo | Status |
|---|---|---|---|
| R26 | O saldo oficial pode ficar negativo. Isso não bloqueia o registro da venda e vira evidência de divergência. | uma venda registrada antes de um recebimento é um fato real; recusá-la apagaria informação | proposta |
| R27 | Todo par local × produto começa com um lançamento de abertura (`OPENING`, quantidade ≥ 0), que fixa o custo inicial. | o custo médio precisa de um ponto de partida | proposta |
| R28 | Um registro só entra no banco quando fica disponível para a loja (`recorded_at` ≤ agora da loja). Atrasos pendentes ficam no simulador. | o saldo atualizado por trigger nunca inclui o que a loja ainda não sabe (R17) | proposta |
| R29 | Os códigos de barras do piloto são EAN-13 fictícios com prefixo 2, faixa que a GS1 reserva para uso interno das lojas. | requisitos pedem identificadores fictícios; não colidem com produtos reais | proposta |

## 2. Modelo lógico

Notação de Codd: `RELAÇÃO(atributos)`; **negrito** = chave primária; *itálico* = chave estrangeira. "CK" lista as chaves candidatas.

| Relação | CK | Chaves estrangeiras |
|---|---|---|
| STORES(**id**, code, name, timezone) | {id}, {code} | — |
| LOCATIONS(**id**, *store_id*, code, name, kind) | {id}, {store_id, code} | store_id → STORES |
| CATEGORIES(**id**, code, name) | {id}, {code} | — |
| PRODUCTS(**id**, sku, name, brand, *category_id*, barcode, shelf_life_days, is_active) | {id}, {sku}, {barcode}¹ | category_id → CATEGORIES |
| PRODUCT_PRICES(**id**, *store_id*, *product_id*, unit_price, valid_from) | {id}, {store_id, product_id, valid_from} | store_id → STORES; product_id → PRODUCTS |
| SUPPLIERS(**id**, code, name, status, registered_at) | {id}, {code} | — |
| SUPPLIER_TERMS(**id**, *supplier_id*, valid_from, lead_time_days, lead_time_basis, min_order_amount, freight_amount, free_freight_threshold) | {id}, {supplier_id, valid_from} | supplier_id → SUPPLIERS |
| SUPPLIER_PRODUCTS(**id**, *supplier_id*, *product_id*, supplier_sku, pack_size, min_order_packs, is_active) | {id}, {supplier_id, supplier_sku}, {supplier_id, product_id, pack_size} | supplier_id → SUPPLIERS; product_id → PRODUCTS |
| SALES(**id**, *location_id*, external_ref, channel, occurred_at, recorded_at) | {id}, {external_ref} | location_id → LOCATIONS |
| SALE_LINES(**id**, *sale_id*, line_no, *product_id*, qty, unit_price) | {id}, {sale_id, line_no} | sale_id → SALES; product_id → PRODUCTS |
| PHYSICAL_COUNTS(**id**, *location_id*, *product_id*, counted_qty, counted_by, external_ref, occurred_at, recorded_at) | {id}, {external_ref} | location_id → LOCATIONS; product_id → PRODUCTS |
| STOCK_ADJUSTMENTS(**id**, reason, *physical_count_id*, note, authorized_by) | {id} | physical_count_id → PHYSICAL_COUNTS |
| STOCK_MOVEMENTS(**id**, *location_id*, *product_id*, kind, qty_delta, unit_cost, occurred_at, recorded_at, idempotency_key, *sale_line_id*, *adjustment_id*, *corrects_movement_id*) | {id}, {idempotency_key}, {sale_line_id}¹, {adjustment_id}¹ | location_id → LOCATIONS; product_id → PRODUCTS; sale_line_id → SALE_LINES; adjustment_id → STOCK_ADJUSTMENTS; corrects_movement_id → STOCK_MOVEMENTS |
| STOCK_BALANCES(***location_id***, ***product_id***, on_hand_qty, avg_unit_cost, *last_movement_id*) | {location_id, product_id} | location_id → LOCATIONS; product_id → PRODUCTS; last_movement_id → STOCK_MOVEMENTS |
| STORE_CLOCK(**id**, current_at) | {id} | — |

¹ Chave candidata só entre os valores não nulos: o `UNIQUE` do SQL não compara `NULL`.

### 2.1 Dependências funcionais e formas normais

Dependências consideradas (vêm das regras, não de amostras de dados):

- STORES: id → code, name, timezone; code → id.
- LOCATIONS: id → store_id, code, name, kind; {store_id, code} → id.
- PRODUCTS: id → todos os atributos; sku → id; barcode → id.
- PRODUCT_PRICES: {store_id, product_id, valid_from} → unit_price.
- SUPPLIER_TERMS: {supplier_id, valid_from} → condições.
- SUPPLIER_PRODUCTS: {supplier_id, supplier_sku} → product_id, pack_size, min_order_packs; {supplier_id, product_id, pack_size} → supplier_sku.
- SALES: id → location_id, channel, occurred_at, recorded_at; external_ref → id.
- SALE_LINES: {sale_id, line_no} → product_id, qty, unit_price.
- PHYSICAL_COUNTS: id → todos; external_ref → id.
- STOCK_MOVEMENTS: id → todos; idempotency_key → id; sale_line_id → id; adjustment_id → id.

Análise:

1. **BCNF:** com essas dependências, toda dependência não trivial tem uma superchave do lado esquerdo em todas as relações de base.
2. **3FN exigiu tirar `store_id` de SALES.** Como `location_id → store_id`, guardar a loja no cupom criaria a dependência transitiva id → location_id → store_id e permitiria um cupom apontar para um local de outra loja. A loja do cupom é obtida pelo local.
3. **Subtipo em vez de colunas quase sempre nulas:** motivo, contagem e autorização só existem em ajustes. Por isso ficam em STOCK_ADJUSTMENTS (1:1 com o movimento), e não no ledger.
4. **`sale_lines.unit_price` não é redundante** com PRODUCT_PRICES: é o preço efetivamente cobrado (pode haver desconto), um fato da venda.
5. **Redundância controlada (DB6):** o movimento repete produto, local, quantidade e instantes da origem, e a trigger `check_movement_source` garante que as cópias coincidem. STOCK_BALANCES é uma agregação materializada do ledger e fica fora da análise; seu invariante é testado.

## 3. Modelo físico

Schema `core`. Tipos do PostgreSQL 18; `numeric 12,2` significa `numeric(12,2)`.

### 3.1 Catálogo e loja

```mermaid
erDiagram
    stores {
        bigint id PK
        text code UK "ex. LJ-001"
        text name
        text timezone "ex. America/Sao_Paulo"
    }
    locations {
        bigint id PK
        bigint store_id FK
        text code "único por loja"
        text name
        text kind "SALES_FLOOR ou BACKROOM"
    }
    categories {
        bigint id PK
        text code UK
        text name
    }
    products {
        bigint id PK
        text sku UK "ex. SIM-AGUA-1500"
        text name
        text brand "opcional"
        bigint category_id FK
        text barcode UK "EAN-13 fictício, prefixo 2"
        integer shelf_life_days "maior que 0"
        boolean is_active
    }
    product_prices {
        bigint id PK
        bigint store_id FK
        bigint product_id FK
        numeric unit_price "numeric 12,2"
        timestamptz valid_from "único por loja e produto"
    }
    suppliers {
        bigint id PK
        text code UK
        text name
        text status "ACTIVE, CANDIDATE ou INACTIVE"
        timestamptz registered_at
    }
    supplier_terms {
        bigint id PK
        bigint supplier_id FK
        timestamptz valid_from "único por fornecedor"
        integer lead_time_days "maior que 0"
        text lead_time_basis "CALENDAR ou BUSINESS"
        numeric min_order_amount "numeric 12,2"
        numeric freight_amount "numeric 12,2"
        numeric free_freight_threshold "opcional"
    }
    supplier_products {
        bigint id PK
        bigint supplier_id FK
        bigint product_id FK
        text supplier_sku "único por fornecedor"
        integer pack_size "unidades por caixa"
        integer min_order_packs "caixas por pedido"
        boolean is_active
    }
    stores ||--o{ locations : "store_id"
    stores ||--o{ product_prices : "store_id"
    products ||--o{ product_prices : "product_id"
    categories ||..o{ products : "category_id"
    suppliers ||--o{ supplier_terms : "supplier_id"
    suppliers ||--o{ supplier_products : "supplier_id"
    products ||--o{ supplier_products : "product_id"
```

### 3.2 Estoque e vendas

```mermaid
erDiagram
    store_clock {
        smallint id PK "sempre 1"
        timestamptz current_at "nunca volta no tempo"
    }
    sales {
        bigint id PK
        bigint location_id FK
        text external_ref UK "idempotência"
        text channel "SIMULATED ou CHECKOUT"
        timestamptz occurred_at
        timestamptz recorded_at
    }
    sale_lines {
        bigint id PK
        bigint sale_id FK
        integer line_no "único por cupom"
        bigint product_id FK
        integer qty "maior que 0"
        numeric unit_price "numeric 12,2"
    }
    physical_counts {
        bigint id PK
        bigint location_id FK
        bigint product_id FK
        integer counted_qty "maior ou igual a 0"
        text counted_by
        text external_ref UK "idempotência"
        timestamptz occurred_at
        timestamptz recorded_at
    }
    stock_adjustments {
        bigint id PK
        text reason "DAMAGE, EXPIRY, LOSS, FOUND ou COUNT_DIFFERENCE"
        bigint physical_count_id FK "obrigatório em COUNT_DIFFERENCE"
        text note
        text authorized_by
    }
    stock_movements {
        bigint id PK
        bigint location_id FK
        bigint product_id FK
        text kind "OPENING, SALE, ADJUSTMENT ou CORRECTION"
        integer qty_delta
        numeric unit_cost "numeric 12,4"
        timestamptz occurred_at
        timestamptz recorded_at
        text idempotency_key UK
        bigint sale_line_id FK "único, só em SALE"
        bigint adjustment_id FK "único, só em ADJUSTMENT"
        bigint corrects_movement_id FK "só em CORRECTION"
    }
    stock_balances {
        bigint location_id PK, FK
        bigint product_id PK, FK
        integer on_hand_qty "pode ser negativo (R26)"
        numeric avg_unit_cost "numeric 12,4"
        bigint last_movement_id FK
    }
    locations ||..o{ sales : "location_id"
    sales ||--|{ sale_lines : "sale_id"
    products ||..o{ sale_lines : "product_id"
    locations ||..o{ physical_counts : "location_id"
    products ||..o{ physical_counts : "product_id"
    physical_counts |o..o{ stock_adjustments : "physical_count_id"
    locations ||..o{ stock_movements : "location_id"
    products ||..o{ stock_movements : "product_id"
    sale_lines |o..|| stock_movements : "sale_line_id"
    stock_adjustments |o..|| stock_movements : "adjustment_id"
    stock_movements |o..o{ stock_movements : "corrects_movement_id"
    locations ||--o{ stock_balances : "location_id"
    products ||--o{ stock_balances : "product_id"
    stock_movements ||..o| stock_balances : "last_movement_id"
```

Os tipos `RECEIPT` e a coluna `receipt_line_id` entram no ledger no incremento 3; `count_request_id` entra em `physical_counts` no incremento 5.

### 3.3 Restrições declarativas

| Tabela | Restrição | Garante |
|---|---|---|
| todas com `occurred_at` | `CHECK (recorded_at >= occurred_at)` | R4 |
| `locations` | `UNIQUE (store_id, code)`; `kind IN ('SALES_FLOOR','BACKROOM')` | código único dentro da loja |
| `products` | `shelf_life_days > 0`; `barcode ~ '^2[0-9]{12}$'` | R22, R29 |
| `product_prices` | `UNIQUE (store_id, product_id, valid_from)`; `unit_price >= 0` | R23 |
| `suppliers` | `status IN ('ACTIVE','CANDIDATE','INACTIVE')` | R15 |
| `supplier_terms` | `UNIQUE (supplier_id, valid_from)`; `lead_time_days > 0`; `lead_time_basis IN ('CALENDAR','BUSINESS')`; valores `>= 0`; `free_freight_threshold IS NULL OR free_freight_threshold > 0` | R21 |
| `supplier_products` | `UNIQUE (supplier_id, supplier_sku)`; `UNIQUE (supplier_id, product_id, pack_size)`; `pack_size > 0`; `min_order_packs >= 1` | embalagens distintas do mesmo produto |
| `sales` | `UNIQUE (external_ref)`; `channel IN ('SIMULATED','CHECKOUT')` | idempotência do cupom (DB8) |
| `sale_lines` | `UNIQUE (sale_id, line_no)`; `line_no >= 1`; `qty > 0`; `unit_price >= 0` | R19 |
| `physical_counts` | `UNIQUE (external_ref)`; `counted_qty >= 0` | R8 |
| `stock_adjustments` | `reason IN ('DAMAGE','EXPIRY','LOSS','FOUND','COUNT_DIFFERENCE')`; `reason <> 'COUNT_DIFFERENCE' OR physical_count_id IS NOT NULL` | R7, R8 |
| `stock_movements` | `UNIQUE (idempotency_key)`; `UNIQUE (sale_line_id)`; `UNIQUE (adjustment_id)`; índice único parcial `(location_id, product_id) WHERE kind = 'OPENING'`; `unit_cost >= 0`; arco exclusivo (abaixo) | R3, R5, R27, DB7 |
| `store_clock` | `CHECK (id = 1)` | um único relógio |

Arco exclusivo do ledger: cada tipo de movimento exige exatamente a origem certa e o sinal certo.

```sql
CHECK (
     (kind = 'OPENING'    AND qty_delta >= 0
                          AND sale_line_id IS NULL AND adjustment_id IS NULL AND corrects_movement_id IS NULL)
  OR (kind = 'SALE'       AND qty_delta < 0
                          AND sale_line_id IS NOT NULL AND adjustment_id IS NULL AND corrects_movement_id IS NULL)
  OR (kind = 'ADJUSTMENT' AND qty_delta <> 0
                          AND adjustment_id IS NOT NULL AND sale_line_id IS NULL AND corrects_movement_id IS NULL)
  OR (kind = 'CORRECTION' AND qty_delta <> 0
                          AND corrects_movement_id IS NOT NULL AND sale_line_id IS NULL AND adjustment_id IS NULL)
)
```

### 3.4 Triggers

Regras que cruzam tabelas ou dependem de estado não cabem em `CHECK`; ficam em triggers.

| Trigger | Tabela | Quando | O que faz |
|---|---|---|---|
| `forbid_mutation` | `stock_movements`, `sales`, `sale_lines`, `physical_counts`, `stock_adjustments`, `product_prices`, `supplier_terms` | antes de UPDATE, DELETE ou TRUNCATE | recusa a operação (DB4) |
| `require_available_record` | `sales`, `physical_counts`, `stock_movements` | antes de INSERT | recusa `recorded_at > core.store_now()` (R28) |
| `check_movement_source` | `stock_movements` | antes de INSERT | confere produto, local, quantidade e instantes com a origem; aplica o sinal pelo motivo do ajuste; exige a abertura antes de outros tipos (R27); preenche `unit_cost` em vendas, ajustes e correções |
| `apply_movement_to_balance` | `stock_movements` | depois de INSERT | atualiza saldo e custo médio com trava de linha; função `SECURITY DEFINER`, única forma de alterar `stock_balances` |
| `sale_requires_lines` | `sales` | depois de INSERT, adiada até o COMMIT | cupom sem item é recusado (R19) |
| `sale_line_requires_movement` | `sale_lines` | depois de INSERT, adiada até o COMMIT | item sem movimento é recusado; com o `UNIQUE`, a venda baixa **exatamente** uma vez (R5) |
| `adjustment_requires_movement` | `stock_adjustments` | depois de INSERT, adiada até o COMMIT | ajuste sem movimento é recusado |
| `clock_never_goes_back` | `store_clock` | antes de UPDATE | recusa `current_at` menor que o atual |

### 3.5 Custo médio ponderado

Com saldo anterior $q$, custo médio anterior $\bar c$, quantidade $\Delta$ e custo unitário $u$ do lançamento:

$$
\bar c' =
\begin{cases}
u & \text{se } \Delta > 0 \text{ e } q \le 0 \\
\dfrac{q\,\bar c + \Delta\,u}{q + \Delta} & \text{se } \Delta > 0 \text{ e } q > 0 \\
\bar c & \text{se } \Delta < 0
\end{cases}
\qquad q' = q + \Delta
$$

O resultado é arredondado para 4 casas.

| Tipo | Quem define `unit_cost` |
|---|---|
| `OPENING` | informado no lançamento |
| `RECEIPT` (incremento 3) | preço da linha do pedido |
| `SALE`, `ADJUSTMENT` | a trigger: custo médio do momento |
| `CORRECTION` | a trigger: custo do lançamento corrigido |

Exemplo: saldo de 10 un a R$ 2,0000; entram 18 un a R$ 2,2000. Novo custo médio: (10 × 2,00 + 18 × 2,20) / 28 = 59,60 / 28 = **R$ 2,1286**. Uma venda de 4 un baixa 4 × 2,1286 = R$ 8,5144 de custo, e o custo médio não muda.

### 3.6 Índices

O PostgreSQL não cria índice para chave estrangeira automaticamente. Além dos índices gerados por `PRIMARY KEY` e `UNIQUE`:

| Índice | Serve a |
|---|---|
| `stock_movements (product_id, location_id, recorded_at)` | saldo conhecido em um instante |
| `stock_movements (product_id, location_id, occurred_at)` | saldo de fato em um instante; divergências |
| `stock_movements (corrects_movement_id)` | encontrar as correções de um lançamento |
| `sales (location_id, occurred_at)` | vendas por período |
| `sale_lines (product_id)` | vendas por produto |
| `physical_counts (product_id, location_id, occurred_at)` | última contagem de um produto |

Os volumes do piloto são pequenos; índices novos só entram com uma consulta real que os justifique.

## 4. Views por papel

Todas usam `security_barrier`, para que nenhum filtro seja contornado por funções na consulta, e rodam com os privilégios do dono da view: o agente lê a view sem ter acesso às tabelas.

### 4.1 `replenishment_view` (agente de abastecimento)

| View | Origem | Observação |
|---|---|---|
| `store_now` | `store_clock` | o "agora" da loja |
| `products` | `products` + `categories` | catálogo com o nome da categoria |
| `current_prices` | `product_prices` | preço vigente por produto (`valid_from` ≤ agora) |
| `stock_balances` | `stock_balances` | saldo e custo médio |
| `stock_movements` | `stock_movements` | sem `idempotency_key`; `recorded_at` ≤ agora |
| `daily_sales` | `sales` + `sale_lines` | unidades e faturamento por produto e dia, no fuso da loja |
| `physical_counts` | `physical_counts` | contagens registradas |
| `stock_adjustments` | `stock_adjustments` + `stock_movements` | motivo, quantidade e evidência |
| `suppliers`, `supplier_products` | catálogo de fornecedores | — |
| `current_supplier_terms` | `supplier_terms` | condição vigente de cada fornecedor |

### 4.2 `supplier_view` (agente de fornecedores)

| View | Origem | Observação |
|---|---|---|
| `products` | `products` | catálogo |
| `suppliers`, `supplier_products` | catálogo de fornecedores | — |
| `supplier_terms` | `supplier_terms` | todas as versões, para comparar condições |

O agente de fornecedores não vê estoque nem vendas: recebe produto, quantidade e prazo pela delegação.

## 5. Permissões do incremento 1

Cada papel conecta com credencial própria, definida fora das migrações.

| Papel | Permissões |
|---|---|
| `merc_domain` | SELECT em `core`; INSERT em `sales`, `sale_lines`, `physical_counts`, `stock_adjustments`, `stock_movements`; UPDATE (`current_at`) em `store_clock` |
| `merc_simulator` | SELECT em `core`; uso do schema `sim` (tabelas no incremento 2) |
| `merc_replenishment_agent` | USAGE e SELECT em `replenishment_view` |
| `merc_supplier_agent` | USAGE e SELECT em `supplier_view` |
| `merc_eval` | SELECT em todos os schemas |

O catálogo (lojas, produtos, fornecedores, preços, condições) é carregado pelo `merc_admin` junto com os dados iniciais. Ninguém além da trigger escreve em `stock_balances`.

## 6. Consultas de referência

Parâmetros no estilo do psycopg (`%(nome)s`), sempre passados separados do SQL.

**C1. Saldo que a loja conhecia no instante t** — álgebra: γ<sub>location_id, product_id; SUM(qty_delta)</sub>(σ<sub>recorded_at ≤ t</sub>(STOCK_MOVEMENTS))

```sql
SELECT location_id, product_id, SUM(qty_delta) AS on_hand_qty
FROM core.stock_movements
WHERE recorded_at <= %(t)s
GROUP BY location_id, product_id;
```

**C2. Saldo de fato no instante t, pelo que se sabe agora** — troca o filtro por `occurred_at`:

```sql
SELECT location_id, product_id, SUM(qty_delta) AS on_hand_qty
FROM core.stock_movements
WHERE occurred_at <= %(t)s
GROUP BY location_id, product_id;
```

**C3. Divergência de uma contagem**: separa o que o atraso de registro explica do que ninguém registrou.

```sql
SELECT c.id,
       c.counted_qty,
       COALESCE(SUM(m.qty_delta) FILTER (WHERE m.recorded_at <= c.occurred_at), 0) AS known_at_count,
       COALESCE(SUM(m.qty_delta) FILTER (WHERE m.occurred_at <= c.occurred_at), 0) AS fact_at_count
FROM core.physical_counts AS c
LEFT JOIN core.stock_movements AS m
       ON m.product_id = c.product_id AND m.location_id = c.location_id
WHERE c.id = %(count_id)s
GROUP BY c.id, c.counted_qty;
```

`fact_at_count − known_at_count` é o efeito dos registros atrasados; `counted_qty − fact_at_count` é a diferença ainda sem explicação, a candidata a ajuste.

**C4. Invariante do saldo** (deve devolver zero linhas):

```sql
SELECT b.location_id, b.product_id, b.on_hand_qty, SUM(m.qty_delta) AS ledger_qty
FROM core.stock_balances AS b
JOIN core.stock_movements AS m USING (location_id, product_id)
GROUP BY b.location_id, b.product_id, b.on_hand_qty
HAVING b.on_hand_qty <> SUM(m.qty_delta);
```

**C5. Faturamento e custo das vendas em um período**:

```sql
SELECT sl.product_id,
       SUM(sl.qty * sl.unit_price)     AS revenue,
       SUM(-m.qty_delta * m.unit_cost) AS cost_of_goods_sold
FROM core.sale_lines AS sl
JOIN core.sales AS s ON s.id = sl.sale_id
JOIN core.stock_movements AS m ON m.sale_line_id = sl.id
WHERE s.occurred_at >= %(start)s AND s.occurred_at < %(end)s
GROUP BY sl.product_id;
```

**C6. Preço vigente de cada produto em uma loja**:

```sql
SELECT DISTINCT ON (product_id) product_id, unit_price, valid_from
FROM core.product_prices
WHERE store_id = %(store_id)s AND valid_from <= core.store_now()
ORDER BY product_id, valid_from DESC;
```

**Sobre UPDATE:** neste modelo, quase tudo é INSERT. No incremento 1, o único UPDATE feito pela aplicação é avançar o relógio:

```sql
UPDATE core.store_clock SET current_at = %(new_instant)s WHERE id = 1;
```

O saldo muda pela trigger. Os status de proposta e de pedido do incremento 3 também não usam UPDATE: são derivados dos fatos (DB12, em [30-purchasing.md](30-purchasing.md)).
