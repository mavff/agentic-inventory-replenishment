"""Domínio de estoque: os fatos que a loja registra e as regras de cada um.

Módulo puro: não conhece banco, relógio nem rede. Cada comando é um objeto de
valor imutável que só existe se for válido. O serviço grava os comandos numa
transação, e o banco confere as mesmas regras de novo (defesa em profundidade).
"""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from mercearia.shared.types import (
    CountId,
    FactTime,
    LocationId,
    MovementId,
    ProductId,
    as_money,
    as_unit_cost,
)


class MovementKind(StrEnum):
    """Tipos de lançamento do ledger (espelha o CHECK de core.stock_movements)."""

    OPENING = "OPENING"
    SALE = "SALE"
    ADJUSTMENT = "ADJUSTMENT"
    CORRECTION = "CORRECTION"


class SaleChannel(StrEnum):
    """Origem do cupom (espelha o CHECK de core.sales)."""

    SIMULATED = "SIMULATED"
    CHECKOUT = "CHECKOUT"


class AdjustmentReason(StrEnum):
    """Motivos de ajuste (espelha o CHECK de core.stock_adjustments)."""

    DAMAGE = "DAMAGE"
    EXPIRY = "EXPIRY"
    LOSS = "LOSS"
    FOUND = "FOUND"
    COUNT_DIFFERENCE = "COUNT_DIFFERENCE"

    def accepts(self, qty_delta: int) -> bool:
        """Diz se a quantidade tem o sinal que o motivo exige."""
        if qty_delta == 0:
            return False
        if self in _REMOVES_STOCK:
            return qty_delta < 0
        if self is AdjustmentReason.FOUND:
            return qty_delta > 0
        return True  # diferença de contagem: o sinal vem da própria contagem


_REMOVES_STOCK = frozenset(
    {AdjustmentReason.DAMAGE, AdjustmentReason.EXPIRY, AdjustmentReason.LOSS}
)


def _require_text(name: str, value: str) -> None:
    if not value.strip():
        raise ValueError(f"{name} não pode ser vazio")


@dataclass(frozen=True, slots=True)
class OpenStock:
    """Abertura do par local x produto: saldo e custo iniciais (R27)."""

    location_id: LocationId
    product_id: ProductId
    qty: int
    unit_cost: Decimal
    times: FactTime

    def __post_init__(self) -> None:
        if self.qty < 0:
            raise ValueError("a abertura não pode ter quantidade negativa")
        if as_unit_cost(self.unit_cost) < 0:
            raise ValueError("o custo unitário não pode ser negativo")

    @property
    def idempotency_key(self) -> str:
        return f"opening:{self.location_id}:{self.product_id}"


@dataclass(frozen=True, slots=True)
class SaleLine:
    """Item de um cupom, com o preço efetivamente cobrado."""

    product_id: ProductId
    qty: int
    unit_price: Decimal

    def __post_init__(self) -> None:
        if self.qty <= 0:
            raise ValueError("a quantidade vendida precisa ser positiva")
        if as_money(self.unit_price) < 0:
            raise ValueError("o preço não pode ser negativo")


@dataclass(frozen=True, slots=True)
class RecordSale:
    """Cupom de venda confirmado; cada item baixa o estoque uma única vez (R5)."""

    location_id: LocationId
    external_ref: str
    channel: SaleChannel
    times: FactTime
    lines: tuple[SaleLine, ...]

    def __post_init__(self) -> None:
        _require_text("external_ref", self.external_ref)
        if not self.lines:
            raise ValueError("um cupom precisa de pelo menos um item (R19)")

    def numbered_lines(self) -> tuple[tuple[int, SaleLine], ...]:
        """Itens com o número da linha no cupom, começando em 1."""
        return tuple(enumerate(self.lines, start=1))

    def movement_key(self, line_no: int) -> str:
        """Chave de idempotência do lançamento que baixa o item."""
        return f"sale:{self.external_ref}:{line_no}"


@dataclass(frozen=True, slots=True)
class RecordCount:
    """Contagem física: uma observação do estoque num instante (R8)."""

    location_id: LocationId
    product_id: ProductId
    counted_qty: int
    counted_by: str
    external_ref: str
    times: FactTime

    def __post_init__(self) -> None:
        if self.counted_qty < 0:
            raise ValueError("a contagem não pode ser negativa")
        _require_text("counted_by", self.counted_by)
        _require_text("external_ref", self.external_ref)


@dataclass(frozen=True, slots=True)
class RecordAdjustment:
    """Ajuste de estoque com motivo e evidência (R7, R8)."""

    location_id: LocationId
    product_id: ProductId
    qty_delta: int
    reason: AdjustmentReason
    authorized_by: str
    external_ref: str
    times: FactTime
    physical_count_id: CountId | None = None
    note: str | None = None

    def __post_init__(self) -> None:
        if not self.reason.accepts(self.qty_delta):
            raise ValueError(
                f"quantidade {self.qty_delta} incompatível com o motivo {self.reason}"
            )
        if (
            self.reason is AdjustmentReason.COUNT_DIFFERENCE
            and self.physical_count_id is None
        ):
            raise ValueError("diferença de contagem exige a contagem que a motivou")
        _require_text("authorized_by", self.authorized_by)
        _require_text("external_ref", self.external_ref)

    @property
    def idempotency_key(self) -> str:
        return f"adjustment:{self.external_ref}"


@dataclass(frozen=True, slots=True)
class CorrectMovement:
    """Correção de um lançamento: novo lançamento vinculado ao original (R3)."""

    original_id: MovementId
    qty_delta: int
    external_ref: str
    times: FactTime

    def __post_init__(self) -> None:
        if self.qty_delta == 0:
            raise ValueError("uma correção precisa mudar a quantidade")
        _require_text("external_ref", self.external_ref)

    @property
    def idempotency_key(self) -> str:
        return f"correction:{self.external_ref}"
