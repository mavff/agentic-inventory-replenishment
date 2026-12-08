"""O mundo: o estoque físico real, que só o simulador conhece."""

from collections.abc import Mapping

from mercearia.simulation.demand import Customer


class World:
    """Atende cada cliente com o que existe de fato na prateleira (S2)."""

    def __init__(self, opening: Mapping[str, int]) -> None:
        if any(qty < 0 for qty in opening.values()):
            raise ValueError("estoque inicial negativo")
        self._stock = dict(opening)

    def on_hand(self, sku: str) -> int:
        return self._stock[sku]

    def serve(self, customer: Customer) -> int:
        """Entrega o que houver, até o pedido; devolve a quantidade atendida."""
        if customer.sku not in self._stock:
            raise KeyError(f"{customer.sku} não está no mundo simulado")
        fulfilled = min(customer.qty, self._stock[customer.sku])
        self._stock[customer.sku] -= fulfilled
        return fulfilled
