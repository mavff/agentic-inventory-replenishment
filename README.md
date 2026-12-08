# Mercearia Autônoma Simulada

Projeto de estudo: um simulador de mercearia em que agentes de IA
pequenos (SLMs) consultam um banco PostgreSQL, propõem compras de
reposição com justificativa verificável e aguardam aprovação humana.

> Em construção. Incremento 1 concluído: registros da loja (banco com
> o ledger de estoque, serviço de estoque em Python e cadastro do piloto).
> Próximo: o simulador. Ainda não há agentes nem interface.

## Como rodar

Requer Docker e [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env   # troque POSTGRES_PASSWORD por uma senha local
docker compose up -d --wait
uv sync
uv run alembic upgrade head                      # cria as tabelas
uv run python -m mercearia.infrastructure.seed   # carrega o cadastro do piloto
uv run pytest
```

## Documentação

O índice completo está em [docs/](docs/README.md).

- [Requisitos](docs/requirements.md)
- [Arquitetura](docs/architecture.md)
- [Modelo de domínio](docs/domain-model.md)
- [Funcionamento agêntico](docs/agentic-system.md)
- [Modelo de dados](docs/database/00-overview.md)
- [Decisões (ADRs)](docs/adr/)

Preços, estoques, fornecedores e identificadores são dados de
simulação.
