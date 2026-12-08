# Modelo de dados: visão geral

> **Desenho-alvo, nível conceitual.** Este arquivo é o mapa do banco: notação, regras de negócio, entidades e relacionamentos de todas as áreas, schemas e permissões. Os modelos lógico e físico de cada área ficam nos arquivos seguintes desta pasta. O estado real está no [README](../../README.md).

## 1. Três níveis de modelagem

| Nível | Pergunta que responde | Base | Onde |
|---|---|---|---|
| Conceitual | Quais conceitos do negócio existem e como se relacionam? | Chen (1976), modelo entidade-relacionamento | este arquivo |
| Lógico | Quais relações, atributos, domínios, chaves e dependências funcionais? | Codd (1970), modelo relacional | arquivos por área |
| Físico | Quais tabelas, tipos, restrições, índices, triggers, views e permissões no PostgreSQL 18? | documentação do PostgreSQL | arquivos por área |

O nível conceitual não mostra colunas de propósito: ele fixa o **significado** antes da implementação.

## 2. Como ler os diagramas

Notação pé de galinha (Information Engineering), como o Mermaid desenha:

| Cardinalidade | Símbolo desenhado | No código Mermaid (esquerda / direita) |
|---|---|---|
| exatamente um | dois traços | `\|\|` / `\|\|` |
| zero ou um | círculo e traço | `\|o` / `o\|` |
| um ou mais | pé de galinha e traço | `}\|` / `\|{` |
| zero ou mais | pé de galinha e círculo | `}o` / `o{` |

- **Linha contínua:** relacionamento identificador. A entidade filha só existe dentro da mãe e é identificada por ela mais um discriminador (por exemplo, o item 2 do cupom 815).
- **Linha tracejada:** relacionamento não identificador. A entidade tem identidade própria e apenas referencia a outra.

Exemplo de leitura: `SALE ||--|{ SALE_LINE` significa que cada cupom tem **um ou mais** itens e cada item pertence a **exatamente um** cupom.

## 3. Regras de negócio representadas

Status: **confirmada** (está no documento de requisitos), **validada** (decidida com o proprietário) ou **proposta** (decisão de modelagem aprovada junto com este arquivo).

| # | Regra | Fonte | Status |
|---|---|---|---|
| R1 | Existe um único saldo oficial de estoque vendável por produto e local. | requisitos, Estoque | confirmada |
| R2 | Todo saldo é explicado por movimentações registradas. | requisitos, Estoque | confirmada |
| R3 | Uma correção é um novo lançamento vinculado ao original; nada é apagado. | requisitos, Estoque | confirmada |
| R4 | Cada registro guarda o instante do fato e o instante em que ficou disponível. | requisitos, Estoque | confirmada |
| R5 | Uma venda confirmada baixa o estoque uma única vez. | requisitos, Estoque | confirmada |
| R6 | No recebimento entram só as unidades aceitas; as avariadas viram ocorrência vinculada ao pedido. | requisitos, Estoque | confirmada |
| R7 | Uma perda depois do recebimento gera baixa quando registrada. | requisitos, Estoque | confirmada |
| R8 | A contagem física é uma observação (local, produto, instante) que pode motivar investigação ou ajuste. | requisitos, Estoque | confirmada |
| R9 | Proposta, aprovação, envio, confirmação, recebimento parcial e conclusão são estados distintos. | requisitos, Estoque | confirmada |
| R10 | Em entrega parcial, o restante fica pendente; cancelar o saldo ou aceitar substituição exige aprovação. | requisitos, Estoque | confirmada |
| R11 | A proposta é consolidada por fornecedor, e o aprovador pode retirar ou ajustar itens, com recálculo. | requisitos, Cotação | confirmada |
| R12 | A aprovação vale para a versão exata da proposta; reenvios e confirmações duplicadas são idempotentes. | requisitos, Cotação | confirmada |
| R13 | No piloto, todo pedido exige aprovação humana; a primeira compra com fornecedor novo sempre exige. | requisitos, Cotação | confirmada |
| R14 | A origem de cada oferta é preservada. | requisitos, Cotação | confirmada |
| R15 | Um fornecedor novo pode ser pré-cadastrado como candidato. | requisitos, Cotação | confirmada |
| R16 | Cobertura, nível de serviço, orçamento, piso de margem, espaço e limites de perda são parâmetros rastreáveis por loja. | requisitos, Política | confirmada |
| R17 | O agente só enxerga os registros que a loja teria naquele instante; estoque físico e demanda real ficam com o simulador e o avaliador. | requisitos, Estoque | confirmada |
| R18 | Cada papel de agente tem contrato e permissões próprios. | requisitos, Arquitetura | confirmada |
| R19 | A venda é um cupom com um ou mais itens. | decisão de 08/12/2026 | validada |
| R20 | Margem e capital em estoque usam custo médio ponderado. | decisão de 08/12/2026 | validada |
| R21 | Condições comerciais ficam em tabela versionada (fonte dos cálculos); documentos dos fornecedores servem ao RAG. | decisão de 08/12/2026 | validada |
| R22 | A validade é controlada pela vida útil do produto, sem lotes. | decisão de 07/12/2026 | validada |
| R23 | O preço de venda tem histórico por loja, vigente a partir de um instante. | necessário para faturamento e margem | proposta |
| R24 | Categoria é uma entidade própria; metas e sortimento por categoria virão depois. | requisitos citam categorias | proposta |
| R25 | Cada versão de proposta recebe no máximo uma decisão humana (aprovar ou rejeitar). | consequência de R12 | proposta |

## 4. Modelo conceitual

### 4.1 Loja, catálogo, estoque e vendas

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

### 4.2 Fornecedores, política e compras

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
```

### 4.3 Harness, simulação e avaliação

```mermaid
erDiagram
    STORE ||..o{ CASE : "abre"
    PRODUCT ||..o{ CASE : "é tratado em"
    CASE ||--|{ CASE_STEP : "avança em"
    CASE_STEP ||--o{ TOOL_CALL : "executa"
    CASE_STEP ||--o{ LLM_CALL : "consulta"
    CASE ||..o{ PENDING_REQUEST : "aguarda"
    COUNT_REQUEST |o..o{ PENDING_REQUEST : "é aguardado em"
    QUOTE_REQUEST |o..o{ PENDING_REQUEST : "é aguardado em"
    PURCHASE_ORDER |o..o{ PENDING_REQUEST : "é aguardado em"
    CASE ||..o{ EVIDENCE : "reúne"
    CASE ||..o{ CASE_PROPOSAL_ITEM : "produz"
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
```

## 5. Mapa de entidades

| Entidade | Significado | Schema | Incremento |
|---|---|---|---|
| STORE | loja | core | 1 |
| LOCATION | local de estoque da loja (no piloto, a área de venda) | core | 1 |
| CATEGORY | categoria de produto | core | 1 |
| PRODUCT | produto do catálogo: SKU `SIM-*`, código de barras fictício, vida útil | core | 1 |
| PRODUCT_PRICE | preço de venda de um produto em uma loja, vigente a partir de um instante | core | 1 |
| SUPPLIER | fornecedor cadastrado ou candidato | core | 1 |
| SUPPLIER_PRODUCT | como um fornecedor vende um produto: embalagem, lote mínimo, prazo acordado | core | 1 |
| SUPPLIER_TERMS | condições comerciais versionadas: pedido mínimo, frete, frete grátis | core | 1 |
| STOCK_MOVEMENT | lançamento do livro-razão de estoque | core | 1 |
| STOCK_BALANCE | saldo e custo médio atuais por local e produto (projeção do ledger) | core | 1 |
| SALE / SALE_LINE | cupom de venda e seus itens | core | 1 |
| PHYSICAL_COUNT | contagem física registrada | core | 1 |
| STOCK_ADJUSTMENT | ajuste de estoque com motivo e evidência | core | 1 |
| STORE_POLICY / PRODUCT_POLICY | parâmetros da política por loja e por produto, versionados | core | 3 |
| POLICY_RUN | resultado da política em um instante: S, posição, necessidade, data de risco | core | 3 |
| QUOTE_REQUEST / QUOTE_REQUEST_ITEM | pedido de cotação a um fornecedor e seus itens | core | 3 |
| SUPPLIER_MESSAGE | mensagem enviada ou recebida de um fornecedor, com o texto bruto | core | 3 |
| OFFER | oferta normalizada, sempre com a fonte | core | 3 |
| PROPOSAL / PROPOSAL_VERSION / PROPOSAL_ITEM | proposta por fornecedor, suas versões e itens justificados | core | 3 |
| APPROVAL_DECISION | decisão humana sobre uma versão: aprovar ou rejeitar | core | 3 |
| PURCHASE_ORDER / PO_LINE | pedido de compra e suas linhas | core | 3 |
| PO_CONFIRMATION | confirmação do fornecedor: quantidade e data prevista | core | 3 |
| RECEIPT / RECEIPT_LINE | recebimento e suas linhas, com aceitas e avariadas | core | 3 |
| OCCURRENCE | ocorrência em uma linha do pedido: avaria, falta, atraso | core | 3 |
| PO_CHANGE_REQUEST | mudança que exige aprovação: cancelar saldo, aceitar substituição | core | 4 |
| COUNT_REQUEST | pedido de contagem ao repositor | core | 5 |
| SUPPLIER_DOCUMENT / DOCUMENT_CHUNK | documento de fornecedor e seus trechos para busca (RAG) | core | 6 |
| CASE / CASE_STEP | caso de abastecimento e cada passo: observação, ação, resultado | agent | 5 |
| TOOL_CALL / LLM_CALL | chamada de ferramenta e chamada ao modelo: tokens, latência, custo | agent | 5 |
| PENDING_REQUEST | pendência de um caso, com prazo | agent | 5 |
| EVIDENCE | evidência anexada a um caso | agent | 5 |
| CASE_PROPOSAL_ITEM | ligação entre um caso e o item de proposta que ele produziu | agent | 5 |
| DEMAND_EVENT | procura real de um cliente: atendida ou perdida | sim | 2 |
| PHYSICAL_MOVEMENT / PHYSICAL_STOCK | movimentos e saldo do estoque físico real | sim | 2 |
| HIDDEN_DAMAGE | avaria que a loja ainda não registrou | sim | 2 |
| ERROR_ATTRIBUTION | causa atribuída a um erro: dado, previsão, regra, contexto, interpretação ou execução | eval | 7 |

Tabelas técnicas, sem significado de negócio próprio, aparecem só no nível físico: `core.store_clock` (1), `sim.run` e `sim.scheduled_event` (2), `core.outbox` (3) e `eval.run_metric` (7).

## 6. Schemas e direção das dependências

Regra: **a loja (`core`) não depende de ninguém**. Os outros schemas apontam para ela, nunca o contrário. Assim a política de referência (incremento 3) funciona sem o harness, e o simulador pode um dia ser trocado por uma loja real sem mudar `core`.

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

## 7. Papéis e permissões

| Papel | `core` | `agent` | `sim` | `eval` | `replenishment_view` | `supplier_view` |
|---|---|---|---|---|---|---|
| `merc_admin` | dono | dono | dono | dono | dono | dono |
| `merc_domain` | SELECT, INSERT; UPDATE só em colunas de estado; nada em tabelas de fatos | SELECT, INSERT, UPDATE | — | — | — | — |
| `merc_simulator` | SELECT | — | SELECT, INSERT, UPDATE | — | — | — |
| `merc_replenishment_agent` | — | — | — | — | SELECT | — |
| `merc_supplier_agent` | — | — | — | — | — | SELECT |
| `merc_eval` | SELECT | SELECT | SELECT | SELECT, INSERT | SELECT | SELECT |

- "Colunas de estado" (como `status` de propostas e pedidos) usam `GRANT UPDATE (coluna)`, recurso do PostgreSQL para permissão por coluna.
- O simulador registra os eventos da loja (vendas, recebimentos) pelos serviços de domínio, com `merc_domain`, e a verdade do mundo com `merc_simulator`.
- Só `supplier_view` expõe o texto bruto das mensagens e os trechos de documentos. O agente de abastecimento não tem acesso a esse texto nem por engano.

## 8. Decisões de modelagem

| # | Decisão | Motivo |
|---|---|---|
| DB1 | Chave primária `bigint GENERATED ALWAYS AS IDENTITY`; códigos de negócio com `UNIQUE` (SKU, código da loja, `PO-0013`). | validada em 08/12/2026; legível em consultas |
| DB2 | Dinheiro em `numeric(12,2)`; custo médio em `numeric(12,4)`; quantidades em `integer` (unidades); instantes em `timestamptz`; datas previstas em `date`. | sem erro de arredondamento de ponto flutuante; o custo médio precisa de mais casas |
| DB3 | Conjuntos fechados (tipo de movimento, status) em `text` com `CHECK`, não `ENUM`. | acrescentar um valor é trocar uma restrição, sem `ALTER TYPE` |
| DB4 | Tabelas de fatos só recebem INSERT (ledger, vendas, contagens, mensagens, ofertas, decisões, confirmações, recebimentos); uma trigger bloqueia UPDATE e DELETE. | trilha auditável (R2, R3) |
| DB5 | Todo fato tem `occurred_at` e `recorded_at`, com `CHECK (recorded_at >= occurred_at)`. | R4, R17 |
| DB6 | Redundância controlada: `stock_balances` deriva do ledger por trigger na mesma transação; os instantes do movimento copiam os do fato de origem. | consulta por tempo sem junções; invariante coberto por teste |
| DB7 | Arcos exclusivos em vez de referência polimórfica: o movimento tem uma FK por origem possível (item de venda, linha de recebimento, ajuste) e um `CHECK` exige a combinação certa para cada tipo. | toda referência garantida por FK; o par `ref_type/ref_id` não tem integridade |
| DB8 | Idempotência por chave natural única do evento: referência externa do cupom, id da mensagem do fornecedor, aprovação → pedido, chave do movimento. | R5, R12 |
| DB9 | Parâmetros e condições versionados por `valid_from`: vale a versão de maior `valid_from` ≤ agora. Propostas versionadas em linhas, com hash do conteúdo. | R12, R16, R21 |
| DB10 | `core` não referencia outros schemas; `agent`, `sim` e `eval` referenciam `core`. | a loja funciona sem harness e sem simulador |
| DB11 | Nomes em `snake_case`, tabelas no plural, PK `id`, FK `<entidade>_id`, instantes `_at`, datas `_on`, quantidades `_qty`, booleanos `is_`. | consultas previsíveis |

## 9. Ajustes em relação ao plano inicial

1. Os documentos de fornecedores saem do schema `docs` e entram em `core`: são registros recebidos pela loja, e assim `core` continua sem depender de outro schema (DB10).
2. `agent_view` vira dois schemas, `replenishment_view` e `supplier_view`, um por papel de agente (R18).
3. Papéis: `merc_agent_ro` dá lugar a `merc_replenishment_agent` e `merc_supplier_agent`, e entra `merc_simulator`.
4. O relógio simulado vira `core.store_clock` (o "agora" da loja), lido pela função `core.store_now()`. Numa loja real, a função passaria a devolver `now()`.

## 10. Fora do piloto

Pagamentos (chegam com o checkout), lotes e FEFO, polos e sortimento mínimo por polo, agente de oportunidades e testes de lançamento. A estrutura já aceita várias lojas e locais.

## Referências

- Codd, E. F. *A Relational Model of Data for Large Shared Data Banks*. Communications of the ACM, 1970. https://doi.org/10.1145/362384.362685
- Codd, E. F. *The Relational Model for Database Management: Version 2*. Addison-Wesley, 1990.
- Chen, P. P. *The Entity-Relationship Model: Toward a Unified View of Data*. ACM TODS, 1976. https://doi.org/10.1145/320434.320440
- Elmasri, R.; Navathe, S. *Fundamentals of Database Systems*.
- Silberschatz, A.; Korth, H.; Sudarshan, S. *Database System Concepts*.
