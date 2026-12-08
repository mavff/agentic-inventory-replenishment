# Modelo de domínio (DDD)

> Mapa das classes, entidades e objetos do sistema, organizado pelo Domain-Driven Design (Evans). ✅ indica o que já existe no código ou no banco; o resto está planejado para o incremento indicado. O modelo de dados (tabelas) está em [database/](database/00-overview.md).

## 1. Como ler

| Estereótipo | Significado |
|---|---|
| `aggregate root` | entidade que guarda as regras de um conjunto; tudo entra por ela |
| `entity` | objeto com identidade própria, dentro de um agregado |
| `value object` | valor imutável, sem identidade, validado ao nascer |
| `command` | intenção de mudar o estado, com os dados necessários |
| `domain service` | regra de negócio que não pertence a um único objeto |
| `application service` | caso de uso: abre a transação, chama o domínio, confirma |
| `port` / `adapter` | contrato definido para dentro / implementação com tecnologia concreta |
| `read model` | visão de leitura calculada a partir dos fatos |
| `strategy`, `builder`, `chain of responsibility`, `specification` | padrões de projeto (Gamma et al.) aplicados à classe |

## 2. Desenho estratégico

### 2.1 Subdomínios e contextos

| Contexto | Tipo de subdomínio | Responsabilidade | Pacote | Incremento |
|---|---|---|---|---|
| Reposição | núcleo | decidir quando e quanto repor: política, casos de abastecimento | `replenishment` | 3, 5 |
| Decisão | aplicação (núcleo do estudo) | agentes, harness, guardas e ferramentas | `harness`, `agents` | 5, 6 |
| Estoque | suporte | registrar fatos de estoque e manter o saldo | `inventory` | 1 ✅ |
| Fornecimento | suporte | fornecedores, condições, cotações, mensagens e ofertas | `sourcing` | 3, 6 |
| Compras | suporte | propostas, aprovações, pedidos e recebimentos | `purchasing` | 3, 4 |
| Catálogo | genérico | lojas, locais, produtos, categorias e preços | `catalog` | 1 ✅ (banco) |
| Simulação | separado | o mundo: procura, estoque físico, avarias, fornecedores simulados | `simulation` | 2 |
| Avaliação | separado | métricas, verificações, comparação de execuções | `evaluation` | 7 |

### 2.2 Mapa de contextos

```mermaid
flowchart TD
    DEC["Decisão<br/>(aplicação)"]
    REP["Reposição<br/>(núcleo)"]
    FOR["Fornecimento"]
    COM["Compras"]
    EST["Estoque"]
    CAT["Catálogo"]
    SIM["Simulação"]
    AVA["Avaliação"]
    DEC -->|"atua por ferramentas (portas)"| REP
    DEC -->|"atua por ferramentas (portas)"| FOR
    REP -->|"cliente/fornecedor: pede cotações"| FOR
    REP -->|"cliente/fornecedor: cria propostas"| COM
    FOR -->|"linguagem publicada: Offer"| COM
    REP -->|"conformista: lê saldos e lançamentos"| EST
    COM -->|"cliente/fornecedor: recebimento gera lançamento"| EST
    SIM -->|"camada anticorrupção: fatos da loja"| EST
    CAT -.->|"kernel compartilhado: IDs e catálogo"| EST
    AVA -.->|"só leitura"| EST
```

| Relação (Evans) | Onde aparece |
|---|---|
| Cliente/fornecedor | Reposição → Fornecimento e Compras; Compras → Estoque |
| Conformista | Reposição lê o Estoque pelas views, como ele as publica |
| Linguagem publicada | `Offer` é o formato comum entre Fornecimento e Compras |
| Camada anticorrupção (ACL) | a Simulação traduz eventos do mundo em comandos do Estoque; o `SupplierAgent` traduz texto de fornecedor em `ExtractedOffer` |
| Kernel compartilhado | `shared/types.py` (IDs, `FactTime`) e o Catálogo |

### 2.3 Linguagem ubíqua

| Termo do negócio | Nome no código | Contexto |
|---|---|---|
| loja, local de estoque | `Store`, `Location` | Catálogo |
| produto, categoria, preço vigente | `Product`, `Category`, `ProductPrice` | Catálogo |
| posição de estoque (local × produto) | `StockPosition` (agregado no banco) | Estoque |
| lançamento, saldo | `StockMovement`, `StockBalance` | Estoque |
| abertura, correção | `OpenStock`, `CorrectMovement` | Estoque |
| cupom, item do cupom | `Sale` / `RecordSale`, `SaleLine` | Estoque |
| contagem física, ajuste | `PhysicalCount` / `RecordCount`, `StockAdjustment` / `RecordAdjustment` | Estoque |
| instantes do fato (aconteceu × registrado) | `FactTime` | compartilhado |
| política (R,S), previsão de demanda | `ReplenishmentPolicy`, `DemandForecaster` | Reposição |
| execução da política | `PolicyRun` | Reposição |
| caso de abastecimento, passo, pendência | `Case`, `CaseStep`, `PendingRequest` | Reposição |
| fornecedor, condições comerciais, item do fornecedor | `Supplier`, `SupplierTerms`, `SupplierProduct` | Fornecimento |
| pedido de cotação, mensagem, oferta | `QuoteRequest`, `SupplierMessage`, `Offer` | Fornecimento |
| proposta, versão, item, alternativa | `Proposal`, `ProposalVersion`, `ProposalItem`, `ProposalAlternative` | Compras |
| decisão de aprovação | `ApprovalDecision` | Compras |
| pedido de compra, confirmação, recebimento, ocorrência | `PurchaseOrder`, `DeliveryConfirmation`, `Receipt`, `Occurrence` | Compras |
| agente de abastecimento, agente de fornecedores | `ReplenishmentAgent`, `SupplierAgent` | Decisão |
| ferramenta, guarda, ação proposta | `Tool`, `Guard`, `ProposedAction` | Decisão |
| mundo, procura, avaria oculta, cenário | `World`, `DemandEvent`, `HiddenDamage`, `Scenario` | Simulação |
| execução, verificação de estado, ponto de decisão | `Run`, `StateCheck`, `Checkpoint` | Avaliação |

## 3. Desenho tático por contexto

### 3.1 Estoque ✅ (incremento 1)

```mermaid
classDiagram
  direction LR
  class InventoryService {
    <<application service>>
    +open_stock(OpenStock) MovementRecorded
    +record_sale(RecordSale) SaleRecorded
    +record_count(RecordCount) CountRecorded
    +record_adjustment(RecordAdjustment) AdjustmentRecorded
    +correct_movement(CorrectMovement) MovementRecorded
    +balance(location, product) StockBalance
    +count_divergence(count) CountDivergence
  }
  class TransactionFactory {
    <<port>>
  }
  class InventoryTransaction {
    <<port>>
  }
  class InventoryRepository {
    <<port>>
  }
  class PostgresInventoryTransaction {
    <<adapter>>
  }
  class PostgresInventoryRepository {
    <<adapter>>
  }
  class UnitOfWork {
    <<adapter>>
  }
  class RecordSale {
    <<command>>
  }
  class SaleLine {
    <<value object>>
  }
  class OpenStock {
    <<command>>
  }
  class RecordCount {
    <<command>>
  }
  class RecordAdjustment {
    <<command>>
  }
  class CorrectMovement {
    <<command>>
  }
  class FactTime {
    <<value object>>
  }
  class StockBalance {
    <<read model>>
  }
  class CountDivergence {
    <<read model>>
  }
  InventoryService --> TransactionFactory
  TransactionFactory ..> InventoryTransaction
  InventoryTransaction --> InventoryRepository
  InventoryTransaction <|.. PostgresInventoryTransaction
  InventoryRepository <|.. PostgresInventoryRepository
  PostgresInventoryTransaction --> UnitOfWork
  InventoryService ..> RecordSale
  InventoryService ..> OpenStock
  InventoryService ..> RecordCount
  InventoryService ..> RecordAdjustment
  InventoryService ..> CorrectMovement
  RecordSale *-- SaleLine
  RecordSale --> FactTime
  InventoryRepository ..> StockBalance
  InventoryRepository ..> CountDivergence
```

| Agregado | Raiz | Invariantes | Onde são garantidos |
|---|---|---|---|
| `StockPosition` | par local × produto | saldo = soma do ledger; uma abertura; custo médio; sinal por motivo; nada no futuro | triggers do banco (0002) |
| `Sale` | cupom | pelo menos um item; cada item baixa exatamente uma vez | `RecordSale`, `UNIQUE` e trigger adiada |
| `PhysicalCount` | contagem | quantidade ≥ 0; referência única | `RecordCount` e `UNIQUE` |
| `StockAdjustment` | ajuste | sinal compatível com o motivo; diferença de contagem exige contagem | `RecordAdjustment` e trigger |

Erro de idempotência: `IdempotencyConflict`. Resultados: `MovementRecorded`, `SaleRecorded`, `CountRecorded`, `AdjustmentRecorded`.

### 3.2 Catálogo ✅ banco (classes Python no incremento 3)

```mermaid
classDiagram
  class Store {
    <<aggregate root>>
  }
  class Location {
    <<entity>>
  }
  class Product {
    <<aggregate root>>
  }
  class Category {
    <<entity>>
  }
  class ProductPrice {
    <<value object>>
    valid_from
  }
  class CatalogQueries {
    <<port>>
  }
  Store *-- Location
  Product --> Category
  Product ..> ProductPrice
  CatalogQueries ..> Product
```

### 3.3 Reposição (incrementos 3 e 5)

```mermaid
classDiagram
  class ReplenishmentReview {
    <<domain service>>
    +open_cases(now) list~Case~
  }
  class ReplenishmentPolicy {
    <<strategy>>
    +run(inputs) PolicyRun
  }
  class PeriodicReviewPolicy
  class DemandForecaster {
    <<strategy>>
  }
  class CensoredMovingAverage
  class PackRounding {
    <<strategy>>
  }
  class StockProjection {
    <<domain service>>
  }
  class PolicyRun {
    <<value object>>
  }
  class StorePolicy {
    <<value object>>
  }
  class ProductPolicy {
    <<value object>>
  }
  class Case {
    <<aggregate root>>
  }
  class CaseStep {
    <<entity>>
  }
  class PendingRequest {
    <<entity>>
  }
  class CaseState {
    <<enumeration>>
  }
  class Evidence {
    <<value object>>
  }
  ReplenishmentPolicy <|.. PeriodicReviewPolicy
  DemandForecaster <|.. CensoredMovingAverage
  PeriodicReviewPolicy --> DemandForecaster
  PeriodicReviewPolicy --> PackRounding
  PeriodicReviewPolicy --> StockProjection
  PeriodicReviewPolicy ..> PolicyRun
  PeriodicReviewPolicy --> StorePolicy
  PeriodicReviewPolicy --> ProductPolicy
  ReplenishmentReview --> ReplenishmentPolicy
  ReplenishmentReview ..> Case
  Case *-- CaseStep
  Case *-- PendingRequest
  Case --> CaseState
  CaseStep *-- Evidence
```

Invariantes do `Case`: só transições permitidas (tabela `case_transitions`); no máximo um caso aberto por loja e produto.

### 3.4 Fornecimento (incrementos 3 e 6)

```mermaid
classDiagram
  class Supplier {
    <<aggregate root>>
  }
  class SupplierTerms {
    <<value object>>
    valid_from
  }
  class SupplierProduct {
    <<entity>>
  }
  class QuoteRequest {
    <<aggregate root>>
  }
  class QuoteRequestItem {
    <<entity>>
  }
  class SupplierMessage {
    <<entity>>
  }
  class Offer {
    <<value object>>
  }
  class OfferSource {
    <<value object>>
  }
  class OfferValidator {
    <<domain service>>
  }
  class SupplierDocument {
    <<aggregate root>>
  }
  class DocumentChunk {
    <<entity>>
  }
  class Retriever {
    <<port>>
  }
  class FullTextRetriever {
    <<adapter>>
  }
  class SupplierGateway {
    <<port>>
  }
  Supplier *-- SupplierTerms
  Supplier *-- SupplierProduct
  QuoteRequest *-- QuoteRequestItem
  Offer --> OfferSource
  Offer --> SupplierProduct
  OfferValidator ..> Offer
  SupplierDocument *-- DocumentChunk
  Retriever <|.. FullTextRetriever
  Retriever ..> DocumentChunk
  SupplierGateway ..> SupplierMessage
```

### 3.5 Compras (incrementos 3 e 4)

```mermaid
classDiagram
  class Proposal {
    <<aggregate root>>
  }
  class ProposalVersion {
    <<entity>>
  }
  class ProposalItem {
    <<entity>>
  }
  class ProposalAlternative {
    <<value object>>
  }
  class ContentHash {
    <<value object>>
  }
  class ApprovalDecision {
    <<entity>>
  }
  class ProposalBuilder {
    <<builder>>
  }
  class FreightCalculator {
    <<domain service>>
  }
  class OrderExecutor {
    <<application service>>
  }
  class PurchaseOrder {
    <<aggregate root>>
  }
  class PurchaseOrderLine {
    <<entity>>
  }
  class DeliveryConfirmation {
    <<entity>>
  }
  class Receipt {
    <<entity>>
  }
  class ChangeRequest {
    <<entity>>
  }
  class ExecutionAttempt {
    <<entity>>
  }
  Proposal *-- ProposalVersion
  ProposalVersion *-- ProposalItem
  ProposalItem *-- ProposalAlternative
  ProposalVersion --> ContentHash
  ApprovalDecision --> ProposalVersion
  ProposalBuilder ..> ProposalVersion
  ProposalBuilder --> FreightCalculator
  OrderExecutor --> ApprovalDecision
  OrderExecutor ..> PurchaseOrder
  OrderExecutor ..> ExecutionAttempt
  PurchaseOrder *-- PurchaseOrderLine
  PurchaseOrderLine *-- DeliveryConfirmation
  PurchaseOrder *-- Receipt
  PurchaseOrderLine *-- ChangeRequest
```

Status de proposta e pedido são read models derivados dos fatos (`ProposalStatus`, `OrderStatus`), nunca atributos editáveis.

### 3.6 Decisão: agentes e harness (incrementos 5 e 6)

```mermaid
classDiagram
  direction TB
  class CaseController {
    <<application service>>
    +advance(case) CaseStep
  }
  class DecisionRouter {
    +needs_model(facts) bool
  }
  class ContextBuilder {
    <<builder>>
  }
  class DecisionContext {
    <<value object>>
  }
  class ReplenishmentAgent {
    +decide(context) ProposedAction
  }
  class SupplierAgent {
    +handle(delegation) OfferEvidence
  }
  class AgentRole {
    <<value object>>
  }
  class LLMClient {
    <<port>>
  }
  class OpenRouterClient {
    <<adapter>>
  }
  class ScriptedLLM {
    <<adapter>>
  }
  class TracingLLMClient {
    <<decorator>>
  }
  class ToolCallingStrategy {
    <<strategy>>
  }
  class NativeToolCalling
  class JsonSchemaToolCalling
  class ProposedAction {
    <<value object>>
  }
  class GuardChain {
    <<chain of responsibility>>
  }
  class Guard {
    <<interface>>
  }
  class ToolRegistry
  class Tool {
    <<command>>
  }
  class OfferExtractor {
    <<anticorruption>>
  }
  class ExtractedOffer {
    <<value object>>
  }
  class TraceRecorder
  CaseController --> DecisionRouter
  CaseController --> ContextBuilder
  CaseController --> ReplenishmentAgent
  CaseController --> GuardChain
  CaseController --> ToolRegistry
  CaseController --> TraceRecorder
  ContextBuilder ..> DecisionContext
  ReplenishmentAgent --> AgentRole
  ReplenishmentAgent --> LLMClient
  ReplenishmentAgent --> ToolCallingStrategy
  ReplenishmentAgent ..> ProposedAction
  ReplenishmentAgent --> SupplierAgent : delega cotação
  SupplierAgent --> OfferExtractor
  OfferExtractor ..> ExtractedOffer
  LLMClient <|.. OpenRouterClient
  LLMClient <|.. ScriptedLLM
  LLMClient <|.. TracingLLMClient
  ToolCallingStrategy <|.. NativeToolCalling
  ToolCallingStrategy <|.. JsonSchemaToolCalling
  GuardChain o-- Guard
  ToolRegistry o-- Tool
```

| Família | Implementações planejadas |
|---|---|
| `Guard` | `SchemaGuard`, `RoleGuard`, `StateGuard`, `BusinessRuleGuard`, `BudgetGuard`, `IdempotencyGuard` |
| `Tool` (abastecimento) | `QueryStockTool`, `GetPolicyRunTool`, `RequestCountTool`, `InvestigateOrderTool`, `RequestQuotesTool`, `PrepareProposalTool`, `RecommendWaitTool`, `ProposeStockCorrectionTool`, `EscalateTool` |
| `Tool` (fornecedores) | `SearchSupplierDocsTool`, `ReadSupplierMessageTool`, `ExtractOfferTool`, `AskClarificationTool` |

Os agentes são **atores da camada de aplicação**, como o aprovador humano: eles emitem comandos por ferramentas e nunca mexem no domínio diretamente. O conceito de negócio (o `Case`) mora no domínio Reposição, então trocar o modelo de linguagem por regras ou por uma pessoa não muda o domínio.

### 3.7 Simulação (incremento 2)

```mermaid
classDiagram
  class SimulationEngine {
    <<application service>>
    +run(scenario, seed)
  }
  class StoreClock {
    <<port>>
  }
  class Scenario {
    <<value object>>
  }
  class RandomStreams {
    <<value object>>
  }
  class DemandModel {
    <<strategy>>
  }
  class PoissonDemand
  class World {
    <<aggregate root>>
  }
  class DemandEvent {
    <<entity>>
  }
  class HiddenDamage {
    <<entity>>
  }
  class CountPlan {
    <<entity>>
  }
  class SimulatedClerk {
    <<adapter>>
  }
  class SimulatedSupplierGateway {
    <<adapter>>
  }
  class SimulatedApprover {
    <<adapter>>
  }
  SimulationEngine --> Scenario
  SimulationEngine --> RandomStreams
  SimulationEngine --> DemandModel
  DemandModel <|.. PoissonDemand
  SimulationEngine --> World
  SimulationEngine --> StoreClock
  World *-- DemandEvent
  World *-- HiddenDamage
  World *-- CountPlan
  SimulationEngine ..> InventoryService : comandos da loja (ACL)
```

### 3.8 Avaliação (incremento 7)

```mermaid
classDiagram
  class ExperimentRunner {
    <<application service>>
  }
  class Evaluator {
    <<application service>>
  }
  class StateCheck {
    <<specification>>
    +is_satisfied_by(run) bool
  }
  class LedgerBalanceInvariant
  class WorldRecordIdentity
  class MetricCalculator {
    <<strategy>>
  }
  class Checkpoint {
    <<value object>>
  }
  class ErrorAttribution {
    <<entity>>
  }
  class PassAtK {
    <<domain service>>
  }
  ExperimentRunner --> Evaluator
  Evaluator o-- StateCheck
  StateCheck <|.. LedgerBalanceInvariant
  StateCheck <|.. WorldRecordIdentity
  Evaluator o-- MetricCalculator
  Evaluator ..> Checkpoint
  Evaluator ..> ErrorAttribution
  ExperimentRunner --> PassAtK
```

## 4. Eventos de domínio

Os fatos gravados **são** os eventos de domínio persistidos. Não existe barramento separado: cada tabela de fatos, só de inserção, registra o que aconteceu, e quem precisa reagir consulta os fatos (por exemplo, `pending_ready`).

| Evento | Fato gravado |
|---|---|
| `SaleRecorded` | `core.sales` + `core.sale_lines` + lançamento `SALE` |
| `StockCounted` | `core.physical_counts` |
| `StockAdjusted` | `core.stock_adjustments` + lançamento `ADJUSTMENT` |
| `OfferReceived` | `core.offers` |
| `ProposalDecided` | `core.approval_decisions` |
| `PurchaseOrderIssued` | `core.purchase_orders` |
| `DeliveryReceived` | `core.receipts` + lançamento `RECEIPT` |

## 5. Decisões de modelagem

1. **Agregado guardado pelo banco.** O `StockPosition` não é uma classe Python: o estado dele é o ledger, e os invariantes são triggers com trava de linha. Só o banco garante essas regras sob concorrência e contra qualquer caminho alternativo. O custo, ter regras em SQL, é compensado por documentação e testes de contrato.
2. **Dois agregados na mesma transação.** Uma venda grava o `Sale` e muda o `StockPosition` de cada item juntos. A regra clássica do DDD é "um agregado por transação", mas aqui ela é relaxada de propósito: há um só banco, e o R5 (baixa exatamente uma vez) exige atomicidade.
3. **Comandos como objetos de valor.** A intenção (`RecordSale`) é separada de como ela é gravada (`PostgresInventoryRepository`), o que permite testar regras sem banco.
4. **Status derivados.** Status de proposta, pedido e caso são read models, calculados dos fatos (DB12).
5. **Fornecimento separado de Compras** (decidido em 08/12/2026): cada agente tem o seu território.
6. **Agentes na aplicação, caso no domínio** (decidido em 08/12/2026).

## 6. Estrutura de pacotes

Cada contexto de domínio segue o molde do Estoque: `domain.py` (comandos, objetos de valor, regras), `ports.py` (contratos) e `service.py` (casos de uso). As implementações das portas ficam em `infrastructure/`.

```
src/mercearia/
├── shared/           kernel compartilhado: IDs, FactTime, valores ✅
├── config.py         configuração de acesso ao banco ✅
├── catalog/          Catálogo
├── inventory/        Estoque ✅ (domain, ports, service)
├── replenishment/    Reposição
├── sourcing/         Fornecimento
├── purchasing/       Compras
├── harness/          Decisão: CaseController, GuardChain, ToolRegistry, ContextBuilder
├── agents/           Decisão: ReplenishmentAgent, SupplierAgent, AgentRole, prompts
├── simulation/       Simulação
├── evaluation/       Avaliação
├── infrastructure/   adaptadores: db ✅, llm, retrieval, gateways
└── interfaces/       cli, web
```

## 7. Uma venda pelo código ✅

```mermaid
sequenceDiagram
    participant C as Quem chama (simulador, CLI)
    participant S as InventoryService
    participant T as PostgresInventoryTransaction
    participant U as UnitOfWork
    participant R as PostgresInventoryRepository
    participant DB as PostgreSQL
    C->>S: record_sale(RecordSale)
    S->>T: abre a transação (TransactionFactory)
    T->>U: conecta e assume o papel merc_domain
    S->>R: record_sale(command)
    R->>DB: INSERT core.sales (ON CONFLICT faz reenvio)
    R->>DB: INSERT sale_lines e stock_movements SALE
    DB-->>DB: triggers validam a origem e atualizam o saldo
    S->>T: commit
    DB-->>DB: triggers adiadas conferem cupom, itens e lançamentos
    S-->>C: SaleRecorded(sale_id, movement_ids, replayed)
```
