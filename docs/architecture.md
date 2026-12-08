# Arquitetura

> **Arquitetura-alvo.** Este documento descreve o desenho aprovado. Cada seção indica o incremento que a implementa; o estado real está no [README](../README.md).

## Estilo

Monólito modular hexagonal (Ports & Adapters) com DDD tático leve:

- **Domínio** (`inventory`, `catalog`, `replenishment`, `sourcing`, `purchasing`): regras puras, sem IO, testáveis sem banco. Contextos, classes e linguagem ubíqua: [domain-model.md](domain-model.md).
- **Aplicação**: casos de uso que coordenam o domínio dentro de uma transação (`UnitOfWork`), além do harness e dos agentes (`harness`, `agents`), que atuam no domínio só por ferramentas.
- **Infraestrutura**: adaptadores das portas (`LLMClient`, `Retriever`, `SupplierGateway`, `ClerkGateway`, `Clock`) e repositórios PostgreSQL.
- **Interfaces**: CLI (Typer) para simulação e avaliação; web (FastAPI + Jinja2 + HTMX) para acompanhamento e aprovação.

A dependência aponta sempre para dentro: o domínio não conhece o banco, o OpenRouter nem a web.

## Componentes

```mermaid
flowchart TD
    subgraph World["Mundo simulado (schema sim: invisível ao agente)"]
        SIM["Simulador: relógio, demanda, estoque físico, avarias, fornecedores, repositor"]
    end
    subgraph Store["Registros da loja (schema core)"]
        DOM["Serviços de domínio: estoque, compras, aprovações"]
        PG[("PostgreSQL")]
    end
    subgraph Brain["Decisão"]
        POL["Política (R,S) + projeção: determinística"]
        H["Harness: roteador, contexto, guardas, pendências, trace"]
        AA["Agente de abastecimento"]
        AF["Agente de fornecedores"]
        LLM["Porta LLMClient: OpenRouter ou ScriptedLLM"]
        RAG["Retriever: FTS, depois híbrido"]
    end
    UI["Web de aprovação + CLI"]
    EV["Avaliador: lê sim + core + traces"]
    SIM -->|"vendas, entregas, contagens"| DOM --> PG
    PG -->|"views por papel: só o que a loja sabe agora"| H
    H --> POL
    H --> AA --> LLM
    AA -->|"delegação com limites"| AF --> LLM
    AF --> RAG --> PG
    H -->|"comandos validados"| DOM
    UI -->|"aprova a versão exata"| DOM
    EV --> PG
```

| Componente | Responsabilidade | Incremento |
|---|---|---|
| Simulador | Relógio, demanda, estoque físico, eventos de venda, contagem, fornecedor e entrega; cenários reproduzíveis por semente | 2 |
| PostgreSQL + domínio | Saldo oficial, movimentações, contagens, cotações, pedidos, aprovações e trilhas; operações com validação e transação | 1, 3 |
| Política (R,S) | Previsão, alvo S, posição de estoque, necessidade, arredondamento, projeção e data de risco | 3 |
| Harness | Fluxo híbrido, contexto, ferramentas, limites, pendências assíncronas, evidências e aprovações | 5 |
| Agente de abastecimento | Escolhe a próxima investigação e consolida necessidades; prepara a proposta | 5 |
| Agente de fornecedores | Busca ofertas, normaliza cotações, interpreta respostas, negocia dentro de limites | 6 |
| Avaliador | Compara decisões, impacto comercial e estado final do banco | 7 |

## Quem decide o quê

| Política e regras (sem LLM) | Julgamento do agente (SLM) | Aprovador humano |
|---|---|---|
| previsão, S, posição de estoque, necessidade, arredondamento por caixa, projeção por data, data de risco, custo total, orçamento, margem, espaço, pré-checagens, idempotência | próxima investigação (esperar, contar, investigar pedido, cotar, propor) quando há ambiguidade; interpretar mensagens de fornecedor; pedir esclarecimento; negociar dentro de limites; redigir justificativa; propor correção de estoque; escalar | aprovar, editar ou rejeitar propostas; cancelar saldo; aceitar substituição; primeira compra com fornecedor novo; mudar sortimento obrigatório |

O roteador do harness resolve sem LLM os casos triviais (sem necessidade, sem divergência e sem pendência → esperar). Isso economiza tokens e é medido na avaliação (ablação).

## Dados e permissões (incremento 1)

| Schema | Conteúdo | Quem acessa |
|---|---|---|
| `core` | registros oficiais da loja, inclusive documentos de fornecedores | serviços de domínio |
| `replenishment_view` | views para o agente de abastecimento, sem texto bruto de fornecedores | agente de abastecimento (somente leitura) |
| `supplier_view` | views para o agente de fornecedores, com mensagens e documentos | agente de fornecedores (somente leitura) |
| `agent` | casos, passos, pendências, chamadas de ferramenta e de LLM | harness |
| `sim` | verdade do mundo: demanda real, estoque físico, avarias ocultas, eventos futuros | simulador e avaliador |
| `eval` | resultados de avaliação | avaliador |

| Papel | Permissão |
|---|---|
| `merc_admin` | migrações (superusuário do container) |
| `merc_domain` | escreve via serviços de domínio: INSERT em fatos; UPDATE só no relógio e em colunas preenchidas uma vez |
| `merc_simulator` | escreve a verdade do mundo em `sim` |
| `merc_replenishment_agent` | SELECT apenas em `replenishment_view` |
| `merc_supplier_agent` | SELECT apenas em `supplier_view` |
| `merc_eval` | leitura de tudo |

**Ledger de estoque:** `stock_movements` só recebe INSERT. Cada lançamento tem `occurred_at` (quando o fato aconteceu) e `recorded_at` (quando a loja ficou sabendo). Uma correção é um novo lançamento com `corrects_movement_id`. `stock_balances` é uma projeção atualizada na mesma transação, com lock de linha.

O modelo completo, nos níveis conceitual, lógico e físico, está em [database/](database/00-overview.md).

## Estados do negócio

Os estados de proposta e de pedido são derivados dos fatos registrados (views). As transições do caso ficam numa tabela do banco, garantida por chave estrangeira. Um evento repetido (por exemplo, confirmação duplicada) não muda o estado.

**Caso de abastecimento** (incremento 5)

```mermaid
stateDiagram-v2
    [*] --> Aberto: revisão detecta necessidade ou risco
    Aberto --> Investigando
    Aberto --> Encerrado: regra decide sem LLM
    Investigando --> AguardandoContagem: request_count
    Investigando --> AguardandoFornecedor: request_quotes ou esclarecimento
    AguardandoContagem --> Investigando: contagem ou prazo vencido
    AguardandoFornecedor --> Investigando: resposta ou prazo vencido
    Investigando --> Proposto: prepare_proposal
    Investigando --> Encerrado: recommend_wait justificado
    Investigando --> Escalado: limite de passos/tokens ou regra de risco
    Proposto --> Investigando: revisão necessária
    Proposto --> Encerrado: aprovada, rejeitada ou expirada
    Escalado --> Encerrado: decisão humana
```

**Proposta de compra** (incrementos 3 e 4)

```mermaid
stateDiagram-v2
    [*] --> AguardandoAprovacao
    AguardandoAprovacao --> Aprovada: aprovação vinculada a versão + hash
    AguardandoAprovacao --> Substituida: edição humana gera nova versão
    AguardandoAprovacao --> Rejeitada
    AguardandoAprovacao --> Expirada: cotação venceu
    Aprovada --> Executada: pré-checagens OK, pedido emitido
    Aprovada --> RevisaoNecessaria: mudança material de preço, quantidade ou prazo
```

**Pedido de compra** (incremento 3)

```mermaid
stateDiagram-v2
    [*] --> Emitido
    Emitido --> Confirmado: fornecedor confirma data e quantidade
    Confirmado --> RecebidoParcial: aceito < confirmado
    Confirmado --> Concluido: recebido total
    RecebidoParcial --> Concluido: complemento recebido
    RecebidoParcial --> EncerradoComSaldo: cancelamento aprovado
```

## Ciclo do harness (incremento 5)

```mermaid
flowchart TD
    T["Gatilho: revisão diária/semanal ou evento"] --> C["Política calcula fatos"]
    C --> R{"Regra resolve?"}
    R -->|"sim"| D["Decisão por regra"]
    R -->|"não"| X["ContextBuilder: resumo compacto + ações permitidas no estado"]
    X --> L["SLM escolhe ação"]
    L --> G{"Guardas: schema, papel, estado, negócio, orçamento, idempotência"}
    G -->|"bloqueada"| F["Erro como feedback (até 2 reparos) ou escalar"]
    F --> L
    G -->|"permitida"| E["Ferramenta chama serviço de domínio (transação)"]
    E --> P["Persistir passo, evidência, tokens, latência"]
    D --> P
    P --> W{"Espera resposta assíncrona?"}
    W -->|"sim"| Q["Pendência com prazo; caso suspenso"]
    W -->|"não"| N{"Caso concluído?"}
    N -->|"não"| X
    N -->|"sim"| Z["Encerrar"]
```

Ferramentas por tipo de acesso: **consulta** (saldo, vendas, contagens, movimentos, pedidos, projeção, resultado da política) · **evidência** (contagem, cotação, previsão de entrega, antecipação, esclarecimento) · **preparação** (esperar, preparar proposta, pedir aprovação, propor correção) · **execução** (somente após aprovação válida, via domínio). O agente não recebe SQL livre no piloto.

O conteúdo vindo de fornecedores é tratado como dado: o agente de fornecedores o converte em uma oferta tipada, validada por código, e o agente de abastecimento nunca recebe o texto bruto.

## Fluxo ponta a ponta (exemplo com dados de simulação)

Água Mineral Fonte Aurora 1,5 L (fictícia), fardo de 6, revisão semanal de segunda-feira (D8).

```mermaid
sequenceDiagram
    autonumber
    participant Sim as Simulador
    participant D as Domínio + PostgreSQL
    participant H as Harness
    participant AA as Agente de abastecimento
    participant AF as Agente de fornecedores
    actor U as Aprovador
    Sim->>D: vendas D1–D7 (algumas sincronizadas com atraso)
    H->>D: revisão D8: S = 45, posição = 30, necessidade = 15
    H->>AA: resumo do caso + ações permitidas
    AA-->>H: request_quotes(água, 15 un, chegar antes de D15)
    H->>AF: delegação com limites
    AF->>D: fornecedores cadastrados + trechos RAG (frete, mínimo)
    AF->>Sim: pedidos de cotação (Alfa, Beta)
    Sim-->>H: respostas em texto (D8 14:00)
    H->>AF: interpretar respostas
    AF-->>H: ofertas normalizadas + evidências
    H->>AA: ofertas comparáveis
    AA-->>H: prepare_proposal(Alfa, 3 fardos = 18 un)
    H->>D: proposta PR-0012 v1 (hash)
    U->>D: aprova a v1 (AP-0031)
    H->>D: pré-checagens, PO-0013 (chave de idempotência = AP-0031)
    Sim-->>D: confirmação, e em D10: 16 aceitas + ocorrência de 2 avariadas
```

**Primeira alteração de estado que demonstra a solução:** a aprovação AP-0031 (versão 1) gera o PO-0013, e um reenvio não cria um segundo pedido; em D10, o movimento `+16 RECEIPT` vinculado ao PO entra no ledger.

## Padrões de projeto

| Onde | Padrão | Princípio |
|---|---|---|
| `LLMClient`, `Retriever`, `SupplierGateway`, `ClerkGateway`, `Clock` | Ports & Adapters | DIP |
| Repositórios + `UnitOfWork` | Repository / Unit of Work | SRP, consistência transacional |
| Política, previsão, arredondamento, demanda simulada, estratégia de tool calling | Strategy | OCP |
| Ferramentas | Command + Registry por papel | OCP, ISP |
| Guardas | Chain of Responsibility | SRP |
| Status de proposta e pedido; estados do caso | Estado derivado dos fatos; máquina de estados como dados | SRP |
| Tracing de LLM e ferramentas | Decorator | OCP |
| Ciclo cotação → pedido → recebimento | Process Manager (Saga) com pendências persistidas | robustez assíncrona |
| Pedidos elegíveis na posição de estoque | Specification | SRP |
| `ContextBuilder`, `ProposalBuilder` | Builder | legibilidade |
| Indexação e busca nos documentos de fornecedor (RAG) | Pipes and Filters, em processo | SRP: cada etapa testável sozinha |

O RAG fica dentro do monólito, como funções encadeadas, e não em serviços separados: o acervo é pequeno e a busca roda no próprio PostgreSQL (busca textual, depois híbrida com pgvector), sob as mesmas views e papéis. Cada busca é um pipeline linear; quem decide buscar de novo é o agente de fornecedores, o que corresponde ao fluxo em laço do Modular RAG. Como `Retriever` é uma porta, levar a busca para um serviço exigiria trocar só o adaptador.

## Referências

- Anthropic, *Building effective agents* (2024): workflow determinístico com LLM nos pontos de julgamento.
- Yao et al., *ReAct* (ICLR 2023): ciclo observação → ação → observação.
- Yao et al., *τ-bench* (2024): avaliação pelo estado final do banco e pela métrica pass^k.
- OWASP, *Excessive Agency*: menor privilégio, mediação completa e aprovação humana.
- Beurer-Kellner et al., *Design Patterns for Securing LLM Agents against Prompt Injections* (2025), e Debenedetti et al., *CaMeL* (2025): conteúdo externo como dado.
- Liu et al., *Lost in the Middle* (TACL 2024), e Anthropic, *Effective context engineering* (2025): contexto mínimo e recuperação sob demanda.
- Gao et al., *Modular RAG* (2024): fluxos de RAG lineares, condicionais, ramificados e em laço.
- Belcak et al., *Small Language Models are the Future of Agentic AI* (2025).
- Cemri et al., *Why Do Multi-Agent LLM Systems Fail?* (MAST, 2025): taxonomia de falhas.
- MITx CTL.SC1x e Silver, Pyke & Thomas: política de revisão periódica (R,S).
- Conlon & Mortimer (2013): estimação de demanda sob disponibilidade incompleta.
- Law, *Simulation Modeling and Analysis*: números aleatórios comuns.
- Patil et al., *Berkeley Function Calling Leaderboard*: validade de chamadas de função.
