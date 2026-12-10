"""Tipos compartilhados pelo domínio: identificadores, instantes e valores.

Os identificadores são `NewType`: em tempo de execução são `int`, mas o mypy
impede passar um `ProductId` onde se espera um `LocationId`.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import NewType, Self

StoreId = NewType("StoreId", int)
LocationId = NewType("LocationId", int)
ProductId = NewType("ProductId", int)
SaleId = NewType("SaleId", int)
SaleLineId = NewType("SaleLineId", int)
CountId = NewType("CountId", int)
AdjustmentId = NewType("AdjustmentId", int)
MovementId = NewType("MovementId", int)
SupplierId = NewType("SupplierId", int)
PolicyRunId = NewType("PolicyRunId", int)
SupplierProductId = NewType("SupplierProductId", int)
QuoteRequestId = NewType("QuoteRequestId", int)
QuoteRequestItemId = NewType("QuoteRequestItemId", int)
SupplierMessageId = NewType("SupplierMessageId", int)
OfferId = NewType("OfferId", int)
ProposalId = NewType("ProposalId", int)
ProposalVersionId = NewType("ProposalVersionId", int)
ApprovalDecisionId = NewType("ApprovalDecisionId", int)

MONEY_PLACES = 2
UNIT_COST_PLACES = 4


def _require_aware(name: str, value: datetime) -> None:
    if value.utcoffset() is None:
        raise ValueError(f"{name} precisa de fuso horário: {value!r}")


@dataclass(frozen=True, slots=True)
class FactTime:
    """Os dois tempos de um fato: quando aconteceu e quando a loja soube dele."""

    occurred_at: datetime
    recorded_at: datetime

    def __post_init__(self) -> None:
        _require_aware("occurred_at", self.occurred_at)
        _require_aware("recorded_at", self.recorded_at)
        if self.recorded_at < self.occurred_at:
            raise ValueError("recorded_at não pode ser anterior a occurred_at")

    @classmethod
    def at(cls, instant: datetime) -> Self:
        """Fato registrado no mesmo instante em que aconteceu."""
        return cls(occurred_at=instant, recorded_at=instant)


def to_decimal(value: Decimal | int | str, *, places: int) -> Decimal:
    """Converte para Decimal exato com no máximo `places` casas decimais.

    Recusa float (em ponto flutuante, 0.1 + 0.2 != 0.3) e recusa valores com
    mais casas do que o banco guarda, em vez de arredondá-los em silêncio.
    """
    if isinstance(value, float):
        raise TypeError("use Decimal, int ou str para valores, nunca float")
    amount = Decimal(value)
    if not amount.is_finite():
        raise ValueError(f"valor não finito: {value!r}")
    if amount != amount.quantize(Decimal(1).scaleb(-places)):
        raise ValueError(f"{value!r} tem mais de {places} casas decimais")
    return amount


def as_money(value: Decimal | int | str) -> Decimal:
    """Valor em reais, com 2 casas (preços)."""
    return to_decimal(value, places=MONEY_PLACES)


def as_unit_cost(value: Decimal | int | str) -> Decimal:
    """Custo unitário, com 4 casas (custo médio ponderado)."""
    return to_decimal(value, places=UNIT_COST_PLACES)
