# Mercearia Autônoma Simulada

Projeto de estudo: um simulador de mercearia em que agentes de IA
pequenos (SLMs) consultam um banco PostgreSQL, propõem compras de
reposição com justificativa verificável e aguardam aprovação humana.

> Em construção. Incrementos 1 e 2 concluídos: registros da loja (banco
> com o ledger de estoque, serviço de estoque em Python e cadastro do
> piloto) e o simulador (procura, estoque físico e o comando `sim run`).
> Próximo: a política de reposição e as compras. Ainda não há agentes
> nem interface web.

## Como rodar

Requer Docker e [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env   # troque POSTGRES_PASSWORD por uma senha local
docker compose up -d --wait
uv sync
uv run alembic upgrade head                      # cria as tabelas
uv run python -m mercearia.infrastructure.seed   # carrega o cadastro do piloto
uv run mercearia sim run --scenario normal --seed 42   # roda 28 dias simulados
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
