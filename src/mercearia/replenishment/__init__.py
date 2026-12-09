"""Reposição: a política (R,S) de referência, em contas puras e sem IO.

Quanto pedir sai de quatro passos: estimar a procura pelo histórico da loja,
calcular o alvo S para o horizonte R + L, descontar a posição de estoque e
arredondar para caixas. A projeção diz quando o produto falta sem um pedido.
"""
