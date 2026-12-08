"""Sorteios reproduzíveis e independentes por fonte, produto e dia.

Cada combinação (fonte, produto, dia) tem o próprio gerador, derivado da semente
da execução. Assim, mudar a política, o horizonte ou a lista de produtos não
altera a procura sorteada para os outros: é a técnica de números aleatórios
comuns (Law, Simulation Modeling and Analysis), que deixa a comparação entre
variantes justa.
"""

import zlib
from dataclasses import dataclass
from datetime import date
from enum import IntEnum

import numpy as np


class Source(IntEnum):
    """Fontes de aleatoriedade; nenhuma consome os sorteios da outra."""

    DEMAND = 1
    SYNC_DELAY = 2


@dataclass(frozen=True, slots=True)
class RandomStreams:
    seed: int

    def __post_init__(self) -> None:
        if self.seed < 0:
            raise ValueError("a semente não pode ser negativa")

    def generator(self, source: Source, sku: str, day: date) -> np.random.Generator:
        # crc32 é estável entre execuções, ao contrário de hash(), que muda a cada
        # processo do Python.
        key = (int(source), zlib.crc32(sku.encode()), day.toordinal())
        return np.random.default_rng(np.random.SeedSequence(self.seed, spawn_key=key))
