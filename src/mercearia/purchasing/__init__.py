"""Compras: propostas versionadas, a decisão humana e, depois, os pedidos.

Uma proposta junta, para um fornecedor, os itens que a política mandou comprar,
cada um com a oferta que dá preço e data. Ela só muda por versões novas, e a
decisão vale para o conteúdo exato que foi exibido (versão + hash).
"""
