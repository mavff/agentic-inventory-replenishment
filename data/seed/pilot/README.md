# Cadastro do piloto (dados de simulação)

Cada arquivo é uma tabela do schema `core`, com o mesmo nome. As referências entre arquivos usam códigos (`store_code`, `sku`, `supplier_code`), nunca ids.

- **Simulação:** as marcas dos produtos são reais, exceto Fonte Aurora (fictícia). Preços, códigos de barras, SKUs, fornecedores e condições são fictícios. Os preços são estimativas de varejo de conveniência e não refletem nenhuma loja.
- **Formato:** UTF-8, separador vírgula, ponto como separador decimal (`4.99`), instantes com fuso (`2026-01-01T00:00:00-03:00`) e célula vazia para valor ausente.
- **Códigos de barras:** prefixo 2, reservado para uso interno, com dígito verificador EAN-13 válido. Nunca coincidem com um produto real.
- **Estoque inicial:** não fica aqui. Cada cenário do simulador define o seu.

Para carregar no banco: `uv run python -m mercearia.infrastructure.seed`. A carga só insere: rodar de novo não muda nada, e uma linha alterada é recusada em vez de sobrescrever o banco.
