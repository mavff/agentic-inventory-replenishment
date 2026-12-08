"""Procura dos clientes (Strategy) e atraso até a venda chegar à loja."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Protocol

from mercearia.simulation.random_streams import RandomStreams, Source
from mercearia.simulation.scenario import Scenario


@dataclass(frozen=True, slots=True, order=True)
class Customer:
    """Um cliente procurando um produto (S7: um produto por cliente)."""

    arrives_at: datetime
    sku: str
    qty: int = 1


class DemandModel(Protocol):
    def customers(self, day: date) -> list[Customer]: ...


class PoissonDemand:
    """Clientes por dia ~ Poisson(média x fator do dia), um item cada.

    Os horários de chegada são sorteados entre a abertura e o fechamento.
    """

    def __init__(self, scenario: Scenario, streams: RandomStreams) -> None:
        self._scenario = scenario
        self._streams = streams

    def customers(self, day: date) -> list[Customer]:
        opening = self._scenario.opening(day)
        open_seconds = self._scenario.open_seconds()
        arrivals: list[Customer] = []
        for product in self._scenario.products:
            rng = self._streams.generator(Source.DEMAND, product.sku, day)
            count = int(rng.poisson(product.mean_daily * self._scenario.factor(day)))
            seconds = sorted(int(s) for s in rng.integers(0, open_seconds, size=count))
            arrivals.extend(
                Customer(opening + timedelta(seconds=s), product.sku) for s in seconds
            )
        return sorted(arrivals)


class SyncDelays:
    """Quanto tempo cada venda leva para ser registrada no sistema da loja."""

    def __init__(self, scenario: Scenario, streams: RandomStreams) -> None:
        self._scenario = scenario
        self._streams = streams

    def draw(self, sku: str, day: date, count: int) -> list[timedelta]:
        # Sorteia um atraso para cada cliente do dia, atendido ou não: assim o
        # estoque (que muda com a política) não desloca os sorteios seguintes.
        low, high = self._scenario.sync_delay_minutes
        rng = self._streams.generator(Source.SYNC_DELAY, sku, day)
        seconds = rng.integers(low * 60, high * 60 + 1, size=count)
        return [timedelta(seconds=int(s)) for s in seconds]
