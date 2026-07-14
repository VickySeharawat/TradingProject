from __future__ import annotations

from typing import Any, Callable

from trading_ai.app_api.routes_backtest import VALIDATION_ROUTES
from trading_ai.app_api.routes_live_guard import DEPLOYMENT_ROUTES
from trading_ai.app_api.routes_market import INDICATOR_ROUTES, MARKET_ROUTES
from trading_ai.app_api.routes_strategy import PREVIEW_ROUTES, STRATEGY_ROUTES
from trading_ai.strategy_builder.fastapi_gateway import FASTAPI_ROUTE_SPEC, create_strategy_builder_app


def create_app(manager_factory: Callable[[], Any] | None = None):
    """Create the Trading Agent API app.

    The Strategy Builder gateway remains the canonical implementation while
    routes are split gradually into app_api modules.
    """

    return create_strategy_builder_app(manager_factory)


__all__ = [
    "DEPLOYMENT_ROUTES",
    "FASTAPI_ROUTE_SPEC",
    "INDICATOR_ROUTES",
    "MARKET_ROUTES",
    "PREVIEW_ROUTES",
    "STRATEGY_ROUTES",
    "VALIDATION_ROUTES",
    "create_app",
    "create_strategy_builder_app",
]
