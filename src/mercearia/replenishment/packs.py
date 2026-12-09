"""Arredondamento por caixa: o fornecedor vende caixas, não unidades.

Pede-se o menor número de caixas que cobre a necessidade, respeitando o mínimo
de caixas do fornecedor. O excesso é sempre explicado em unidades e em dias de
procura, para o aprovador ver o custo do arredondamento.
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PackRule:
    """Embalagem de compra de um produto num fornecedor."""

    pack_size: int  # unidades por caixa
    min_packs: int = 1  # mínimo de caixas por item do pedido

    def __post_init__(self) -> None:
        if self.pack_size < 1 or self.min_packs < 1:
            raise ValueError("caixa e mínimo de caixas precisam ser positivos")


@dataclass(frozen=True, slots=True)
class RoundedOrder:
    """Quantidade a pedir em caixas inteiras e o porquê."""

    need_qty: int
    pack_size: int
    packs: int
    raised_to_minimum: bool  # o mínimo do fornecedor aumentou o pedido

    @property
    def qty(self) -> int:
        return self.packs * self.pack_size

    @property
    def extra_qty(self) -> int:
        return self.qty - self.need_qty

    def explain(self, mean_daily: float) -> str:
        """Frase para a proposta, ex.: 15 un → 3 caixas de 6 = 18 un (+3)."""
        if self.packs == 0:
            return "sem necessidade: nada a pedir"
        text = (
            f"necessidade de {self.need_qty} un; caixa de {self.pack_size} → "
            f"{self.packs} caixa(s) = {self.qty} un"
        )
        if self.raised_to_minimum:
            text += f" (mínimo do fornecedor: {self.packs} caixas)"
        if self.extra_qty and mean_daily > 0:
            days = f"{self.extra_qty / mean_daily:.2f}".replace(".", ",")
            text += f"; {self.extra_qty} un a mais, cerca de {days} dia(s) de procura"
        elif self.extra_qty:
            text += f"; {self.extra_qty} un a mais"
        return text


def round_to_packs(need_qty: int, rule: PackRule) -> RoundedOrder:
    if need_qty < 0:
        raise ValueError("necessidade negativa")
    packs = -(-need_qty // rule.pack_size)  # divisão com arredondamento para cima
    raised = 0 < packs < rule.min_packs
    if raised:
        packs = rule.min_packs
    return RoundedOrder(need_qty, rule.pack_size, packs, raised)
