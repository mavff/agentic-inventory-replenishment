"""Testes do contrato dos arquivos de cadastro (sem banco)."""

import pytest
from pydantic import ValidationError

from mercearia.infrastructure.seed.master_data import (
    PILOT_FOLDER,
    MasterData,
    read_master_data,
)
from tests.samples import Rows, master_data_rows


def rejected(rows: Rows, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        MasterData.model_validate(rows)


def test_pilot_files_are_valid() -> None:
    pilot = read_master_data(PILOT_FOLDER)

    assert len(pilot.products) == 38
    assert len(pilot.suppliers) == 6
    beta = [i for i in pilot.supplier_products if i.supplier_code == "FOR-BETA"]
    assert {i.min_order_packs for i in beta} == {2}


def test_blank_cells_become_none() -> None:
    data = MasterData.model_validate(master_data_rows())

    assert data.products[0].brand is None
    assert data.products[0].barcode is None
    assert data.supplier_terms[0].free_freight_threshold is None


@pytest.mark.parametrize(
    ("price", "message"),
    [("4,99", "ponto"), ("4.999", "2 casas"), ("-1.00", "greater than or equal")],
)
def test_price_must_be_exact_reais(price: str, message: str) -> None:
    rows = master_data_rows()
    rows["product_prices"][0]["unit_price"] = price

    rejected(rows, message)


def test_unknown_column_is_rejected() -> None:
    rows = master_data_rows()
    rows["products"][0]["preco"] = "3.49"

    rejected(rows, "Extra inputs are not permitted")


def test_timestamp_needs_offset() -> None:
    rows = master_data_rows()
    rows["product_prices"][0]["valid_from"] = "2026-01-01T00:00:00"

    rejected(rows, "timezone")


def test_barcode_needs_valid_check_digit() -> None:
    rows = master_data_rows()
    rows["products"][0]["barcode"] = "2000000000012"

    rejected(rows, "dígito verificador")


def test_sku_must_be_simulated() -> None:
    rows = master_data_rows()
    rows["products"][0]["sku"] = "COCA-350"

    rejected(rows, "SIM-")


def test_timezone_must_exist() -> None:
    rows = master_data_rows()
    rows["stores"][0]["timezone"] = "America/Lugar_Nenhum"

    rejected(rows, "fuso horário")


def test_references_must_exist() -> None:
    rows = master_data_rows()
    rows["products"][0]["category_code"] = "NAO-EXISTE"

    rejected(rows, "products.category_code inexistente: NAO-EXISTE")


def test_repeated_sku_is_rejected() -> None:
    rows = master_data_rows()
    rows["products"].append(dict(rows["products"][0]))

    rejected(rows, "products repetido: SIM-T")


def test_every_product_needs_a_supplier() -> None:
    rows = master_data_rows()
    rows["supplier_products"] = []

    rejected(rows, "produto sem fornecedor: SIM-T")


def test_every_store_needs_a_policy() -> None:
    rows = master_data_rows()
    rows["store_policies"] = []

    rejected(rows, "loja sem política: LJ-T")


def test_service_level_below_half_is_rejected() -> None:
    rows = master_data_rows()
    rows["store_policies"][0]["service_level"] = "0.40"

    rejected(rows, "service_level")
