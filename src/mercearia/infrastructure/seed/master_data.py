"""Contrato dos arquivos de cadastro mestre: loja, catálogo e fornecedores.

Cada CSV corresponde a uma tabela do schema `core` e tem o nome dela. As chaves
estrangeiras usam códigos legíveis (`store_code`, `sku`, `supplier_code`) em vez
de ids. Tudo é validado aqui, antes de tocar o banco: tipos, formatos e
referências entre os arquivos.
"""

import csv
from collections import Counter
from collections.abc import Hashable, Iterable
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Annotated, Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PositiveInt,
    StringConstraints,
    model_validator,
)

from mercearia.config import PROJECT_ROOT
from mercearia.shared.types import as_money

PILOT_FOLDER = PROJECT_ROOT / "data" / "seed" / "pilot"


def _money(value: object) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, str | int | Decimal):
        raise ValueError("valor em reais deve vir como texto, por exemplo 4.99")
    try:
        return as_money(value)
    except InvalidOperation:
        raise ValueError(
            f"{value!r} não é um número; use ponto como separador decimal"
        ) from None


def _blank_to_none(value: object) -> object:
    return None if value == "" else value


def _known_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"fuso horário desconhecido: {value!r}") from None
    return value


def _ean13_check_digit(value: str) -> str:
    digits = [int(digit) for digit in value]
    total = sum(d * (3 if i % 2 else 1) for i, d in enumerate(digits[:12]))
    if (10 - total % 10) % 10 != digits[12]:
        raise ValueError(f"dígito verificador inválido no código de barras {value}")
    return value


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
OptionalText = Annotated[Text | None, BeforeValidator(_blank_to_none)]
Money = Annotated[Decimal, BeforeValidator(_money), Field(ge=0)]
PositiveMoney = Annotated[Decimal, BeforeValidator(_money), Field(gt=0)]
OptionalPositiveMoney = Annotated[PositiveMoney | None, BeforeValidator(_blank_to_none)]
Timezone = Annotated[str, AfterValidator(_known_timezone)]
# Os ids do piloto são de simulação (SIM-*), e os códigos de barras usam o
# prefixo 2, reservado para uso interno: nunca coincidem com produtos reais.
Sku = Annotated[str, StringConstraints(pattern=r"^SIM-[A-Z0-9-]+$")]
Barcode = Annotated[
    str, StringConstraints(pattern=r"^2[0-9]{12}$"), AfterValidator(_ean13_check_digit)
]
OptionalBarcode = Annotated[Barcode | None, BeforeValidator(_blank_to_none)]


class _Row(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class StoreRow(_Row):
    code: Text
    name: Text
    timezone: Timezone


class LocationRow(_Row):
    store_code: Text
    code: Text
    name: Text
    kind: Literal["SALES_FLOOR", "BACKROOM"]


class StorePolicyRow(_Row):
    store_code: Text
    valid_from: AwareDatetime
    review_period_days: PositiveInt
    review_weekday: Annotated[int, Field(ge=1, le=7)]  # segunda = 1
    service_level: Annotated[Decimal, Field(ge=Decimal("0.5"), lt=1)]


class CategoryRow(_Row):
    code: Text
    name: Text


class ProductRow(_Row):
    sku: Sku
    name: Text
    brand: OptionalText
    category_code: Text
    barcode: OptionalBarcode
    shelf_life_days: PositiveInt


class ProductPriceRow(_Row):
    store_code: Text
    sku: Sku
    unit_price: Money
    valid_from: AwareDatetime


class SupplierRow(_Row):
    code: Text
    name: Text
    status: Literal["ACTIVE", "CANDIDATE", "INACTIVE"]
    registered_at: AwareDatetime


class SupplierTermsRow(_Row):
    supplier_code: Text
    valid_from: AwareDatetime
    lead_time_days: PositiveInt
    lead_time_basis: Literal["CALENDAR", "BUSINESS"]
    min_order_amount: Money
    freight_amount: Money
    free_freight_threshold: OptionalPositiveMoney


class SupplierProductRow(_Row):
    supplier_code: Text
    supplier_sku: Text
    sku: Sku
    pack_size: PositiveInt
    min_order_packs: PositiveInt


class MasterData(BaseModel):
    """O cadastro inteiro, já conferido: chaves únicas e referências existentes."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    stores: tuple[StoreRow, ...]
    locations: tuple[LocationRow, ...]
    store_policies: tuple[StorePolicyRow, ...]
    categories: tuple[CategoryRow, ...]
    products: tuple[ProductRow, ...]
    product_prices: tuple[ProductPriceRow, ...]
    suppliers: tuple[SupplierRow, ...]
    supplier_terms: tuple[SupplierTermsRow, ...]
    supplier_products: tuple[SupplierProductRow, ...]

    @model_validator(mode="after")
    def _check_keys_and_references(self) -> Self:
        stores = {s.code for s in self.stores}
        categories = {c.code for c in self.categories}
        skus = {p.sku for p in self.products}
        suppliers = {s.code for s in self.suppliers}
        items = self.supplier_products
        problems = [
            *_repeated("stores", (s.code for s in self.stores)),
            *_repeated("locations", ((x.store_code, x.code) for x in self.locations)),
            *_repeated(
                "store_policies",
                ((p.store_code, p.valid_from) for p in self.store_policies),
            ),
            *_repeated("categories", (c.code for c in self.categories)),
            *_repeated("products", (p.sku for p in self.products)),
            *_repeated("barcode", (p.barcode for p in self.products if p.barcode)),
            *_repeated(
                "product_prices",
                ((p.store_code, p.sku, p.valid_from) for p in self.product_prices),
            ),
            *_repeated("suppliers", (s.code for s in self.suppliers)),
            *_repeated(
                "supplier_terms",
                ((t.supplier_code, t.valid_from) for t in self.supplier_terms),
            ),
            *_repeated(
                "supplier_sku", ((i.supplier_code, i.supplier_sku) for i in items)
            ),
            *_repeated(
                "embalagem", ((i.supplier_code, i.sku, i.pack_size) for i in items)
            ),
            *_unknown(
                "locations.store_code", (x.store_code for x in self.locations), stores
            ),
            *_unknown(
                "store_policies.store_code",
                (p.store_code for p in self.store_policies),
                stores,
            ),
            *_unknown(
                "products.category_code",
                (p.category_code for p in self.products),
                categories,
            ),
            *_unknown(
                "product_prices.store_code",
                (p.store_code for p in self.product_prices),
                stores,
            ),
            *_unknown("product_prices.sku", (p.sku for p in self.product_prices), skus),
            *_unknown(
                "supplier_terms.supplier_code",
                (t.supplier_code for t in self.supplier_terms),
                suppliers,
            ),
            *_unknown(
                "supplier_products.supplier_code",
                (i.supplier_code for i in items),
                suppliers,
            ),
            *_unknown("supplier_products.sku", (i.sku for i in items), skus),
            *_uncovered(
                "loja sem política", stores, (p.store_code for p in self.store_policies)
            ),
            *_uncovered(
                "produto sem preço", skus, (p.sku for p in self.product_prices)
            ),
            *_uncovered("produto sem fornecedor", skus, (i.sku for i in items)),
            *_uncovered(
                "fornecedor sem condições",
                suppliers,
                (t.supplier_code for t in self.supplier_terms),
            ),
        ]
        if problems:
            raise ValueError("; ".join(problems))
        return self


def read_master_data(folder: Path) -> MasterData:
    """Lê os CSV da pasta, um por tabela, e devolve o cadastro validado."""
    return MasterData.model_validate(
        {table: _read_csv(folder / f"{table}.csv") for table in MasterData.model_fields}
    )


def _read_csv(path: Path) -> list[dict[str, str]]:
    # utf-8-sig aceita também o arquivo salvo por planilhas, que põem um BOM.
    with path.open(newline="", encoding="utf-8-sig") as file:
        return list(csv.DictReader(file))


def _repeated(what: str, keys: Iterable[Hashable]) -> list[str]:
    counts = Counter(keys)
    return [f"{what} repetido: {key}" for key, n in counts.items() if n > 1]


def _unknown(what: str, references: Iterable[str], known: set[str]) -> list[str]:
    return [f"{what} inexistente: {ref}" for ref in sorted(set(references) - known)]


def _uncovered(what: str, required: set[str], covered: Iterable[str]) -> list[str]:
    return [f"{what}: {code}" for code in sorted(required - set(covered))]
