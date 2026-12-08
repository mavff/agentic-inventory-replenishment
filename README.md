# Mercearia Autônoma Simulada

Projeto de estudo: um simulador de mercearia em que agentes de IA pequenos (SLMs de ~3–4B parâmetros) consultam um PostgreSQL real, escolhem ações autorizadas e apresentam propostas de compra verificáveis para aprovação humana. O foco é o **harness**: como contexto, ferramentas, regras, guardas e avaliação tornam um modelo pequeno confiável com poucos tokens.

## Estado atual

| Incremento | Entrega | Situação |
|---|---|---|
| 0 | Esqueleto: ambiente, banco, qualidade e documentação | em andamento |
| 1 | Fundação de dados: ledger de estoque bitemporal, papéis e views | planejado |
| 2 | Simulador mínimo e cenário reproduzível | planejado |
| 3 | Política de referência (R,S) e ciclo de compras | planejado |
| 4 | Interface web de aprovação | planejado |
| 5 | Harness e agente de abastecimento | planejado |
| 6 | Agente de fornecedores, RAG e proposta consolidada | planejado |
| 7 | Cenários de falha e avaliação comparativa | planejado |
| 8 | Evolução: negociação, autonomia delegada, MCP | planejado |

Os requisitos completos estão em [Prompt_Completo_Mercearia_Autonoma.md](Prompt_Completo_Mercearia_Autonoma.md).

## Requisitos

- Linux com Docker e Docker Compose
- [uv](https://docs.astral.sh/uv/), que instala o Python 3.12 do projeto

## Instalação

```bash
cp .env.example .env   # depois troque POSTGRES_PASSWORD por uma senha local
docker compose up -d --wait
uv sync
```

## Verificações

```bash
uv run pytest
uv run ruff check && uv run ruff format --check
uv run mypy
```

## Estrutura atual

| Caminho | Conteúdo |
|---|---|
| `src/mercearia/` | pacote Python (vazio no incremento 0) |
| `tests/` | testes automatizados |
| `docker-compose.yml` | PostgreSQL 18 com pgvector 0.8.7 em `127.0.0.1:5433` |
| `docs/` | arquitetura e decisões (ADRs) |
| `CLAUDE.md` | mapa de trabalho para assistentes de IA |

## Dados de simulação

O catálogo do piloto combina produtos com nomes reais (Coca-Cola Original, BIS Original) e um fictício (Água Mineral Fonte Aurora). Preços, estoques, embalagens, condições comerciais, fornecedores e identificadores (`SIM-*`) são dados de simulação, sem relação com operações reais dessas marcas.
