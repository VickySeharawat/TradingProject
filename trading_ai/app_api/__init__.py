"""Application API boundary for Trading Agent HTTP/WebSocket gateways."""

from trading_ai.app_api.routes_backtest import VALIDATION_ROUTES
from trading_ai.app_api.routes_live_guard import DEPLOYMENT_ROUTES
from trading_ai.app_api.routes_market import INDICATOR_ROUTES, MARKET_ROUTES
from trading_ai.app_api.routes_strategy import PREVIEW_ROUTES, STRATEGY_ROUTES

FASTAPI_ROUTE_SPEC = {
    "strategies": STRATEGY_ROUTES,
    "preview": PREVIEW_ROUTES,
    "indicators": INDICATOR_ROUTES,
    "market": MARKET_ROUTES,
    "validation": VALIDATION_ROUTES,
    "deployment": DEPLOYMENT_ROUTES,
}

__all__ = [
    "DEPLOYMENT_ROUTES",
    "FASTAPI_ROUTE_SPEC",
    "INDICATOR_ROUTES",
    "MARKET_ROUTES",
    "PREVIEW_ROUTES",
    "STRATEGY_ROUTES",
    "VALIDATION_ROUTES",
]
