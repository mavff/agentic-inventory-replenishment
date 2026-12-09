"""Cadastro mestre mínimo e válido, com códigos próprios de cada teste."""

T0 = "2026-01-01T00:00:00-03:00"

Rows = dict[str, list[dict[str, str]]]


def master_data_rows(tag: str = "T") -> Rows:
    """Linhas como sairiam dos CSV: tudo texto, célula vazia para ausente."""
    store, category, sku, supplier = (
        f"LJ-{tag}",
        f"CAT-{tag}",
        f"SIM-{tag}",
        f"FOR-{tag}",
    )
    return {
        "stores": [
            {"code": store, "name": "Loja de teste", "timezone": "America/Sao_Paulo"}
        ],
        "locations": [
            {
                "store_code": store,
                "code": "VENDA",
                "name": "Área de venda",
                "kind": "SALES_FLOOR",
            }
        ],
        "store_policies": [
            {
                "store_code": store,
                "valid_from": T0,
                "review_period_days": "7",
                "review_weekday": "1",
                "service_level": "0.95",
            }
        ],
        "categories": [{"code": category, "name": "Teste"}],
        "products": [
            {
                "sku": sku,
                "name": "Produto de teste",
                "brand": "",
                "category_code": category,
                "barcode": "",
                "shelf_life_days": "365",
            }
        ],
        "product_prices": [
            {"store_code": store, "sku": sku, "unit_price": "3.49", "valid_from": T0}
        ],
        "suppliers": [
            {
                "code": supplier,
                "name": "Fornecedor de teste",
                "status": "ACTIVE",
                "registered_at": T0,
            }
        ],
        "supplier_terms": [
            {
                "supplier_code": supplier,
                "valid_from": T0,
                "lead_time_days": "2",
                "lead_time_basis": "CALENDAR",
                "min_order_amount": "150.00",
                "freight_amount": "20.00",
                "free_freight_threshold": "",
            }
        ],
        "supplier_products": [
            {
                "supplier_code": supplier,
                "supplier_sku": f"S-{tag}",
                "sku": sku,
                "pack_size": "6",
                "min_order_packs": "1",
            }
        ],
    }
