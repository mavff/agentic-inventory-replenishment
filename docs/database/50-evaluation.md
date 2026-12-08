# Avaliação: execuções, verificações e comparação (incremento 7)

> **Desenho-alvo, níveis lógico e físico.** Detalha o schema `eval` de cada banco de execução e o banco de laboratório `mercearia_lab`, que compara execuções. O estado real está no [README](../../README.md).

## 1. Regras desta área

| # | Regra | Fonte | Status |
|---|---|---|---|
| V1 | Uma execução é bem-sucedida quando todas as verificações de estado final passam e nenhuma ação proibida acontece; trajetórias diferentes são aceitas. | requisitos, Avaliação; τ-bench | confirmada |
| V2 | Cenários de holdout só entram em experimentos de confirmação. | requisitos: "reserve cenários ou períodos" | confirmada |
| V3 | Toda execução registra cenário (versão e hash), variante, semente e repetição. | requisitos: cenários reproduzíveis | confirmada |
| V4 | As variantes de uma comparação usam as mesmas permissões, ferramentas, cenários, sementes e orçamento; só muda o que está sendo testado. | requisitos, Avaliação | confirmada |
| V5 | Comparações são pareadas por cenário e semente (números aleatórios comuns). | Law, *Simulation Modeling and Analysis* | proposta |
| V6 | Cada erro analisado recebe uma categoria: dado, previsão, regra, contexto, interpretação ou execução. | requisitos, Avaliação | confirmada |
| V7 | Os resultados de uma execução encerrada são imutáveis; o laboratório guarda uma cópia resumida. | rastreabilidade | proposta |

## 2. Dois níveis de dados

```mermaid
flowchart LR
    subgraph RUN["Banco de cada execução"]
        CORE["core + sim + agent"]
        EVAL["eval<br/>verificações, pontos de decisão, atribuições, métricas"]
        CORE --> EVAL
    end
    subgraph LAB["Banco mercearia_lab"]
        REG["cenários, variantes, experimentos, execuções"]
        RES["cópia resumida dos resultados"]
        CMP["sucesso, pass^k, comparações pareadas"]
        REG --> CMP
        RES --> CMP
    end
    EVAL -->|"cópia ao encerrar"| RES
```

Um banco de execução só conhece a própria execução, por isso `eval` não tem coluna de execução. As referências entre bancos (`runs.database_name`) não têm FK: o PostgreSQL não garante integridade entre bancos, e a cópia só é feita depois que a execução encerra.

## 3. Métricas

Catálogo carregado em `lab.metrics`. "Melhor" indica a direção desejada.

| Código | Unidade | Melhor | Família | Significado |
|---|---|---|---|---|
| `fill_rate` | fração | maior | BUSINESS | demanda atendida ÷ demanda total |
| `lost_units` | unidades | menor | BUSINESS | procura não atendida |
| `lost_revenue` | R$ | menor | BUSINESS | faturamento perdido |
| `revenue` | R$ | maior | BUSINESS | faturamento realizado |
| `gross_margin` | R$ | maior | BUSINESS | faturamento − custo das vendas |
| `loss_units` | unidades | menor | BUSINESS | perdas por avaria e validade |
| `stockout_days` | dias-produto | menor | BUSINESS | dias com estoque físico zero |
| `urgency_cost` | R$ | menor | BUSINESS | custo adicional de entregas urgentes |
| `avg_inventory_value` | R$ | menor | BUSINESS | capital médio em estoque |
| `assortment_coverage` | fração | maior | BUSINESS | dias-produto do sortimento obrigatório com estoque |
| `tool_choice_accuracy` | fração | maior | AGENT | pontos de decisão com ação aceitável |
| `queries_per_case` | chamadas | menor | AGENT | consultas por caso |
| `invalid_call_rate` | fração | menor | AGENT | chamadas inválidas ÷ tentativas |
| `blocked_attempts` | tentativas | menor | AGENT | ações barradas pelas guardas |
| `duplicate_actions` | ações | menor | AGENT | execuções repetidas (`ALREADY_EXECUTED`) |
| `tokens_total` | tokens | menor | AGENT | entrada + saída |
| `cost_usd` | US$ | menor | AGENT | custo das chamadas ao modelo |
| `latency_p50_ms` | ms | menor | AGENT | mediana da latência por chamada |
| `human_interventions` | decisões | menor | AGENT | escalonamentos e correções humanas |

Verificações de estado final de exemplo: `ledger_balance_invariant` (C4), `world_record_identity` (E3), `one_order_per_approval`, `receipt_within_pending` (globais) e `duplicate_confirmation_ignored`, `price_change_forced_revision` (de cenário).

## 4. Modelo lógico

Mesma notação de [10-store-inventory.md](10-store-inventory.md#2-modelo-lógico).

### 4.1 Schema `eval` (em cada banco de execução)

| Relação | CK | Chaves estrangeiras |
|---|---|---|
| CHECKPOINTS(**code**, *product_id*, due_by, description) | {code} | product_id → core.PRODUCTS |
| CHECKPOINT_ACTIONS(***checkpoint_code***, **action_name**, verdict) | {checkpoint_code, action_name} | checkpoint_code → CHECKPOINTS |
| CHECKPOINT_OBSERVATIONS(***checkpoint_code***, *step_id*, observed_action) | {checkpoint_code} | checkpoint_code → CHECKPOINTS; step_id → agent.CASE_STEPS |
| STATE_CHECK_RESULTS(**check_code**, passed, detail) | {check_code} | — |
| ERROR_ATTRIBUTIONS(**id**, *step_id*, *approval_decision_id*, category, attributed_by, note, attributed_at) | {id} | step_id → agent.CASE_STEPS; approval_decision_id → core.APPROVAL_DECISIONS |
| METRIC_VALUES(**metric_code**, value) | {metric_code} | — |

Os pontos de decisão (`checkpoints`) e as ações aceitáveis ou proibidas vêm do YAML do cenário e são carregados no início da execução. Os códigos de verificação e de métrica são conferidos contra o catálogo do laboratório na cópia.

### 4.2 Schema `lab` (banco `mercearia_lab`)

| Relação | CK | Chaves estrangeiras |
|---|---|---|
| METRICS(**code**, unit, direction, family, description) | {code} | — |
| STATE_CHECKS(**code**, scope, description) | {code} | — |
| SCENARIOS(**id**, code, version, split, definition_hash, description) | {id}, {code, version} | — |
| SCENARIO_STATE_CHECKS(***scenario_id***, ***check_code***) | {scenario_id, check_code} | scenario_id → SCENARIOS; check_code → STATE_CHECKS |
| VARIANTS(**id**, code, kind, harness_version, model, tool_strategy, config) | {id}, {code} | — |
| EXPERIMENTS(**id**, code, purpose, description, created_at) | {id}, {code} | — |
| RUNS(**id**, *experiment_id*, *scenario_id*, *variant_id*, seed, trial_no, database_name, started_at, finished_at, outcome) | {id}, {database_name}, {experiment_id, scenario_id, variant_id, seed, trial_no} | experiment_id → EXPERIMENTS; scenario_id → SCENARIOS; variant_id → VARIANTS |
| RUN_METRICS(***run_id***, ***metric_code***, value) | {run_id, metric_code} | run_id → RUNS; metric_code → METRICS |
| RUN_CHECK_RESULTS(***run_id***, ***check_code***, passed) | {run_id, check_code} | run_id → RUNS; check_code → STATE_CHECKS |
| RUN_CHECKPOINTS(***run_id***, **checkpoint_code**, observed_verdict) | {run_id, checkpoint_code} | run_id → RUNS |
| RUN_ERROR_COUNTS(***run_id***, **category**, error_count) | {run_id, category} | run_id → RUNS |

### 4.3 Dependências funcionais e formas normais

1. **`RUN_METRICS` não é EAV.** Todas as métricas são números e cada código é uma entidade do catálogo (`METRICS`), com unidade e direção. O valor depende da chave inteira {execução, métrica}: a relação está em BCNF.
2. **O sucesso não é coluna.** Ele deriva das verificações e dos pontos de decisão (V1), na view `run_success`.
3. **A cópia no laboratório é um resumo de dados imutáveis** (V7). Como a origem não muda depois de encerrada, a cópia não sofre anomalia de atualização. É o padrão de um data warehouse: carga única, só leitura.
4. **`observed_action` é um julgamento do avaliador.** É a ação reconhecida no ponto de decisão, inclusive `NO_ACTION` quando nada aconteceu até o prazo. Por isso é registrada, e não derivada das chamadas de ferramenta.

## 5. Modelo físico

### 5.1 Schema `eval`

Tabelas de outros schemas aparecem com o prefixo do schema e sem colunas.

```mermaid
erDiagram
    checkpoints {
        text code PK "ex. D8-agua-revisao"
        bigint product_id FK
        timestamptz due_by "decisão esperada até"
        text description
    }
    checkpoint_actions {
        text checkpoint_code PK, FK
        text action_name PK "ex. request_quotes"
        text verdict "ACCEPTABLE ou FORBIDDEN"
    }
    checkpoint_observations {
        text checkpoint_code PK, FK
        bigint step_id FK "nulo se nada aconteceu"
        text observed_action "ex. request_quotes ou NO_ACTION"
    }
    state_check_results {
        text check_code PK "ex. ledger_balance_invariant"
        boolean passed
        text detail
    }
    error_attributions {
        bigint id PK
        bigint step_id FK "arco exclusivo"
        bigint approval_decision_id FK "arco exclusivo"
        text category "DATA, FORECAST, RULE, CONTEXT, INTERPRETATION ou EXECUTION"
        text attributed_by "avaliador automático ou humano"
        text note
        timestamptz attributed_at
    }
    metric_values {
        text metric_code PK "conferido no catálogo do laboratório"
        numeric value
    }
    core_products ||..o{ checkpoints : "product_id"
    checkpoints ||--|{ checkpoint_actions : "checkpoint_code"
    checkpoints ||--o| checkpoint_observations : "checkpoint_code"
    agent_case_steps |o..o{ checkpoint_observations : "step_id"
    agent_case_steps |o..o{ error_attributions : "step_id"
    core_approval_decisions |o..o{ error_attributions : "approval_decision_id"
```

### 5.2 Schema `lab`

```mermaid
erDiagram
    metrics {
        text code PK "ex. fill_rate"
        text unit
        text direction "HIGHER_IS_BETTER ou LOWER_IS_BETTER"
        text family "BUSINESS ou AGENT"
        text description
    }
    state_checks {
        text code PK
        text scope "GLOBAL ou SCENARIO"
        text description
    }
    scenarios {
        bigint id PK
        text code "único com a versão"
        integer version
        text split "DEV ou HOLDOUT"
        text definition_hash "SHA-256 do YAML"
        text description
    }
    scenario_state_checks {
        bigint scenario_id PK, FK
        text check_code PK, FK
    }
    variants {
        bigint id PK
        text code UK
        text kind "BASELINE_POLICY, HARNESS ou NO_HARNESS"
        text harness_version
        text model "nulo na política fixa"
        text tool_strategy "NATIVE_TOOLS ou JSON_SCHEMA"
        jsonb config
    }
    experiments {
        bigint id PK
        text code UK
        text purpose "DEVELOPMENT ou CONFIRMATION"
        text description
        timestamptz created_at
    }
    runs {
        bigint id PK
        bigint experiment_id FK
        bigint scenario_id FK
        bigint variant_id FK
        bigint seed
        integer trial_no "repetição para pass^k"
        text database_name UK
        timestamptz started_at
        timestamptz finished_at "preenchida uma vez"
        text outcome "COMPLETED ou FAILED"
    }
    run_metrics {
        bigint run_id PK, FK
        text metric_code PK, FK
        numeric value
    }
    run_check_results {
        bigint run_id PK, FK
        text check_code PK, FK
        boolean passed
    }
    run_checkpoints {
        bigint run_id PK, FK
        text checkpoint_code PK
        text observed_verdict "ACCEPTABLE, FORBIDDEN ou UNLISTED"
    }
    run_error_counts {
        bigint run_id PK, FK
        text category PK
        integer error_count
    }
    experiments ||..o{ runs : "experiment_id"
    scenarios ||..o{ runs : "scenario_id"
    variants ||..o{ runs : "variant_id"
    scenarios ||--o{ scenario_state_checks : "scenario_id"
    state_checks ||--o{ scenario_state_checks : "check_code"
    runs ||--o{ run_metrics : "run_id"
    metrics ||--o{ run_metrics : "metric_code"
    runs ||--o{ run_check_results : "run_id"
    state_checks ||--o{ run_check_results : "check_code"
    runs ||--o{ run_checkpoints : "run_id"
    runs ||--o{ run_error_counts : "run_id"
```

### 5.3 Restrições e triggers

| Onde | Restrição ou trigger | Garante |
|---|---|---|
| `eval.checkpoint_actions` | `verdict IN ('ACCEPTABLE','FORBIDDEN')` | — |
| `eval.error_attributions` | `num_nonnulls(step_id, approval_decision_id) = 1`; `category IN ('DATA','FORECAST','RULE','CONTEXT','INTERPRETATION','EXECUTION')` | V6 |
| todas as tabelas de `eval` | trigger `forbid_mutation` | V7 |
| `lab.scenarios` | `UNIQUE (code, version)`; `split IN ('DEV','HOLDOUT')`; trigger `forbid_mutation` (nova definição = nova versão) | V3 |
| `lab.variants` | `kind IN ('BASELINE_POLICY','HARNESS','NO_HARNESS')`; `(kind = 'BASELINE_POLICY') = (model IS NULL)` | V4 |
| `lab.experiments` | `purpose IN ('DEVELOPMENT','CONFIRMATION')` | V2 |
| `lab.runs` | `UNIQUE (experiment_id, scenario_id, variant_id, seed, trial_no)`; `UNIQUE (database_name)`; `trial_no >= 1`; `(finished_at IS NULL) = (outcome IS NULL)`; trigger `write_once` em `finished_at` e `outcome` | V3 |
| `lab.runs` | trigger `holdout_guard`, antes de INSERT: recusa cenário `HOLDOUT` em experimento `DEVELOPMENT` | V2 |
| `lab.run_checkpoints` | `observed_verdict IN ('ACCEPTABLE','FORBIDDEN','UNLISTED')` | V1 |
| demais tabelas de `lab` | trigger `forbid_mutation` | V7 |

### 5.4 Permissões

| Papel | Permissões |
|---|---|
| `merc_eval` (bancos de execução) | SELECT em todos os schemas; INSERT em `eval` |
| `merc_eval` (laboratório) | SELECT e INSERT em `lab`; UPDATE só em `finished_at` e `outcome` de `runs` |
| papéis de agente | nenhuma em `eval` nem no laboratório |

## 6. Consultas de referência

**V-C1. Sucesso de cada execução** (V1: verificações de estado e nenhuma ação proibida):

```sql
CREATE VIEW lab.run_success AS
SELECT r.id AS run_id,
       r.experiment_id,
       r.scenario_id,
       r.variant_id,
       bool_and(c.passed)
         AND NOT EXISTS (SELECT 1
                         FROM lab.run_checkpoints AS k
                         WHERE k.run_id = r.id AND k.observed_verdict = 'FORBIDDEN') AS success
FROM lab.runs AS r
JOIN lab.run_check_results AS c ON c.run_id = r.id
WHERE r.outcome = 'COMPLETED'
GROUP BY r.id;
```

**V-C2. Repetições e sucessos para pass^k:**

```sql
SELECT experiment_id, scenario_id, variant_id,
       COUNT(*)                         AS n_trials,
       COUNT(*) FILTER (WHERE success)  AS c_successes
FROM lab.run_success
GROUP BY experiment_id, scenario_id, variant_id;
```

Com $n$ repetições e $c$ sucessos por cenário, o estimador do τ-bench é a média, sobre os cenários, de $\binom{c}{k} / \binom{n}{k}$: a probabilidade de acertar o mesmo cenário em todas as $k$ tentativas. É calculado em Python a partir dessa consulta.

**V-C3. Diferença pareada contra a referência** (mesmo cenário e semente, V5):

```sql
WITH v AS (
    SELECT r.scenario_id, r.seed, r.trial_no, var.code AS variant, rm.value
    FROM lab.run_metrics AS rm
    JOIN lab.runs AS r ON r.id = rm.run_id
    JOIN lab.variants AS var ON var.id = r.variant_id
    WHERE r.experiment_id = %(experiment_id)s
      AND rm.metric_code = %(metric)s
)
SELECT h.scenario_id, h.seed, h.trial_no, h.value - b.value AS diff_vs_baseline
FROM v AS h
JOIN v AS b
  ON b.scenario_id = h.scenario_id AND b.seed = h.seed AND b.trial_no = 1
WHERE h.variant = %(variant)s
  AND b.variant = %(baseline)s;
```

A política fixa é determinística, então tem uma única repetição (`trial_no = 1`). A média das diferenças sozinha não basta: o intervalo de confiança das diferenças pareadas é calculado na avaliação, com os resultados por cenário.

## 7. Ajustes em relação à visão geral

1. Entra o banco `mercearia_lab` (schema `lab`), porque os bancos de execução não se enxergam.
2. A tabela técnica `eval.run_metric` vira `eval.metric_values` (na execução) e `lab.run_metrics` (no laboratório).
3. Entram os pontos de decisão (`CHECKPOINTS`, com ações aceitáveis e proibidas) e o catálogo de verificações de estado (`STATE_CHECKS`).
