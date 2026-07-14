"""Market and indicator route contracts for the app API boundary."""

INDICATOR_ROUTES = [
    "GET /api/indicators",
    "GET /api/indicators/{indicator_id}",
]

MARKET_ROUTES = [
    "GET /api/market/{symbol}/features",
    "GET /api/market/{symbol}/candles",
]

__all__ = ["INDICATOR_ROUTES", "MARKET_ROUTES"]
