# Contexto do projeto para assistentes de IA

Leia este arquivo antes de alterar o repositório. Responda ao proprietário em português claro. Este arquivo é um mapa de trabalho: os requisitos completos estão em `docs/requirements.md`; as decisões de arquitetura, em `docs/architecture.md`, `docs/domain-model.md`, `docs/agentic-system.md`, `docs/database/` e `docs/adr/`.

## Objetivo e estado real

- Simulador de mercearia autônoma: agentes pequenos (SLM de ~3–4B) consultam um PostgreSQL real, escolhem ações autorizadas e apresentam propostas de compra verificáveis, aprovadas por um humano. O foco de aprendizado é o harness próprio (contexto, ferramentas, guardas e avaliação) com baixo consumo de tokens.
- Estado atual: **incremento 3 (política e compras) em andamento**: prontos a política de reposição, o fornecimento e as propostas com aprovação. A política é a (R,S) de referência no pacote `replenishment` (previsão só com os dias sem falta, alvo S, posição, necessidade, arredondamento por caixa e projeção com data de falta), com a migração 0005 (`store_policies` e `policy_runs`, com as views do agente de reposição), a política do piloto no cadastro (R = 7, segunda, 95%) e o serviço `ReplenishmentReview`, que grava um cálculo por produto e fornecedor. O fornecimento é a migração 0006 (cotações, mensagens dos fornecedores e ofertas, com as views dos agentes) e o pacote `sourcing` (pedir cotação, registrar a resposta e a oferta normalizada por unidade, com reenvio seguro; o agente de reposição vê só as ofertas, nunca o texto). As propostas são a migração 0007 e o pacote `purchasing`: proposta por fornecedor com versões, hash dos itens recalculado pelo banco no COMMIT, decisão presa à versão + hash, item montado a partir do cálculo da política e reenvio seguro. Faltam os pedidos e recebimentos (pedido sem duplicidade, confirmação, recebimento parcial e entrada no estoque) e o laço no simulador (feature C: fornecedor e aprovador simulados, aquecimento de 4 semanas e relatório com reposição). Os incrementos 1 e 2 estão concluídos: migrações 0001–0004 (schemas, relógio da loja, catálogo, vendas, contagens, ajustes, ledger com saldo mantido por trigger, papéis do banco, views por agente e o schema `sim`), o contexto Estoque (`inventory`) com o adaptador PostgreSQL, a carga idempotente do cadastro do piloto (38 produtos e 6 fornecedores, em `data/seed/pilot`), o simulador (`simulation`: cenário, sorteios por fonte, procura Poisson, mundo e motor com relatório reproduzível), o cenário `normal` e a CLI `mercearia sim run`, e testes unitários, de integração, de propriedade (Hypothesis) e de contrato entre o código e o banco. Não há compras, agentes nem interface web. Não descreva funcionalidades planejadas como prontas. Atualize esta seção ao fim de cada feature.

## Como trabalhar com o proprietário

- **Arquivo por arquivo:** mostre o conteúdo completo de um arquivo no chat e escreva só depois de um "ok" explícito. Explique a fundo apenas os assuntos complexos (ledger bitemporal, política (R,S), guardas, avaliação); em interface e boilerplate, seja breve.
- Comandos que alteram o sistema (instalações, containers, migrações, commits, push) também precisam de "ok".
- **Commits pequenos e incrementais:** cada bloco concluído (um documento aprovado, uma migração com seus testes, um módulo implementado e verificado) vira um commit próprio, com mensagem `tipo(escopo): descrição` em português (`feat`, `fix`, `docs`, `test`, `refactor`, `chore`). Não misture blocos diferentes no mesmo commit; proponha o commit ao fim de cada bloco.
- **Mensagem de commit autoexplicativa:** a descrição diz, numa frase curta, o que mudou no sistema, para quem lê o histórico sem conhecer o plano. Nunca use rótulos internos do planejamento (incremento 3, feature B1, bloco 2, "fecha a feature A"). Se a mudança não cabe numa frase, divida em commits menores, um por funcionalidade e por tipo (`feat`, `fix`, `docs`...). Exemplos: `feat(sourcing): converte o preço da caixa em preço por unidade`, `docs(domain): adiciona cotações e ofertas ao modelo de domínio`; evite `docs: fecha a feature B1`. O título do PR segue a mesma regra.
- **Uma branch por feature, com PR no fim:** cada feature nova (por exemplo, o motor da simulação) é feita numa branch própria criada a partir de `main` (`feat/<nome>`, `fix/<nome>`), com os commits pequenos dentro dela. Ao terminar, peça o ok do proprietário para o push da branch; só depois dele abra um pull request com o resumo, as verificações rodadas e o que ficou de fora. O merge em `main` também só acontece com o ok do proprietário. Ajustes só de documentação podem ir direto para `main`, com o push também aprovado antes.
- Depois de escrever, rode as verificações e mostre o resultado real, inclusive as falhas.
- Aplique SOLID e design patterns quando melhorarem a legibilidade e a manutenção; não crie abstrações sem uso.

## Decisões que valem para todo o código

- Identificadores em inglês; docs, UI, prompts e diálogos dos agentes em pt-BR.
- Arquitetura hexagonal: domínio puro, sem IO; portas (`LLMClient`, `Retriever`, gateways, `Clock`) com adaptadores na infraestrutura.
- Cada dependência entra no `pyproject.toml` junto com o primeiro código que a usa.
- O ledger de estoque só recebe INSERT; uma correção é um novo lançamento vinculado ao original; todo registro tem `occurred_at` (fato) e `recorded_at` (disponível).
- Cada agente lê apenas as views do seu schema (`replenishment_view` ou `supplier_view`), com o que a loja sabe no instante simulado. O schema `sim` é exclusivo do simulador e do avaliador.
- Fatos só recebem INSERT; status de cotação, proposta e pedido são derivados dos fatos (views). O modelo de dados completo está em `docs/database/`.
- SLMs via API do OpenRouter, só a partir do incremento 5. Os testes usam o `ScriptedLLM`, sem rede.
- Os dados do piloto são de simulação: nomes reais (Coca-Cola, BIS) com preços, estoques e IDs fictícios (`SIM-*`).

## Comandos

```bash
docker compose up -d --wait   # PostgreSQL 18 + pgvector em 127.0.0.1:5433
uv sync                       # ambiente Python 3.12 a partir do uv.lock
uv run alembic upgrade head   # migra o banco de laboratório (mercearia)
uv run python -m mercearia.infrastructure.seed  # carrega o cadastro do piloto
uv run mercearia sim run --scenario normal --seed 42  # simulação num banco próprio (mercearia_sim_*)
uv run pytest                 # o marcador `integration` exige o banco no ar
uv run ruff check && uv run ruff format --check
uv run mypy                   # modo estrito em src/ e tests/
```

## Segredos

- O `.env` (fora do git) guarda a senha do banco local e, no futuro, a chave do OpenRouter. Nunca exiba esses valores nem os copie para o chat, logs ou commits. O `.env.example` documenta as variáveis.
