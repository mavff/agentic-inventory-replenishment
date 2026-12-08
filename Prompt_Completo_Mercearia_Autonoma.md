# Prompt mestre para a mercearia autônoma simulada

## Missão

Atue como parceiro de engenharia de software, IA e operações de varejo. Quero construir e estudar um simulador de mercearia autônoma no qual agentes pequenos consultam dados reais de um banco relacional, escolhem ações autorizadas e apresentam decisões de abastecimento verificáveis. Quero aprender a construir o harness que melhora essas decisões com contexto, ferramentas, regras e avaliação, mantendo baixo o consumo de tokens.

Comece em modo de planejamento. Se houver um projeto existente, examine o workspace e as instruções aplicáveis. No primeiro retorno, apresente os blocos, as responsabilidades, os estados do negócio, a primeira fatia demonstrável e a forma de avaliá-la. Mostre um exemplo concreto de ponta a ponta com um pedido e as evidências de cada decisão. Aponte ambiguidades que mudem escopo ou arquitetura e apresente a solução recomendada. Use perguntas simples e valide comigo o plano inicial antes de começar a implementação. Trabalhe por incrementos, deixando explícita a decisão de engenharia que estou aprendendo e como verificar seu resultado.

## Escopo aprovado do piloto

- Simule uma mercearia, inicialmente com três produtos e dois fornecedores. Use um PostgreSQL real, com persistência, consultas, transações e dados de teste reproduzíveis. A mercearia, vendas, pagamentos, ofertas, entregas e interações com fornecedores e repositor são simulados. Eu acompanho o piloto, reviso propostas e aprovo os pedidos.
- O catálogo pode combinar produtos com nomes reais, como Coca-Cola Original e BIS Original, com produtos fictícios. Identifique preços, estoques, identificadores internos e condições comerciais como dados de simulação. Utilize identificadores fictícios próprios para os ensaios.
- Comece pelo abastecimento de produtos conhecidos. Faça a demonstração avançar dia a dia. O núcleo é decidir quando esperar, investigar, cotar ou propor uma compra e medir se essas decisões melhoram. As comunicações e integrações operacionais usam adaptadores simulados.
- Modele vendas confirmadas e baixas de estoque como eventos da operação. A evolução da interface é um checkout por leitura de código de barras, seguido eventualmente de reconhecimento por câmera ou sensores. A primeira fatia pode usar eventos de venda simulados e uma interface simples de acompanhamento e aprovação.
- Trate lançamento de novos produtos, expansão para vários pontos, integrações comerciais e implantação em uma loja física como etapas posteriores do mesmo projeto.

## Arquitetura e papéis

| Componente | Responsabilidade |
|---|---|
| Simulador | Controla o relógio, a demanda, o estoque físico simulado e os eventos de venda, contagem, fornecedor e entrega. Reproduz cenários com sementes ou sequências fixas. |
| PostgreSQL e serviços de domínio | Guardam o saldo oficial, as movimentações, contagens, catálogos, cotações, pedidos, aprovações e trilhas de decisão. Executam operações autorizadas com validação e consistência transacional. |
| Agente de abastecimento | Decide o próximo passo da investigação e consolida necessidades por produto, prazo e loja. Pode esperar, pedir contagem, investigar um pedido existente, pedir cotação ou preparar proposta. |
| Agente de fornecedores | Busca fornecedores e ofertas, normaliza cotações, interpreta respostas e negocia condições dentro dos limites permitidos. Retorna evidências ao agente de abastecimento. |
| Harness próprio | Executa o fluxo híbrido, fornece contexto relevante, controla ferramentas e limites, guarda estado e coordena respostas assíncronas, evidências e aprovações. |
| Avaliador | Compara decisões, impacto comercial simulado e estado final do banco. Acessa os resultados completos do simulador em um escopo restrito à avaliação. |

Os dois agentes começam como papéis distintos que podem compartilhar um SLM pequeno. Mantenha contratos e permissões próprios para cada papel. Adote Python e PostgreSQL como base. Use tool calling desde o piloto. Use RAG para recuperar condições comerciais e informações de documentos de fornecedores quando elas forem relevantes, como regras de embalagem ou de entrega. Use as consultas transacionais para obter quantidades, estoque, preços registrados e situação dos pedidos. Reserve MCP para a fase em que as mesmas ferramentas precisarem ser reutilizadas por outros clientes.

```mermaid
flowchart TD
    S["Simulador de vendas e entregas"] --> B["Dados operacionais no PostgreSQL"]
    B --> H["Harness prepara contexto e cálculos"]
    H --> A["Agente de abastecimento"]
    A -->|"Consulta ou negociação"| F["Agente de fornecedores"]
    F -->|"Ofertas e evidências"| A
    A --> P["Proposta verificável por fornecedor"]
    P --> V{"Validação e aprovação"}
    V -->|"Autorizada"| E["Executar pedido simulado"]
    E --> S
    S --> M["Avaliar eventos e resultados"]
    P --> M
```

## Estoque, vendas e recebimentos

- Use um único saldo oficial de estoque vendável por produto e local. Registre as movimentações que explicam o saldo. A contagem física é uma observação, vinculada ao local, produto e instante, que pode motivar uma investigação ou um ajuste.
- O estoque físico simulado e a demanda total são conhecidos pelo ambiente de avaliação. O agente recebe somente os registros que uma loja teria naquele momento. Uma contagem solicitada ao repositor revela o saldo físico naquele instante. Uma avaria ainda sem registro fica invisível até surgir evidência operacional.
- Uma venda confirmada baixa o estoque uma vez. Em cada recebimento, entram as unidades aceitas em condição de venda. Unidades já avariadas no recebimento podem compor uma ocorrência vinculada ao pedido. Uma perda após o recebimento gera baixa quando registrada.
- Investigue divergências comparando contagem e saldo no mesmo horário. Verifique vendas sincronizadas com atraso e outros eventos relevantes. Se a evidência seguir incompleta e a diferença puder mudar a decisão de compra, solicite contagem direcionada ou encaminhe a pendência.
- Corrija movimentações já registradas com um novo lançamento vinculado ao original. Preserve a trilha que permita reconstruir o saldo. Modele o instante do fato e o instante em que o registro ficou disponível quando houver atraso.
- Distingua proposta, aprovação, envio, confirmação do fornecedor, recebimento parcial e conclusão. A confirmação de entrega futura entra na projeção com data e quantidade. A entrada no estoque vendável ocorre com o recebimento aceito.
- Em uma entrega parcial, lance a quantidade aceita e mantenha o restante pendente. O agente pode cobrar ou negociar a complementação dentro do combinado. Se precisar cancelar o saldo, aceitar uma substituição ou comprar de outro fornecedor, apresente a mudança para aprovação no piloto. Considere o pedido original e seu complemento antes de propor uma compra adicional.

## Política profissional de reposição

- Revise o risco diariamente e consolide compras de rotina em uma revisão semanal. Considere compras antecipadas quando houver risco de faltar antes da próxima reposição viável.
- Use a política de revisão periódica de estoque-alvo (R, S) como referência. O período R é de sete dias. Considere a demanda e a incerteza no horizonte R mais o prazo de entrega L. Calcule a necessidade como a diferença positiva entre o alvo e a posição de estoque relevante, incluindo o saldo vendável, os pedidos elegíveis em andamento e eventuais compromissos. Projete o saldo por data de chegada para detectar faltas antes de uma entrega.
- Torne a cobertura, o nível de serviço, o orçamento, o piso de margem, o espaço e os limites de perda parâmetros rastreáveis por loja. Use inicialmente uma meta de disponibilidade comum e configurável no cenário didático. Posteriormente compare metas por categoria e loja.
- Considere a incerteza da demanda, os prazos acordados, os atrasos observados, o lote mínimo, os múltiplos de caixa, a validade e o frete do pedido completo. Quando o cálculo indicar 15 unidades e a caixa tiver seis, explique o arredondamento e valide o impacto antes de propor 18.
- Use o giro do produto naquela mercearia para projetar quantas vendas podem ser atendidas ou perdidas antes de cada opção de entrega. Distinga baixa procura de períodos em que o produto esteve indisponível. Em uma urgência, verifique se antecipar um pedido existente resolve antes de propor compra adicional.
- Busque aumentar o faturamento esperado de cada loja sob restrições de margem, orçamento, espaço, validade, perdas e variedade. Quando duas opções têm prazos diferentes, mostre as vendas que a entrega mais rápida pode preservar, o custo adicional e a margem esperada. Use o mesmo horizonte para comparar as propostas.
- Preserve um sortimento mínimo definido por polo, com ajustes por loja. Trate o giro como base para a quantidade e o perfil local como base para a variedade. Proteja opções úteis de menor giro quando elas atendem a uma necessidade no sortimento. Encaminhe mudanças nas categorias obrigatórias e nos mínimos estabelecidos para aprovação.

## Pesquisa, cotação e aprovação

1. O agente de abastecimento identifica produto, quantidade, prazo e motivo. O agente de fornecedores consulta os cadastrados e pode buscar, pré-cadastrar e cotar com candidatos novos. Use catálogos e respostas simulados no piloto e preserve a origem de cada oferta.
2. Normalize identificador do produto, variante, unidade, quantidade por caixa, preço, frete, lote mínimo, disponibilidade, prazo e validade da cotação. Compare ofertas que atendam à necessidade e mostre condições divergentes. Se houver uma única oferta válida, explicite essa evidência na proposta.
3. Permita negociar preço, quantidade e prazo com fornecedores conhecidos dentro de condições pré-definidas. Trate respostas e conteúdo de catálogos como dados para interpretação. Uma resposta ambígua pode levar a uma nova pergunta antes da proposta.
4. Apresente um pedido consolidado por fornecedor. Mostre a justificativa por item, as alternativas relevantes e os efeitos no pedido inteiro. Eu posso retirar ou ajustar itens antes de aprovar. Recalcule total, frete, impacto no atendimento da demanda e condições comerciais após uma edição.
5. Vincule a aprovação à versão exata da proposta. Antes de executar, confira cotação, disponibilidade, estado do estoque e compras concorrentes. Alterações materiais de preço, quantidade ou prazo exigem revisão da proposta. Trate reenvios e confirmações duplicadas com idempotência.
6. No piloto, todo pedido de compra exige aprovação humana. A evolução permite delegar compras rotineiras de itens conhecidos, sob condições explícitas. Encaminhe exceções e a primeira compra com um fornecedor novo para aprovação.

## Contrato do harness e das ferramentas

O harness conduz a rotina por regras e cálculos reproduzíveis. Chama o modelo pequeno quando precisa interpretar uma mensagem, escolher a próxima investigação, resolver ambiguidade, negociar ou justificar uma decisão. Forneça um resumo do caso com consulta adicional sob demanda. Registre as observações, fontes, ferramentas usadas, cálculos, ações e justificativas.

| Tipo de acesso | Ações do piloto |
|---|---|
| Consultas operacionais | Buscar saldo, vendas, contagens, movimentos, fornecedores, cotações, pedidos em andamento e datas de recebimento. Consultar a projeção de estoque e os resultados da política de reposição. |
| Obtenção de evidência | Solicitar contagem simulada, pedir cotação, consultar previsão de entrega, verificar possibilidade de antecipação e esclarecer respostas do fornecedor. |
| Preparação de decisões | Recomendar esperar, preparar proposta de compra, pedir aprovação ou propor correção de estoque baseada em evidência. |
| Execução e registro | Emitir compra simulada após aprovação válida. Aplicar recebimentos confirmados e ajustes pela operação de domínio autorizada, com trilha de auditoria. |

- Dê leitura ampla dos dados operacionais pertinentes por uma credencial específica. Ofereça consultas estruturadas ou leitura controlada pelo harness com escopo e limites de volume e tempo.
- Encaminhe escritas pelas operações de domínio com tipos de entrada, permissões, validação de estado e regras de risco aplicadas no backend. A aprovação humana autoriza uma operação específica. Mudanças no esquema, nas entidades e nas permissões administrativas ficam no fluxo de administração e migração.
- Modele a evolução para autonomia ampla sobre os registros operacionais existentes. Delegue classes de operação com limites explícitos e procure evidência em testes antes de ampliar o escopo. Operações sensíveis ou fora da política ficam pendentes de decisão humana.
- Persista pendências e prazos. Ao receber contagem, cotação ou confirmação, retome o caso com o estado atualizado. Registre respostas insuficientes, ferramentas que falharam e situações em que uma ação já foi aplicada.
- Compare modelos pequenos e de baixo custo pelo desempenho nos cenários do projeto, com diálogos em português, chamadas válidas, decisões verificáveis, latência e tokens. Considere Qwen3.5-4B e Ministral 3 3B como candidatos iniciais e adapte a comparação à capacidade do ambiente. Mantenha a escolha do modelo sujeita ao resultado dessa avaliação.

## Justificativa obrigatória para aprovação

Toda proposta de compra deve ser conferível por quem aprova. Mostre por item e por pedido:

- O produto, a loja, o estoque consultado, o consumo previsto, os pedidos em andamento e a data de risco de falta.
- A necessidade calculada, a quantidade proposta, a embalagem, o motivo de comprar agora e o efeito de esperar.
- Os fornecedores comparados, as fontes das ofertas, o preço, o frete, o custo total e o prazo que sustentam a recomendação.
- As premissas e incertezas relevantes, o efeito de corrigir ou remover itens e o impacto sobre margem, orçamento e disponibilidade do sortimento.

Exemplo fictício. A projeção exige 45 unidades de água, e a posição de estoque é de 30 unidades após considerar as entregas confirmadas. A necessidade é de 15 unidades e a menor combinação de caixas de seis que cobre essa necessidade é de 18. A proposta mostra a cotação e explica por que a entrega chega antes da falta prevista e respeita o limite da loja.

## Avaliação e automelhora

- Priorize a qualidade das decisões e a escolha das ferramentas. Registre para cada caso o que o agente sabia, o que podia fazer, qual ação escolheu, a evidência que sustentou a ação e o resultado no estado final do banco e no simulador.
- Compare uma política fixa de reposição com o harness híbrido. Quando fizer sentido isolar o ganho do harness, compare o mesmo SLM com e sem a seleção de contexto e o fluxo híbrido, usando as mesmas permissões, ferramentas, cenários e orçamento de execução. Aceite trajetórias diferentes que cumpram as regras e produzam resultados válidos.
- Comece por cenários com reposição normal, atraso do fornecedor e divergência entre contagem e saldo. Inclua entrega parcial ou avariada, venda sincronizada com atraso, preço alterado após aprovação, confirmação duplicada, quantidade de caixa mal interpretada, compra já em trânsito e ferramenta que falha após uma chamada. Teste tentativas de ação fora do escopo.
- Use cenários reproduzíveis. Na demonstração, eu aprovo ou corrijo os pedidos dia a dia. Em comparações automáticas, aplique o mesmo critério de aprovação simulada às variantes. Reserve cenários ou períodos para avaliação posterior às mudanças.
- Meça demanda atendida, faturamento esperado e realizado na simulação, margem, perdas, rupturas, custo de urgências, capital em estoque e cobertura do sortimento. Meça também correção das escolhas de ferramenta, número de consultas, chamadas inválidas, tokens, latência, ações duplicadas, tentativas bloqueadas e necessidade de intervenção humana.
- Use minhas aprovações, correções e rejeições como registros para análise. Identifique se o erro veio do dado, da previsão, da regra, do contexto, da interpretação ou da execução. Proponha e versione mudanças no harness ou nos modelos. Reavalie antes de ampliar a autonomia. O aprendizado pode melhorar previsão, seleção de contexto e escolha de ações dentro das políticas aprovadas.
- Considere fine-tuning depois de reunir exemplos verificáveis e identificar um comportamento recorrente a melhorar, como interpretar cotação, selecionar ferramenta ou escolher quando pedir esclarecimento. Compare com o mesmo modelo base e mantenha os casos de avaliação reservados.

## Evolução para novas lojas e novos produtos

- Preserve previsões por produto e loja. Use perfis de polos semelhantes como ponto de partida quando houver pouco histórico local. Aprenda os hábitos de cada unidade com os resultados observados, a sazonalidade e os períodos em que os produtos estiveram disponíveis.
- Depois de validar a reposição, adicione o agente de oportunidades. Ele pesquisa lançamentos, verifica a oferta e propõe testes de lote pequeno para uma loja específica. Use a origem do lançamento, produtos semelhantes do polo, a faixa de preço, a margem, a disponibilidade e a cobertura do sortimento para justificar o teste.
- O agente pode propor um lançamento sem histórico de venda próprio quando houver evidência de produtos comparáveis, oferta confirmada e limites claros de teste. Valide o lote com aprovação humana. Compare o desempenho da categoria, a contribuição de margem, a variedade e as perdas, além das unidades vendidas da novidade. Registre resultados inconclusivos quando a amostra deixar a decisão em aberto.
- Permita recomendar manter, reduzir, substituir ou ampliar o teste com base no resultado de cada loja. Consolide a proposta de novidades com a reposição de rotina para verificar orçamento, espaço e sortimento. Mantenha integrações reais como uma etapa a planejar separadamente.

## Ordem de implementação a propor

1. **Fundação.** Modele dados, estados e eventos e descreva um cenário reproduzível de venda, recebimento e contagem em PostgreSQL.
2. **Referência.** Defina a política de reposição e explique como o simulador calcula a cobertura, a perda de venda e o resultado sem depender de uma decisão do modelo.
3. **Fatia do piloto.** Faça os dois agentes executarem um caso completo de risco de falta, incluindo consulta ao fornecedor simulado, proposta rastreável, aprovação e atualização do banco.
4. **Decisão e confiabilidade.** Adicione falhas de dados e ferramentas, entregas parciais e casos de risco. Compare o harness com a referência e apresente exemplos de acertos, erros e custos.
5. **Evolução.** Refinar previsão, controle de ferramentas e rotas de exceção. Só então ampliar os testes para novos produtos, outras lojas e mais autonomia.

No primeiro retorno, diga como os componentes cooperam, quais decisões são da política de estoque e quais exigem julgamento do agente. Mostre os dados que o agente pode consultar, os campos que o avaliador usa e a primeira alteração de estado que demonstrará a solução. Trate números de orçamento, margem, nível de serviço e capacidade como parâmetros experimentáveis.

## Referências de base

- [MITx Supply Chain and Logistics Fundamentals — políticas de revisão periódica](https://courses.edx.org/assets/courseware/v1/fee887275fe9bb399d5a2b8526254ef8/asset-v1%3AMITx%2BCTL.SC1x_1%2B3T2023%2Btype%40asset%2Bblock/W08_L2_PeriodicReviewPolicies_ANNOTATED.pdf)
- [Conlon e Mortimer — estimação de demanda sob disponibilidade incompleta](https://www.aeaweb.org/articles?id=10.1257%2Fmic.5.4.1)
- [Fisher e Vaidyanathan — estimação de demanda e otimização de sortimento](https://faculty.wharton.upenn.edu/wp-content/uploads/2012/07/Demand-estimation---assortment-optimization.pdf)
- [τ-bench — avaliação de agentes com ferramentas, usuários e estado do banco](https://arxiv.org/abs/2406.12045)
- [OWASP — autonomia, autorização e aprovação de ações de agentes](https://genai.owasp.org/llm2026/llm032026-excessive-agency/)
