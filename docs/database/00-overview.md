# Modelo de dados: visão geral

> O mapa do banco: regras, entidades, relacionamentos, schemas e permissões. Os modelos lógico e físico ficam nos arquivos de cada área. ✅ marca o que já existe; o estado real está no [README](../../README.md).

## 1. Como ler

| Nível | Responde | Base | Onde |
|---|---|---|---|
| Conceitual | quais conceitos existem e como se relacionam | Chen (1976) | este arquivo |
| Lógico | relações, chaves e dependências | Codd (1970) | arquivos por área |
| Físico | tabelas, tipos, restrições, triggers, views e permissões | PostgreSQL 18 | arquivos por área |

| Arquivo | Área | Incremento |
|---|---|---|
| [10-store-inventory.md](10-store-inventory.md) | loja, catálogo, estoque e vendas | 1 ✅ |
| [20-simulation.md](20-simulation.md) | simulação: a verdade do mundo | 2 ✅ |
| [30-purchasing.md](30-purchasing.md) | política, cotações e compras | 3 (em andamento), 4 e 6 |
| [40-harness.md](40-harness.md) | casos, passos e rastreabilidade | 5 |
| [50-evaluation.md](50-evaluation.md) | avaliação e laboratório | 7 |

Os diagramas usam a notação pé de galinha:

| Símbolo | Lado esquerdo / direito no Mermaid | Significa |
|---|---|---|
| dois traços | `\|\|` / `\|\|` | exatamente um |
| círculo e traço | `\|o` / `o\|` | zero ou um |
| pé de galinha e traço | `}\|` / `\|{` | um ou mais |
| pé de galinha e círculo | `}o` / `o{` | zero ou mais |

Linha contínua: a filha só existe dentro da mãe (o item 2 do cupom 815). Linha tracejada: a entidade tem identidade própria e só referencia a outra. Exemplo: `SALE ||--|{ SALE_LINE` lê-se "cada cupom tem um ou mais itens, e cada item pertence a exatamente um cupom".

## 2. Regras de negócio

Origem: **requisitos** (documento de requisitos), **decidida** (com você, na data) ou **proposta** (decisão de modelagem).

| # | Regra | Origem |
|---|---|---|
| R1 | Há um único saldo oficial por produto e local. | requisitos |
| R2 | Todo saldo é explicado por lançamentos registrados. | requisitos |
| R3 | Correção é um lançamento novo ligado ao original; nada é apagado. | requisitos |
| R4 | Cada registro guarda quando o fato aconteceu e quando ficou disponível. | requisitos |
| R5 | Uma venda baixa o estoque uma única vez. | requisitos |
| R6 | No recebimento entram só as unidades aceitas; as avariadas viram ocorrência do pedido. | requisitos |
| R7 | Uma perda depois do recebimento vira baixa quando registrada. | requisitos |
| R8 | A contagem física é uma observação que pode motivar investigação ou ajuste. | requisitos |
| R9 | Proposta, aprovação, envio, confirmação, recebimento parcial e conclusão são estados distintos. | requisitos |
| R10 | Em entrega parcial, o resto fica pendente; cancelar ou substituir exige aprovação. | requisitos |
| R11 | A proposta é por fornecedor, e o aprovador pode retirar ou ajustar itens. | requisitos |
| R12 | A aprovação vale para a versão exata; reenvios e confirmações repetidas não duplicam nada. | requisitos |
| R13 | No piloto, todo pedido exige aprovação humana. | requisitos |
| R14 | A origem de cada oferta é guardada. | requisitos |
| R15 | Um fornecedor novo pode entrar como candidato. | requisitos |
| R16 | Cobertura, nível de serviço, orçamento, margem, espaço e perdas são parâmetros por loja. | requisitos |
| R17 | O agente só vê o que a loja saberia naquele instante; a verdade do mundo fica com o simulador e o avaliador. | requisitos |
| R18 | Cada papel de agente tem contrato e permissões próprios. | requisitos |
| R19 | A venda é um cupom com um ou mais itens. | decidida, 08/12/2026 |
| R20 | Margem e capital em estoque usam custo médio ponderado. | decidida, 08/12/2026 |
| R21 | Condições comerciais ficam em tabela versionada; documentos de fornecedor servem ao RAG. | decidida, 08/12/2026 |
| R22 | A validade é controlada pela vida útil do produto, sem lotes. | decidida, 07/12/2026 |
| R23 | O preço de venda tem histórico por loja, com início de vigência. | proposta |
| R24 | Categoria é uma entidade própria. | proposta |
| R25 | Cada versão de proposta recebe no máximo uma decisão humana. | proposta |

## 3. Modelo conceitual

### 3.1 Loja, catálogo, estoque e vendas

```mermaid
erDiagram
    STORE ||--o{ LOCATION : "possui"
    STORE ||--o{ PRODUCT_PRICE : "pratica"
    PRODUCT ||--o{ PRODUCT_PRICE : "tem preço"
    CATEGORY ||..o{ PRODUCT : "classifica"
    SUPPLIER ||--o{ SUPPLIER_PRODUCT : "fornece"
    PRODUCT ||--o{ SUPPLIER_PRODUCT : "é fornecido como"
    SUPPLIER ||--o{ SUPPLIER_TERMS : "acorda"
    LOCATION ||..o{ STOCK_MOVEMENT : "registra"
    PRODUCT ||..o{ STOCK_MOVEMENT : "movimenta"
    STOCK_MOVEMENT |o..o{ STOCK_MOVEMENT : "corrige"
    LOCATION ||--o{ STOCK_BALANCE : "mantém"
    PRODUCT ||--o{ STOCK_BALANCE : "tem saldo"
    STORE ||..o{ SALE : "emite"
    SALE ||--|{ SALE_LINE : "contém"
    PRODUCT ||..o{ SALE_LINE : "é vendido em"
    SALE_LINE |o..|| STOCK_MOVEMENT : "gera"
    LOCATION ||..o{ PHYSICAL_COUNT : "é contado em"
    PRODUCT ||..o{ PHYSICAL_COUNT : "é contado"
    LOCATION ||..o{ COUNT_REQUEST : "recebe"
    PRODUCT ||..o{ COUNT_REQUEST : "é solicitado"
    COUNT_REQUEST |o..o| PHYSICAL_COUNT : "é atendido por"
    PHYSICAL_COUNT |o..o{ STOCK_ADJUSTMENT : "motiva"
    STOCK_ADJUSTMENT |o..|| STOCK_MOVEMENT : "gera"
```

### 3.2 Fornecedores, política e compras

```mermaid
erDiagram
    STORE ||--o{ STORE_POLICY : "parametriza"
    STORE ||--o{ PRODUCT_POLICY : "parametriza"
    PRODUCT ||--o{ PRODUCT_POLICY : "é parametrizado"
    STORE ||..o{ POLICY_RUN : "calcula"
    PRODUCT ||..o{ POLICY_RUN : "é avaliado"
    SUPPLIER ||..o{ SUPPLIER_DOCUMENT : "publica"
    SUPPLIER_DOCUMENT ||--|{ DOCUMENT_CHUNK : "é dividido em"
    SUPPLIER ||..o{ QUOTE_REQUEST : "recebe"
    QUOTE_REQUEST ||--|{ QUOTE_REQUEST_ITEM : "contém"
    PRODUCT ||..o{ QUOTE_REQUEST_ITEM : "é cotado"
    SUPPLIER ||..o{ SUPPLIER_MESSAGE : "troca"
    QUOTE_REQUEST |o..o{ SUPPLIER_MESSAGE : "gera conversa"
    PURCHASE_ORDER |o..o{ SUPPLIER_MESSAGE : "gera conversa"
    SUPPLIER_PRODUCT ||..o{ OFFER : "é ofertado"
    QUOTE_REQUEST_ITEM |o..o{ OFFER : "é respondido por"
    SUPPLIER_MESSAGE |o..o{ OFFER : "é fonte de"
    SUPPLIER_DOCUMENT |o..o{ OFFER : "é fonte de"
    STORE ||..o{ PROPOSAL : "recebe"
    SUPPLIER ||..o{ PROPOSAL : "é destino de"
    PROPOSAL ||--|{ PROPOSAL_VERSION : "versiona"
    PROPOSAL_VERSION ||--|{ PROPOSAL_ITEM : "contém"
    OFFER ||..o{ PROPOSAL_ITEM : "sustenta"
    POLICY_RUN ||..o{ PROPOSAL_ITEM : "justifica"
    PROPOSAL_VERSION ||--o| APPROVAL_DECISION : "recebe"
    APPROVAL_DECISION ||..o| PURCHASE_ORDER : "autoriza"
    SUPPLIER ||..o{ PURCHASE_ORDER : "atende"
    PURCHASE_ORDER ||--|{ PO_LINE : "contém"
    PRODUCT ||..o{ PO_LINE : "é pedido"
    PROPOSAL_ITEM ||..o| PO_LINE : "origina"
    PO_LINE ||..o{ PO_CONFIRMATION : "é confirmada"
    SUPPLIER_MESSAGE |o..o{ PO_CONFIRMATION : "comprova"
    PURCHASE_ORDER ||..o{ RECEIPT : "é recebido"
    RECEIPT ||--|{ RECEIPT_LINE : "contém"
    PO_LINE ||..o{ RECEIPT_LINE : "é recebida"
    RECEIPT_LINE |o..o| STOCK_MOVEMENT : "gera"
    PO_LINE ||..o{ OCCURRENCE : "registra"
    RECEIPT_LINE |o..o{ OCCURRENCE : "evidencia"
    PO_LINE ||..o{ PO_CHANGE_REQUEST : "pode mudar por"
    PROPOSAL_ITEM ||--o{ PROPOSAL_ITEM_ALTERNATIVE : "compara"
    OFFER ||--o{ PROPOSAL_ITEM_ALTERNATIVE : "é alternativa em"
    APPROVAL_DECISION ||..o{ EXECUTION_ATTEMPT : "é executada em"
    PURCHASE_ORDER |o..o{ EXECUTION_ATTEMPT : "resulta de"
```

`OCCURRENCE` é um conceito do negócio implementado como view, derivada dos recebimentos e das confirmações.

### 3.3 Harness, simulação e avaliação

```mermaid
erDiagram
    STORE ||..o{ CASE : "abre"
    PRODUCT ||..o{ CASE : "é tratado em"
    CASE ||--|{ CASE_STEP : "avança em"
    CASE_STEP ||--o{ TOOL_CALL : "executa"
    CASE_STEP ||--o{ LLM_CALL : "consulta"
    CASE_STEP ||..o{ PENDING_REQUEST : "cria"
    COUNT_REQUEST |o..o{ PENDING_REQUEST : "é aguardado em"
    QUOTE_REQUEST |o..o{ PENDING_REQUEST : "é aguardado em"
    PURCHASE_ORDER |o..o{ PENDING_REQUEST : "é aguardado em"
    CASE_STEP ||..o{ EVIDENCE : "usa"
    CASE_STEP ||..o{ CASE_PROPOSAL_ITEM : "produz"
    PROPOSAL_ITEM ||..o| CASE_PROPOSAL_ITEM : "vem de"
    LOCATION ||..o{ DEMAND_EVENT : "recebe procura"
    PRODUCT ||..o{ DEMAND_EVENT : "é procurado"
    DEMAND_EVENT |o..o| SALE : "vira venda"
    LOCATION ||--o{ PHYSICAL_STOCK : "guarda de fato"
    PRODUCT ||--o{ PHYSICAL_STOCK : "existe de fato"
    PRODUCT ||..o{ PHYSICAL_MOVEMENT : "move de fato"
    PRODUCT ||..o{ HIDDEN_DAMAGE : "sofre"
    HIDDEN_DAMAGE |o..o| STOCK_ADJUSTMENT : "é descoberta em"
    CASE_STEP |o..o{ ERROR_ATTRIBUTION : "é diagnosticado"
    APPROVAL_DECISION |o..o{ ERROR_ATTRIBUTION : "é diagnosticada"
    CASE_STATE ||--o{ CASE_TRANSITION : "origem ou destino"
    CASE_TRANSITION ||..o{ CASE_STEP : "é aplicada em"
    PRODUCT ||..o{ CHECKPOINT : "é avaliado em"
    CASE_STEP |o..o{ CHECKPOINT : "atende"
```

### 3.4 Laboratório (banco `mercearia_lab`)

```mermaid
erDiagram
    EXPERIMENT ||..o{ RUN : "executa"
    SCENARIO ||..o{ RUN : "é executado em"
    VARIANT ||..o{ RUN : "é testada em"
    SCENARIO ||--o{ SCENARIO_STATE_CHECK : "exige"
    STATE_CHECK ||--o{ SCENARIO_STATE_CHECK : "é exigida em"
    RUN ||--o{ RUN_METRIC : "mede"
    METRIC ||--o{ RUN_METRIC : "é medida em"
    RUN ||--o{ RUN_CHECK_RESULT : "verifica"
    STATE_CHECK ||--o{ RUN_CHECK_RESULT : "é verificada em"
```

## 4. Mapa de entidades

| Entidade | Significado | Schema | Incremento |
|---|---|---|---|
| STORE, LOCATION | loja e local de estoque (no piloto, a área de venda) | core | 1 ✅ |
| CATEGORY, PRODUCT | categoria e produto (SKU `SIM-*`, código de barras fictício, vida útil) | core | 1 ✅ |
| PRODUCT_PRICE | preço de venda por loja, com início de vigência | core | 1 ✅ |
| SUPPLIER, SUPPLIER_PRODUCT, SUPPLIER_TERMS | fornecedor, como ele vende cada produto e suas condições versionadas | core | 1 ✅ |
| STOCK_MOVEMENT, STOCK_BALANCE | lançamento do ledger e saldo derivado com custo médio | core | 1 ✅ |
| SALE, SALE_LINE | cupom de venda e seus itens | core | 1 ✅ |
| PHYSICAL_COUNT, STOCK_ADJUSTMENT | contagem física e ajuste com motivo | core | 1 ✅ |
| STORE_POLICY, PRODUCT_POLICY, POLICY_RUN | parâmetros da política e seu resultado em cada instante | core | 3 |
| QUOTE_REQUEST, QUOTE_REQUEST_ITEM, SUPPLIER_MESSAGE, OFFER | cotação, mensagens com texto bruto e oferta normalizada com a fonte | core | 3 |
| PROPOSAL, PROPOSAL_VERSION, PROPOSAL_ITEM, PROPOSAL_ITEM_ALTERNATIVE | proposta por fornecedor, versões, itens justificados e alternativas | core | 3 |
| APPROVAL_DECISION, EXECUTION_ATTEMPT | sua decisão sobre uma versão e cada tentativa de executá-la | core | 3 |
| PURCHASE_ORDER, PO_LINE, PO_CONFIRMATION | pedido, linhas e confirmação do fornecedor | core | 3 |
| RECEIPT, RECEIPT_LINE, OCCURRENCE | recebimento (aceitas e avariadas) e ocorrência derivada | core | 3 |
| PO_CHANGE_REQUEST | mudança que exige aprovação: cancelar saldo ou substituir | core | 4 |
| COUNT_REQUEST | pedido de contagem ao repositor | core | 5 |
| SUPPLIER_DOCUMENT, DOCUMENT_CHUNK | documento de fornecedor e seus trechos para o RAG | core | 6 |
| CASE, CASE_STEP, CASE_STATE, CASE_TRANSITION | caso de abastecimento, passos e máquina de estados | agent | 5 |
| TOOL_CALL, LLM_CALL | chamadas de tool e de LLM, com tokens, latência e custo | agent | 5 |
| PENDING_REQUEST, EVIDENCE, CASE_PROPOSAL_ITEM | pendência com prazo, evidência e ligação com a proposta | agent | 5 |
| DEMAND_EVENT, PHYSICAL_MOVEMENT, PHYSICAL_STOCK | procura real e estoque físico real | sim | 2 ✅ |
| HIDDEN_DAMAGE | avaria que a loja ainda não registrou | sim | quando um cenário usar |
| ERROR_ATTRIBUTION, CHECKPOINT | causa de cada erro e ponto de decisão esperado | eval | 7 |
| SCENARIO, VARIANT, EXPERIMENT, RUN, METRIC, STATE_CHECK | catálogo e registro das execuções | lab | 7 |

Tabelas técnicas, só no nível físico: `core.store_clock` (1 ✅), `sim.run` (2 ✅), `sim.count_plans` (quando um cenário usar) e `eval.metric_values` (7).

## 5. Schemas e dependências

A loja (`core`) não depende de ninguém: os outros schemas apontam para ela. Assim a política funciona sem o harness, e o simulador pode um dia virar uma loja real sem mudar `core`.

```mermaid
flowchart LR
    CORE["core<br/>registros da loja"]
    AGENT["agent<br/>casos e trilhas"] -->|"FK"| CORE
    SIM["sim<br/>verdade do mundo"] -->|"FK"| CORE
    EVAL["eval<br/>avaliação"] -->|"FK"| CORE
    EVAL -->|"FK"| AGENT
    RV["replenishment_view<br/>views do agente de abastecimento"] -->|"lê"| CORE
    RV -->|"lê"| AGENT
    SV["supplier_view<br/>views do agente de fornecedores"] -->|"lê"| CORE
```

O laboratório `mercearia_lab` fica num banco separado; veja [50-evaluation.md](50-evaluation.md).

## 6. Papéis e permissões

| Papel | `core` | `agent` | `sim` | `eval` | views dos agentes |
|---|---|---|---|---|---|
| `merc_admin` | dono | dono | dono | dono | dono |
| `merc_domain` | SELECT, INSERT; UPDATE só no relógio e em vínculos | SELECT, INSERT; UPDATE só na resolução de pendências | — | — | — |
| `merc_simulator` | SELECT | — | SELECT, INSERT; UPDATE só em vínculos | — | — |
| `merc_replenishment_agent` | — | — | — | — | SELECT em `replenishment_view` |
| `merc_supplier_agent` | — | — | — | — | SELECT em `supplier_view` |
| `merc_eval` | SELECT | SELECT | SELECT | SELECT, INSERT | SELECT |

- As poucas colunas atualizáveis usam `GRANT UPDATE (coluna)`. Status não são colunas (DB12).
- Só `supplier_view` mostra o texto bruto de mensagens e documentos.

## 7. Decisões de modelagem

| # | Decisão | Por quê |
|---|---|---|
| DB1 | PK `bigint GENERATED ALWAYS AS IDENTITY`; códigos de negócio com `UNIQUE` (SKU, `LJ-001`, `PO-0013`). | legível nas consultas |
| DB2 | Dinheiro `numeric(12,2)`, custo médio `numeric(12,4)`, quantidade `integer`, instante `timestamptz`, data prevista `date`. | sem erro de ponto flutuante |
| DB3 | Conjuntos fechados em `text` com `CHECK`, não `ENUM`. | acrescentar valor sem `ALTER TYPE` |
| DB4 | Fatos só recebem INSERT; trigger bloqueia UPDATE e DELETE. | trilha auditável (R2, R3) |
| DB5 | Todo fato tem `occurred_at` e `recorded_at`, com `recorded_at >= occurred_at`. | R4, R17 |
| DB6 | `stock_balances` deriva do ledger por trigger, na mesma transação. | consulta rápida; invariante testado |
| DB7 | Arco exclusivo: o lançamento tem uma FK por origem possível e um `CHECK` exige a certa. | toda referência garantida por FK |
| DB8 | Idempotência por chave natural única do evento (cupom, mensagem, aprovação, lançamento). | R5, R12 |
| DB9 | Parâmetros e condições versionados por `valid_from`; propostas versionadas com hash. | R12, R16, R21 |
| DB10 | `core` não referencia outros schemas. | a loja funciona sozinha |
| DB11 | `snake_case`, tabelas no plural, PK `id`, FK `<entidade>_id`, `_at`, `_on`, `_qty`, `is_`. | consultas previsíveis |
| DB12 | Status, totais e ocorrências são views derivadas dos fatos. | o status nunca diverge ([30-purchasing.md](30-purchasing.md)) |
| DB13 | Vínculos que chegam depois são preenchidos uma única vez (`write_once`). | meio-termo entre imutável e editável |
| DB14 | A máquina de estados do caso é uma tabela de transições com FK. | transição proibida é recusada ([40-harness.md](40-harness.md)) |

**Fora do piloto:** pagamentos, lotes e FEFO, sortimento por polo e agente de oportunidades. A estrutura já aceita várias lojas e locais.

## Referências

- Codd, E. F. *A Relational Model of Data for Large Shared Data Banks*. CACM, 1970. https://doi.org/10.1145/362384.362685
- Codd, E. F. *The Relational Model for Database Management: Version 2*. Addison-Wesley, 1990.
- Chen, P. P. *The Entity-Relationship Model: Toward a Unified View of Data*. ACM TODS, 1976. https://doi.org/10.1145/320434.320440
- Elmasri, R.; Navathe, S. *Fundamentals of Database Systems*.
- Silberschatz, A.; Korth, H.; Sudarshan, S. *Database System Concepts*.
