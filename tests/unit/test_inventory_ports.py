"""Testes dos tipos de resultado da porta do estoque."""

from mercearia.inventory.ports import CountDivergence
from mercearia.shared.types import CountId


def test_divergence_separates_late_records_from_unexplained_gap() -> None:
    # A loja sabia de 10 un na hora da contagem; uma venda de 2 un daquele
    # horário só foi registrada depois (fato: 8). O repositor contou 7.
    divergence = CountDivergence(
        count_id=CountId(1), counted_qty=7, known_at_count=10, fact_at_count=8
    )

    assert divergence.late_records == -2
    assert divergence.unexplained == -1


def test_divergence_without_gap() -> None:
    divergence = CountDivergence(
        count_id=CountId(1), counted_qty=8, known_at_count=8, fact_at_count=8
    )

    assert divergence.late_records == 0
    assert divergence.unexplained == 0
