# Modelo de domínio

> Como o sistema é dividido e quais informações cada parte guarda. Segue o formato de projeto da disciplina (Paulo Borba, CIn/UFPE): primeiro os módulos e suas interfaces, depois as classes de cada módulo. Só os módulos que já têm código aparecem em detalhe; os outros entram aqui quando forem implementados. As tabelas estão em [database/](database/00-overview.md).

## 1. Arquitetura e tecnologias

![Arquitetura e tecnologias](diagrams/arquitetura-tecnologias.svg)

- Nada fala direto com o banco ou com o LLM: tudo passa por uma porta (repositórios e `LLMClient`).
- As etiquetas mudam a cada incremento: verde pronto, amarelo em andamento, cinza planejado.

## 2. Modelo DDD (o que já existe)

![Modelo DDD](diagrams/modelo-ddd.svg)

| Marca | Significa |
|---|---|
| «entity» | tem identidade: dois registros iguais ainda são dois |
| «value object» | só valor, sem identidade e imutável |
| «repository» | guarda e busca objetos para o resto do sistema |
| «service» | operação sem estado próprio |
| ◆ | composição: contém e é dono |
| `*` · `+` · `1` | zero ou mais · um ou mais · exatamente um |
| `i` | interface entre módulos |

### 2.1 Estoque

```mermaid
classDiagram
  direction LR
  class InventoryService {
    <<service>>
    open_stock()
    record_sale()
    record_count()
    record_adjustment()
    correct_movement()
  }
  class InventoryRepository {
    <<repository>>
    balance(location, product)
    count_divergence(count)
  }
  class Sale {
    <<entity>>
    external_ref
    channel
  }
  class SaleLine {
    <<value object>>
    qty
    unit_price
  }
  class StockMovement {
    <<entity>>
    kind
    qty_delta
    unit_cost
  }
  class StockAdjustment {
    <<entity>>
    reason
    authorized_by
  }
  class PhysicalCount {
    <<entity>>
    counted_qty
  }
  class StockBalance {
    <<value object>>
    on_hand_qty
    avg_unit_cost
  }
  InventoryService --> InventoryRepository
  InventoryRepository --> "*" StockMovement
  Sale "1" *-- "1..*" SaleLine
  SaleLine --> "1" StockMovement : baixa
  StockAdjustment --> "1" StockMovement : gera
  StockAdjustment --> "0..1" PhysicalCount : motivado por
  StockMovement --> "0..1" StockMovement : corrige
  StockBalance ..> "*" StockMovement : soma de
```

- `StockMovement` é o centro: o saldo é a soma dos lançamentos. Nada é alterado; uma correção é um lançamento novo ligado ao original.
- `StockBalance` é derivado. Poderia ser calculado a cada consulta; existe para a leitura ser rápida e é mantido por trigger.
- `Sale` contém os itens porque a venda é gravada inteira ou não é gravada (R5: cada item baixa exatamente uma vez).

### 2.2 Simulação

```mermaid
classDiagram
  direction LR
  class Scenario {
    <<value object>>
    starts_on
    horizon_days
    weekday_factors
    sync_delay_minutes
  }
  class ProductDemand {
    <<value object>>
    sku
    mean_daily
    opening_qty
  }
  class RandomStreams {
    <<value object>>
    seed
  }
  class PoissonDemand {
    <<service>>
    customers(day)
  }
  class SyncDelays {
    <<service>>
    draw(sku, day, count)
  }
  class Customer {
    <<value object>>
    arrives_at
    sku
    qty
  }
  class World {
    <<entity>>
    serve(customer)
    on_hand(sku)
  }
  class DemandOutcome {
    <<value object>>
    fulfilled_qty
    planned_recorded_at
  }
  class WorldRecorder {
    <<repository>>
    record_demand(outcomes)
    link_sales(links)
  }
  Scenario "1" *-- "1..*" ProductDemand
  PoissonDemand --> Scenario
  PoissonDemand --> RandomStreams
  SyncDelays --> RandomStreams
  PoissonDemand ..> "*" Customer : gera
  World ..> Customer : atende
  DemandOutcome --> "1" Customer
  WorldRecorder --> "*" DemandOutcome : grava
  class SimulationEngine {
    <<service>>
    run(scenario, seed)
  }
  class SimulationReport {
    <<value object>>
    events_hash
    lost_revenue
  }
  SimulationEngine --> PoissonDemand
  SimulationEngine --> World
  SimulationEngine --> WorldRecorder
  SimulationEngine ..> "1" SimulationReport : gera
```

- `World` é a única entidade: guarda o estoque físico real, que só o simulador conhece (S1) e nunca fica negativo (S2).
- Cenário, cliente e resultado são valores: o mesmo cenário com a mesma semente reproduz a mesma execução.
- `RandomStreams` separa os sorteios por fonte, produto e dia: mudar a política não muda a procura, e a comparação entre variantes fica justa.
- `SimulationEngine` faz os dias passarem e chama o Estoque pela porta `StoreRegister`. O `SimulationReport` traz o hash dos eventos: mesma semente, mesmo hash.

### 2.3 Reposição

```mermaid
classDiagram
  direction LR
  class ReplenishmentReview {
    <<service>>
    run(store_code)
  }
  class ReplenishmentRepository {
    <<repository>>
    stock_history()
    record_runs()
  }
  class DaySales {
    <<value object>>
    sold_qty
    available
  }
  class DemandEstimate {
    <<value object>>
    mean_daily
    std_daily
  }
  class PolicyParameters {
    <<value object>>
    review_period_days
    service_level
  }
  class LeadTime {
    <<value object>>
    days
    from_terms()
  }
  class TargetLevel {
    <<value object>>
    safety_stock
    target_qty
  }
  class InventoryPosition {
    <<value object>>
    on_hand_qty
    on_order_qty
  }
  class PolicyRun {
    <<value object>>
    net_need_qty
    stockout_risk_on
    lost_units_if_wait
  }
  class RoundedOrder {
    <<value object>>
    packs
    explain()
  }
  ReplenishmentReview --> ReplenishmentRepository
  ReplenishmentRepository --> "*" PolicyRun : grava
  DemandEstimate ..> "2..*" DaySales : média dos disponíveis
  PolicyRun --> "1" DemandEstimate
  PolicyRun --> "1" PolicyParameters
  PolicyRun --> "1" LeadTime
  PolicyRun --> "1" TargetLevel
  PolicyRun --> "1" InventoryPosition
```

- Tudo é conta pura sobre valores imutáveis: o mesmo histórico dá o mesmo S, e os testes refazem o exemplo do plano (S = 45, pedido de 18 un).
- `DaySales.available` separa procura baixa de produto em falta: dias com falta não entram na média (procura censurada).
- `PolicyRun` é a evidência mostrada ao aprovador: entradas e saídas do cálculo. O banco confere a posição e a necessidade ao gravar.
- `RoundedOrder` (caixas inteiras, com o excesso explicado) é usado por `item_from_policy` para montar o item da proposta (seção 2.5).

### 2.4 Fornecimento

```mermaid
classDiagram
  direction LR
  class SourcingService {
    <<service>>
    request_quote()
    record_message()
    record_offer()
  }
  class SourcingRepository {
    <<repository>>
    quote_status()
  }
  class QuoteRequest {
    <<entity>>
    external_ref
    reply_deadline_at
  }
  class QuoteRequestItem {
    <<value object>>
    needed_qty
    needed_by_on
  }
  class SupplierMessage {
    <<entity>>
    direction
    body
  }
  class Offer {
    <<entity>>
    unit_price
    verdict
  }
  SourcingService --> SourcingRepository
  QuoteRequest "1" *-- "1..*" QuoteRequestItem
  SupplierMessage --> "0..1" QuoteRequest : responde
  Offer --> "1" SupplierMessage : origem
  Offer --> "0..1" QuoteRequestItem : cota
  Offer --> "0..1" Offer : substitui
```

- A mensagem guarda o texto como chegou; a oferta guarda só números conferidos (preço por unidade, data, validade, veredito). O agente de reposição vê a oferta, nunca o texto (quarentena).
- Nada muda depois de gravado: renegociar gera uma oferta nova que substitui a anterior (P1), e o status da cotação é calculado (aberta, respondida ou vencida).
- Reenviar a mesma cotação, mensagem ou oferta devolve o registro existente; com outro conteúdo, é conflito (idempotência).
- `unit_price_from_pack` converte o preço da caixa: R$ 13,20 a caixa de 6 = R$ 2,20 por unidade.

### 2.5 Compras (propostas e aprovação)

```mermaid
classDiagram
  direction LR
  class PurchasingService {
    <<service>>
    create_proposal()
    revise_proposal()
    decide()
  }
  class PurchasingRepository {
    <<repository>>
    version_status()
  }
  class Proposal {
    <<entity>>
    code
    external_ref
  }
  class ProposalVersion {
    <<entity>>
    version_no
    content_hash
  }
  class ProposalItem {
    <<value object>>
    packs
    rationale
  }
  class Alternative {
    <<value object>>
    reason_not_chosen
  }
  class ApprovalDecision {
    <<entity>>
    decision
    shown_hash
  }
  PurchasingService --> PurchasingRepository
  Proposal "1" *-- "1..*" ProposalVersion
  ProposalVersion "1" *-- "1..*" ProposalItem
  ProposalItem "1" *-- "*" Alternative
  ProposalVersion --> "0..1" ProposalVersion : substitui
  ApprovalDecision --> "1" ProposalVersion : versão + hash
  ProposalItem ..> "1" Offer : preço e data
  ProposalItem ..> "0..1" PolicyRun : motivo
```

- A proposta só muda por versões novas, e a decisão vale para a versão e o hash exibidos. O banco recalcula o hash a partir dos itens no COMMIT: é impossível aprovar uma coisa e comprar outra.
- O hash cobre linha, produto, oferta e caixas; a justificativa fica de fora, porque mudar a explicação não muda a compra.
- `item_from_policy` junta o cálculo da política, a oferta e o arredondamento por caixa num item com a justificativa pronta.
- Status, totais e frete são calculados (views): pendente, aprovada, rejeitada, substituída ou vencida.

## 3. Funcionamento dos agentes (incrementos 5 e 6)

![Funcionamento dos agentes](diagrams/funcionamento-agentes.svg)

- O LLM só escolhe a ação. Os guardrails decidem se ela pode rodar, e a compra só existe depois da sua aprovação.
- Tools são funções tipadas que o harness executa quando o LLM pede (tool calling). O MCP é opcional, no incremento 8, para oferecer as mesmas tools a outros programas.
- O agente de fornecedores lê conteúdo externo e devolve só oferta tipada: um texto malicioso não vira ação (quarentena).

## 4. Módulos futuros

| Módulo | Para quê | Incremento |
|---|---|---|
| Catálogo | loja, produtos e preços como classes (hoje: tabelas e a carga do piloto) | 3 |
| Reposição | casos de abastecimento (a política (R,S) já existe, seção 2.3) | 5 |
| Fornecimento | agente de fornecedores e documentos (RAG); cotações e ofertas já existem (seção 2.4) | 6 |
| Compras | pedidos e recebimentos; tela de aprovação (propostas e decisão já existem, seção 2.5) | 3, 4 |
| Decisão | harness, agentes, guardrails e tools | 5, 6 |
| Avaliação | métricas e comparação de execuções | 7 |

## 5. Verificação: uma venda percorrendo o modelo

1. `PoissonDemand.customers(dia)` gera um `Customer`: uma lata de Coca-Cola às 10h05.
2. `World.serve` entrega a lata, e o estoque físico cai na hora.
3. `WorldRecorder.record_demand` grava a procura e a saída física no schema `sim`.
4. Minutos depois, `InventoryService.record_sales` grava, com as outras vendas do dia, `Sale`, `SaleLine` e o `StockMovement` de venda; a trigger atualiza o `StockBalance`.
5. `WorldRecorder.link_sales` liga a procura ao cupom: o avaliador compara a verdade com o registro.

Quem executa esses passos é o `SimulationEngine`, pelo comando `uv run mercearia sim run`.

## 6. Decisões de modelagem

1. O banco guarda as regras do saldo: triggers com trava de linha, válidas para qualquer caminho de escrita.
2. Venda e saldo mudam na mesma transação, para cada item baixar exatamente uma vez (R5).
3. Status de proposta, pedido e caso são derivados dos fatos, nunca editados (DB12).
4. Fornecimento e Compras são contextos separados (08/12/2026).
5. Agentes ficam na aplicação; o caso de reposição é do domínio (08/12/2026).
