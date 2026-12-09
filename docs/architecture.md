# Arquitetura

> Como o sistema é montado: estilo, camadas, quem decide o quê, permissões e estados. As classes estão em [domain-model.md](domain-model.md), o funcionamento dos agentes em [agentic-system.md](agentic-system.md) e as tabelas em [database/](database/00-overview.md). O estado real está no [README](../README.md).

## Estilo

![Arquitetura e tecnologias](diagrams/arquitetura-tecnologias.svg)

Monólito modular hexagonal: o domínio não conhece o banco, o OpenRouter nem a web; a dependência sempre aponta para dentro.

| Camada | Pacotes | Regra |
|---|---|---|
| Domínio | `inventory`, `catalog`, `replenishment`, `sourcing`, `purchasing`, `simulation` | regras puras, sem IO, testáveis sem banco |
| Aplicação | serviços, `harness`, `agents` | coordena o domínio numa transação; agentes só agem por tools |
| Infraestrutura | `infrastructure/db`, `llm`, `retrieval`, `gateways` | adaptadores das portas (`LLMClient`, `Retriever`, `SupplierGateway`, `Clock`) |
| Interfaces | CLI (Typer), web (FastAPI + Jinja2 + HTMX) | entrada de quem usa |

## Quem decide o quê

| Quem | Decide | Exemplos |
|---|---|---|
| Política e regras (sem LLM) | tudo que é cálculo | previsão, alvo S, necessidade, arredondamento, custo, orçamento, idempotência |
| Agente (LLM) | o próximo passo quando há ambiguidade | esperar, contar, cotar, propor; interpretar fornecedor; justificar |
| Você | o que compromete dinheiro ou sortimento | aprovar, editar ou rejeitar; cancelar saldo; fornecedor novo |

Casos triviais (sem necessidade, divergência ou pendência) são resolvidos por regra, sem LLM: economiza tokens e é medido na avaliação.

## Dados e permissões

| Papel | Lê | Escreve |
|---|---|---|
| `merc_admin` | tudo | migrações e carga do cadastro |
| `merc_domain` | `core` | fatos em `core` (só INSERT) e o relógio da loja |
| `merc_simulator` | `core`, `sim` | a verdade do mundo em `sim` |
| `merc_replenishment_agent` | `replenishment_view` | nada |
| `merc_supplier_agent` | `supplier_view` | nada |
| `merc_eval` | tudo | resultados em `eval` (incremento 7) |

O ledger de estoque só recebe INSERT, e cada fato tem dois tempos: quando aconteceu e quando a loja soube. Detalhes em [database/](database/00-overview.md).

## Estados do negócio

Os estados são derivados dos fatos (views), nunca editados; um evento repetido não muda o estado.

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
    R -->|"não"| X["Context builder: resumo + tools permitidas no estado"]
    X --> L["LLM escolhe a ação"]
    L --> G{"Guardrails: schema, papel, estado, negócio, orçamento, idempotência"}
    G -->|"bloqueada"| F["Erro como feedback (até 2 reparos) ou escalar"]
    F --> L
    G -->|"permitida"| E["Tool chama o serviço de domínio (transação)"]
    E --> P["Grava passo, evidência, tokens e latência"]
    D --> P
    P --> W{"Espera resposta?"}
    W -->|"sim"| Q["Pendência com prazo; caso suspenso"]
    W -->|"não"| N{"Caso concluído?"}
    N -->|"não"| X
    N -->|"sim"| Z["Encerrar"]
```

O agente nunca recebe SQL livre: só tools tipadas, e só as permitidas no estado do caso.

## Fluxo ponta a ponta (exemplo com dados de simulação)

Água Mineral Fonte Aurora 1,5 L (fictícia), fardo de 6, revisão de segunda-feira (D8).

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
    H->>AA: resumo do caso + tools permitidas
    AA-->>H: request_quotes(água, 15 un, chegar antes de D15)
    H->>AF: delegação com limites
    AF->>D: fornecedores cadastrados + trechos RAG (frete, mínimo)
    AF->>Sim: pedidos de cotação (Alfa, Beta)
    Sim-->>H: respostas em texto (D8 14:00)
    AF-->>H: ofertas normalizadas + evidências
    AA-->>H: prepare_proposal(Alfa, 3 fardos = 18 un)
    H->>D: proposta PR-0012 v1 (hash)
    U->>D: aprova a v1 (AP-0031)
    H->>D: pré-checagens, PO-0013 (chave de idempotência = AP-0031)
    Sim-->>D: em D10: 16 aceitas + 2 avariadas
```

A aprovação AP-0031 gera um único PO-0013, mesmo com reenvio; em D10, o lançamento `+16 RECEIPT` entra no ledger.

## Padrões de projeto

| Onde | Padrão | Por quê |
|---|---|---|
| `LLMClient`, `Retriever`, `SupplierGateway`, `Clock` | Ports & Adapters | trocar tecnologia sem mexer no domínio |
| Repositórios + `UnitOfWork` | Repository, Unit of Work | tudo confirmado junto ou nada |
| Política, previsão, procura simulada, tool calling | Strategy | variar o algoritmo por configuração |
| Tools | Command + Registry por papel | cada agente só vê as suas |
| Guardrails | Chain of Responsibility | uma regra por elo |
| Estados de proposta, pedido e caso | estado derivado dos fatos | o status nunca diverge dos fatos |
| Tracing de LLM e tools | Decorator | medir sem alterar o cliente |
| Cotação → pedido → recebimento | Process Manager com pendências | respostas que chegam depois |
| `ContextBuilder`, `ProposalBuilder` | Builder | montar objetos grandes passo a passo |
| RAG nos documentos de fornecedor | Pipes and Filters, no próprio processo | cada etapa testável; busca no PostgreSQL |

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
