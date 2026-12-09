"""Projeção do saldo dia a dia: quando o produto falta e quanto se perde.

Cada dia começa com o saldo do anterior mais o que chega e vende até a procura
média. O que falta para atender é venda perdida: o cliente vai embora, a loja
não fica devendo. Assim se compara esperar a próxima revisão com pedir agora.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta

_DECIMALS = 6  # evita "falta" de 1e-15 por erro de ponto flutuante


@dataclass(frozen=True, slots=True)
class Arrival:
    """Entrega prevista: data e quantidade."""

    day: date
    qty: int

    def __post_init__(self) -> None:
        if self.qty < 0:
            raise ValueError(f"{self.day}: entrega negativa")


@dataclass(frozen=True, slots=True)
class ProjectedDay:
    day: date
    arriving_qty: int
    closing_qty: float  # saldo ao fim do dia, nunca negativo
    lost_qty: float  # procura média que ficou sem produto


@dataclass(frozen=True, slots=True)
class Projection:
    days: tuple[ProjectedDay, ...]

    @property
    def stockout_on(self) -> date | None:
        """Primeiro dia em que a procura média não é atendida por inteiro."""
        return next((d.day for d in self.days if d.lost_qty > 0), None)

    def lost_before(self, day: date) -> float:
        """Vendas perdidas esperadas antes de um dia, ex. a próxima chegada."""
        return round(sum(d.lost_qty for d in self.days if d.day < day), _DECIMALS)


def project(
    on_hand_qty: int,
    arrivals: Sequence[Arrival],
    mean_daily: float,
    start: date,
    days: int,
) -> Projection:
    if mean_daily < 0 or days < 1:
        raise ValueError("procura negativa ou horizonte vazio")
    if any(arrival.day < start for arrival in arrivals):
        raise ValueError("entrega anterior ao início: ela já está no saldo")
    stock = float(max(0, on_hand_qty))
    projected = []
    for offset in range(days):
        day = start + timedelta(days=offset)
        arriving = sum(arrival.qty for arrival in arrivals if arrival.day == day)
        available = stock + arriving
        sold = min(available, mean_daily)
        stock = round(available - sold, _DECIMALS)
        lost = round(mean_daily - sold, _DECIMALS)
        projected.append(ProjectedDay(day, arriving, stock, lost))
    return Projection(tuple(projected))
