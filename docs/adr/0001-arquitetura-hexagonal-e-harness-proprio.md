# ADR-0001: Monólito modular hexagonal com harness próprio

- **Status:** aceito
- **Data:** 2026-12-07

## Contexto

O projeto precisa que agentes pequenos (SLMs de ~3–4B) tomem decisões de abastecimento verificáveis sobre um PostgreSQL real, com aprovação humana. Os requisitos ([docs/requirements.md](../requirements.md)) pedem:

- separar a política determinística do julgamento do modelo;
- trocar modelo, provedor e fonte de recuperação sem reescrever o domínio, para compará-los na avaliação;
- controlar ferramentas, limites, pendências assíncronas e trilhas de decisão;
- aprender a construir o harness, e não apenas configurá-lo.

Há uma pessoa desenvolvendo, sem necessidade de escalar serviços de forma independente.

## Decisão

1. **Monólito modular** em um pacote Python (`src/mercearia`), com módulos por assunto do negócio (`inventory`, `purchasing`, `replenishment`, `catalog`, `simulation`, `harness`, `agents`, `evaluation`).
2. **Arquitetura hexagonal:** o domínio é puro (sem IO); as integrações ficam atrás de portas (`LLMClient`, `Retriever`, `SupplierGateway`, `ClerkGateway`, `Clock`), com adaptadores na infraestrutura.
3. **Harness próprio**, sem frameworks de agentes. O fluxo é um workflow determinístico que chama o SLM apenas nos pontos de julgamento, com guardas em cadeia e estado persistido no PostgreSQL.
4. **Permissões no banco**, não só no código: o agente lê views filtradas com um papel próprio; as escritas passam pelos serviços de domínio.

## Alternativas consideradas

| Alternativa | Por que não agora |
|---|---|
| Microsserviços (simulador, domínio e agentes separados) | Custo de rede, deploy e consistência distribuída sem ganho para um piloto com um desenvolvedor. As fronteiras dos módulos permitem separar depois. |
| Framework de agentes (LangGraph, PydanticAI) | Esconderia justamente o que queremos aprender e medir: seleção de contexto, guardas, retomada de pendências e custo em tokens. Pode entrar mais tarde como variante de comparação. |
| Agente em loop livre (ReAct puro com todas as ferramentas) | Mais tokens, mais chamadas inválidas e menos previsibilidade com modelos pequenos. Fica como variante de ablação na avaliação. |
| Camadas tradicionais acopladas ao ORM | O domínio ficaria preso ao banco, o que dificulta testes puros e a troca de adaptadores. |

## Consequências

- **Positivas:** domínio testável sem banco nem rede; troca de modelo ou provedor por configuração; o ganho do harness pode ser isolado em ablações; o menor privilégio é garantido pelo PostgreSQL.
- **Negativas:** mais arquivos e interfaces do que um script direto; manter o harness é responsabilidade nossa (retries, limites, interpretação de tool calls).
- **Mitigação:** uma abstração só entra quando há um segundo uso real ou uma necessidade de teste; o mypy estrito mantém os contratos explícitos.
