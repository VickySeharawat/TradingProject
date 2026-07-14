from __future__ import annotations

from typing import Any
from urllib.parse import quote

from trading_ai.execution_engine.delta_product_catalog import DeltaProductCatalog, DeltaProductCatalogStore


class DeltaRestMarketData:
    """Delta REST market-data facade used by Strategy Builder boundaries."""

    def __init__(
        self,
        client: Any,
        *,
        product_catalog_store: DeltaProductCatalogStore | None = None,
    ) -> None:
        self.client = client
        self.product_catalog_store = product_catalog_store or DeltaProductCatalogStore()

    def refresh_products(self) -> DeltaProductCatalog:
        response = self.client.get_products() if hasattr(self.client, "get_products") else self.client.request("GET", "/v2/products")
        return self.product_catalog_store.refresh(response)

    def ticker(self, symbol: str) -> dict[str, Any]:
        normalized = _symbol(symbol)
        return self.client.request("GET", f"/v2/tickers/{quote(normalized, safe='')}")

    def history_candles(
        self,
        symbol: str,
        *,
        resolution: str,
        start: int,
        end: int,
    ) -> dict[str, Any]:
        if int(end) <= int(start):
            raise ValueError("Delta candle history end must be after start.")
        return self.client.request(
            "GET",
            "/v2/history/candles",
            query={
                "symbol": _symbol(symbol),
                "resolution": str(resolution),
                "start": int(start),
                "end": int(end),
            },
        )


def _symbol(symbol: str) -> str:
    normalized = str(symbol or "").strip().upper()
    if not normalized:
        raise ValueError("Delta market-data symbol is required.")
    return normalized
