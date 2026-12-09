"""Leitura do cadastro para o simulador: ids e preços (papel merc_simulator)."""

from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal

from mercearia.infrastructure.db.unit_of_work import DatabaseRole, UnitOfWork
from mercearia.shared.types import LocationId, ProductId
from mercearia.simulation.ports import PriceBook, StoreLayout

_SELECT_LOCATION = """
    SELECT l.id
      FROM core.locations AS l
      JOIN core.stores AS s ON s.id = l.store_id
     WHERE s.code = %s AND l.code = %s
"""

_SELECT_PRODUCTS = "SELECT sku, id FROM core.products WHERE sku = ANY(%s)"

_SELECT_PRICES = """
    SELECT p.sku, pp.valid_from, pp.unit_price
      FROM core.product_prices AS pp
      JOIN core.products AS p ON p.id = pp.product_id
      JOIN core.stores AS s ON s.id = pp.store_id
     WHERE s.code = %s AND p.sku = ANY(%s)
     ORDER BY p.sku, pp.valid_from
"""


class PostgresStoreCatalog:
    def __init__(self, conninfo: str) -> None:
        self._conninfo = conninfo

    def layout(
        self, store_code: str, location_code: str, skus: Sequence[str]
    ) -> StoreLayout:
        """Resolve local, produtos e preços; recusa códigos fora do cadastro."""
        with UnitOfWork(self._conninfo, DatabaseRole.SIMULATOR) as uow:
            connection = uow.connection
            location = connection.execute(
                _SELECT_LOCATION, (store_code, location_code)
            ).fetchone()
            if location is None:
                raise LookupError(
                    f"local {location_code} da loja {store_code} não existe"
                )
            products = {
                sku: ProductId(product_id)
                for sku, product_id in connection.execute(
                    _SELECT_PRODUCTS, (list(skus),)
                )
            }
            missing = sorted(set(skus) - products.keys())
            if missing:
                raise LookupError(f"produtos fora do cadastro: {', '.join(missing)}")
            history: dict[str, list[tuple[datetime, Decimal]]] = defaultdict(list)
            for sku, valid_from, price in connection.execute(
                _SELECT_PRICES, (store_code, list(skus))
            ):
                history[sku].append((valid_from, price))
        prices = PriceBook({sku: tuple(versions) for sku, versions in history.items()})
        return StoreLayout(LocationId(location[0]), products, prices)
