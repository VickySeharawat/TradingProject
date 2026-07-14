from __future__ import annotations

import asyncio
import json
import pytest
from importlib.util import find_spec

from trading_ai.strategy_builder.fastapi_gateway import FASTAPI_ROUTE_SPEC, create_strategy_builder_app
from trading_ai.app_api.routes_backtest import VALIDATION_ROUTES
from trading_ai.app_api.routes_live_guard import DEPLOYMENT_ROUTES
from trading_ai.app_api.routes_market import INDICATOR_ROUTES, MARKET_ROUTES
from trading_ai.app_api.routes_strategy import PREVIEW_ROUTES, STRATEGY_ROUTES
from trading_ai.app_api.server import FASTAPI_ROUTE_SPEC as APP_API_ROUTE_SPEC
from trading_ai.app_api.server import create_app


def test_fastapi_gateway_declares_revamp_route_contract() -> None:
    routes = {route for group in FASTAPI_ROUTE_SPEC.values() for route in group}

    assert "GET /api/strategies" in routes
    assert "GET /api/strategy-templates" in routes
    assert "POST /api/strategy-templates/apply" in routes
    assert "POST /api/strategies/{strategy_id}/backtest" in routes
    assert "POST /api/strategies/{strategy_id}/walk-forward" in routes
    assert "SSE /api/strategies/{strategy_id}/preview/events" in routes
    assert "WS /ws/strategies/{strategy_id}/preview" in routes
    assert "GET /api/market/{symbol}/features" in routes
    assert "GET /api/market/{symbol}/candles" in routes
    assert "GET /api/indicators/{indicator_id}" in routes
    assert "POST /api/strategies/{strategy_id}/paper/start" in routes
    assert "POST /api/strategies/{strategy_id}/testnet/start" in routes
    assert "POST /api/strategies/{strategy_id}/testnet/init" in routes
    assert "POST /api/live-guard/heartbeat" in routes


def test_app_api_server_exports_strategy_builder_gateway_contract() -> None:
    assert APP_API_ROUTE_SPEC is FASTAPI_ROUTE_SPEC


def test_fastapi_route_contract_is_split_across_app_api_modules() -> None:
    assert FASTAPI_ROUTE_SPEC == {
        "strategies": STRATEGY_ROUTES,
        "preview": PREVIEW_ROUTES,
        "indicators": INDICATOR_ROUTES,
        "market": MARKET_ROUTES,
        "validation": VALIDATION_ROUTES,
        "deployment": DEPLOYMENT_ROUTES,
    }


def test_fastapi_gateway_reports_missing_dependency_cleanly() -> None:
    if find_spec("fastapi") is not None:
        pytest.skip("FastAPI is installed in this environment.")
    with pytest.raises(RuntimeError, match="FastAPI gateway requires"):
        create_strategy_builder_app(lambda: object())


def test_fastapi_gateway_registers_runtime_routes_when_dependency_is_available() -> None:
    if find_spec("fastapi") is None:
        pytest.skip("FastAPI is not installed in this environment.")

    class FakeManager:
        strategy_builder_service = object()

        def list_strategy_builders(self):
            return {"strategies": [{"id": "s1", "market": "crypto"}]}

        def get_strategy_builder(self):
            return {"id": "s1", "market": "crypto"}

        def get_strategy_builder_indicators(self):
            return {"indicators": [{"id": "ema_9_21", "label": "EMA 9 / 21"}]}

        def market_features(self, symbol):
            return {"symbol": symbol, "features": {"spread_pct": 0.1}}

        def market_candles(self, symbol, tf="1m", limit=200):
            return {"symbol": symbol, "timeframe": tf, "limit": limit, "candles": [{"close": 100}]}

        def walk_forward_strategy_builder(self, body):
            return {"walk_forward": body}

        def initialize_strategy_testnet(self, body):
            return {"testnet": body}

    app = create_strategy_builder_app(FakeManager)
    paths = {getattr(route, "path", "") for route in app.routes}

    assert "/api/strategies" in paths
    assert "/api/strategy-templates" in paths
    assert "/api/strategy-templates/apply" in paths
    assert "/api/strategies/{strategy_id}/preview" in paths
    assert "/api/strategies/{strategy_id}/preview/events" in paths
    assert "/ws/strategies/{strategy_id}/preview" in paths
    assert "/api/market/{symbol}/features" in paths
    assert "/api/market/{symbol}/candles" in paths
    assert "/api/strategies/{strategy_id}/walk-forward" in paths
    assert "/api/indicators/{indicator_id}" in paths
    assert "/api/strategies/{strategy_id}/paper/start" in paths
    assert "/api/strategies/{strategy_id}/testnet/start" in paths
    assert "/api/live-guard/heartbeat" in paths


def test_app_api_create_app_uses_strategy_builder_gateway() -> None:
    if find_spec("fastapi") is None:
        pytest.skip("FastAPI is not installed in this environment.")

    class FakeManager:
        def list_strategy_builders(self):
            return {"strategies": [{"id": "s1"}]}

        def get_strategy_builder(self):
            return {"id": "s1"}

        def get_strategy_builder_indicators(self):
            return {"indicators": []}

        def walk_forward_strategy_builder(self, body):
            return {"walk_forward": body}

        def initialize_strategy_testnet(self, body):
            return {"testnet": body}

    app = create_app(FakeManager)
    paths = {getattr(route, "path", "") for route in app.routes}

    assert app.title == "Delta Strategy Builder Gateway"
    assert "/api/strategies" in paths
    assert "/api/strategy-templates" in paths
    assert "/api/strategies/{strategy_id}/walk-forward" in paths
    assert "/api/strategies/{strategy_id}/testnet/start" in paths
    assert "/api/live-guard/heartbeat" in paths


def test_fastapi_gateway_serves_market_and_indicator_inspection_routes() -> None:
    if find_spec("fastapi") is None:
        pytest.skip("FastAPI is not installed in this environment.")

    class FakeManager:
        def get_strategy_builder_indicators(self):
            return {"indicators": [{"id": "ema_9_21", "label": "EMA 9 / 21"}]}

        def market_features(self, symbol):
            return {"symbol": symbol, "features": {"spread_pct": 0.1}}

        def market_candles(self, symbol, tf="1m", limit=200):
            return {"symbol": symbol, "timeframe": tf, "limit": limit, "candles": [{"close": 100}]}

    app = create_strategy_builder_app(FakeManager)
    endpoints = {getattr(route, "path", ""): route.endpoint for route in app.routes}

    assert endpoints["/api/indicators/{indicator_id}"]("ema_9_21")["label"] == "EMA 9 / 21"
    assert endpoints["/api/market/{symbol}/features"]("BTCUSD")["features"]["spread_pct"] == 0.1
    candles = endpoints["/api/market/{symbol}/candles"]("BTCUSD", tf="5m", limit=1)
    assert candles["timeframe"] == "5m"
    assert candles["candles"] == [{"close": 100}]


def test_fastapi_gateway_serves_strategy_template_routes() -> None:
    if find_spec("fastapi") is None:
        pytest.skip("FastAPI is not installed in this environment.")

    class FakeManager:
        def get_strategy_builder_templates(self):
            return {"templates": [{"id": "trend_pullback"}]}

        def apply_strategy_builder_template(self, body):
            return {"templated": body}

    app = create_strategy_builder_app(FakeManager)
    endpoints = {getattr(route, "path", ""): route.endpoint for route in app.routes}

    assert endpoints["/api/strategy-templates"]() == {"templates": [{"id": "trend_pullback"}]}
    assert endpoints["/api/strategy-templates/apply"]({"template_id": "trend_pullback"}) == {
        "templated": {"template_id": "trend_pullback"}
    }


def test_fastapi_gateway_serves_walk_forward_route() -> None:
    if find_spec("fastapi") is None:
        pytest.skip("FastAPI is not installed in this environment.")

    class FakeManager:
        def list_strategy_builders(self):
            return {"strategies": [{"id": "s1", "market": "crypto"}]}

        def get_strategy_builder(self):
            return {"id": "s1", "market": "crypto"}

        def walk_forward_strategy_builder(self, body):
            return {"walk_forward": body}

    app = create_strategy_builder_app(FakeManager)
    endpoints = {getattr(route, "path", ""): route.endpoint for route in app.routes}

    response = endpoints["/api/strategies/{strategy_id}/walk-forward"]("s1", {"window_size": 8})

    assert response["walk_forward"]["strategy"]["id"] == "s1"
    assert response["walk_forward"]["window_size"] == 8


def test_fastapi_gateway_serves_safe_testnet_start_route() -> None:
    if find_spec("fastapi") is None:
        pytest.skip("FastAPI is not installed in this environment.")

    class FakeManager:
        def initialize_strategy_testnet(self, body):
            return {"testnet": body}

    app = create_strategy_builder_app(FakeManager)
    endpoints = {getattr(route, "path", ""): route.endpoint for route in app.routes}

    response = endpoints["/api/strategies/{strategy_id}/testnet/start"]("s1", {"authenticated": True, "base_url": "https://custom.invalid"})

    assert response["testnet"] == {
        "authenticated": False,
        "base_url": "https://custom.invalid",
    }


def test_fastapi_gateway_preview_events_are_read_only_frames() -> None:
    if find_spec("fastapi") is None:
        pytest.skip("FastAPI is not installed in this environment.")

    class FakeRequest:
        async def is_disconnected(self):
            return False

    class FakeManager:
        def list_strategy_builders(self):
            return {"strategies": [{"id": "s1"}]}

        def get_strategy_builder(self):
            return {"id": "s1"}

        def preview_strategy_builder(self, body):
            return {
                "preview": body,
                "decision": "BLOCKED",
                "direction": "bullish",
                "strategy_score": 68,
                "groups": [{"id": "entry", "rules": [{"rule_id": "ema", "passed": False}]}],
            }

    async def first_frame(response):
        if hasattr(response, "__await__"):
            response = await response
        return await anext(response.body_iterator)

    app = create_strategy_builder_app(FakeManager)
    endpoints = {getattr(route, "path", ""): route.endpoint for route in app.routes}

    response = asyncio.run(first_frame(endpoints["/api/strategies/{strategy_id}/preview/events"](FakeRequest(), "s1", "ETHUSD")))
    frame = response.decode("utf-8") if isinstance(response, bytes) else response
    payload = json.loads(frame.split("data: ", 1)[1])

    assert frame.startswith("event: preview\n")
    assert payload["preview"]["strategy"] == {"id": "s1"}
    assert payload["preview"]["symbol"] == "ETHUSD"
    assert payload["strategy_id"] == "s1"
    assert payload["symbol"] == "ETHUSD"
    assert payload["score"] == 68
    assert payload["rules"] == [{"rule_id": "ema", "passed": False}]
    assert payload["stream"] == {
        "source": "strategy_builder_preview_sse",
        "symbol": "ETHUSD",
        "read_only": True,
        "live_execution": "blocked",
    }


def test_fastapi_gateway_preview_websocket_sends_plan_frame() -> None:
    if find_spec("fastapi") is None:
        pytest.skip("FastAPI is not installed in this environment.")

    try:
        from fastapi.testclient import TestClient
    except RuntimeError as exc:
        pytest.skip(str(exc))

    class FakeManager:
        def list_strategy_builders(self):
            return {"strategies": [{"id": "s1"}]}

        def get_strategy_builder(self):
            return {"id": "s1"}

        def preview_strategy_builder(self, body):
            return {
                "decision": "BLOCKED",
                "direction": "bullish",
                "strategy_score": 68,
                "groups": [{"id": "entry", "rules": [{"rule_id": "ema", "passed": False}]}],
            }

    app = create_strategy_builder_app(FakeManager)

    with TestClient(app) as client:
        with client.websocket_connect("/ws/strategies/s1/preview?symbol=ETHUSD") as websocket:
            payload = websocket.receive_json()

    assert payload["strategy_id"] == "s1"
    assert payload["symbol"] == "ETHUSD"
    assert payload["decision"] == "BLOCKED"
    assert payload["score"] == 68
    assert payload["direction"] == "bullish"
    assert payload["rules"] == [{"rule_id": "ema", "passed": False}]
    assert payload["stream"] == {
        "source": "strategy_builder_preview_ws",
        "symbol": "ETHUSD",
        "read_only": True,
        "live_execution": "blocked",
    }


def test_fastapi_gateway_normalizes_strategy_create_update_payloads() -> None:
    if find_spec("fastapi") is None:
        pytest.skip("FastAPI is not installed in this environment.")

    class FakeManager:
        def __init__(self):
            self.saved = []

        def update_strategy_builder(self, body):
            self.saved.append(body)
            return body

    manager = FakeManager()
    app = create_strategy_builder_app(lambda: manager)
    endpoints = {getattr(route, "path", ""): route.endpoint for route in app.routes}

    created = endpoints["/api/strategies"]({"id": "s1", "name": "One", "activate": True})
    updated = endpoints["/api/strategies/{strategy_id}"]("s2", {"strategy": {"id": "old", "name": "Two"}, "activate": True})

    assert created == {"strategy": {"id": "s1", "name": "One"}, "activate": True}
    assert updated == {"strategy": {"id": "s2", "name": "Two"}, "activate": True}
    assert manager.saved == [created, updated]
