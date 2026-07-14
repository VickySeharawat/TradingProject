from __future__ import annotations

import asyncio
import json
from typing import Any, Callable

try:
    from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
    from fastapi.responses import StreamingResponse
except ModuleNotFoundError:  # pragma: no cover - exercised only in minimal installs
    FastAPI = Request = WebSocket = WebSocketDisconnect = StreamingResponse = None  # type: ignore[assignment]

from trading_ai.app_api.routes_backtest import VALIDATION_ROUTES
from trading_ai.app_api.routes_live_guard import DEPLOYMENT_ROUTES
from trading_ai.app_api.routes_market import INDICATOR_ROUTES, MARKET_ROUTES
from trading_ai.app_api.routes_strategy import PREVIEW_ROUTES, STRATEGY_ROUTES
from trading_ai.strategy_builder.preview_stream import preview_stream_payload


FASTAPI_ROUTE_SPEC = {
    "strategies": STRATEGY_ROUTES,
    "preview": PREVIEW_ROUTES,
    "indicators": INDICATOR_ROUTES,
    "market": MARKET_ROUTES,
    "validation": VALIDATION_ROUTES,
    "deployment": DEPLOYMENT_ROUTES,
}


def _strategy_update_body(
    payload: dict[str, Any],
    *,
    strategy_id: str | None = None,
    default_activate: bool = False,
) -> dict[str, Any]:
    if "strategy" in payload:
        strategy = dict(payload.get("strategy") or {})
    else:
        strategy = {key: value for key, value in payload.items() if key != "activate"}
    if strategy_id is not None:
        strategy["id"] = strategy_id
    return {"strategy": strategy, "activate": bool(payload.get("activate", default_activate))}


def create_strategy_builder_app(manager_factory: Callable[[], Any] | None = None):
    if FastAPI is None:
        raise RuntimeError("FastAPI gateway requires installing project dependencies: fastapi and uvicorn.")

    if manager_factory is None:
        from trading_ai.delta_stream_service import DeltaStreamManager

        manager_factory = DeltaStreamManager
    manager = manager_factory()
    app = FastAPI(title="Delta Strategy Builder Gateway", version="0.1.0")
    app.state.manager = manager

    @app.get("/api/strategies")
    def list_strategies():
        return manager.list_strategy_builders()

    @app.post("/api/strategies")
    def create_strategy(payload: dict[str, Any]):
        return manager.update_strategy_builder(_strategy_update_body(payload, default_activate=False))

    @app.get("/api/strategies/{strategy_id}")
    def get_strategy(strategy_id: str):
        for row in manager.list_strategy_builders().get("strategies", []):
            if str(row.get("id")) == strategy_id:
                return row
        active = manager.get_strategy_builder()
        return active if str(active.get("id")) == strategy_id else {"error": "not_found", "strategy_id": strategy_id}

    @app.put("/api/strategies/{strategy_id}")
    def update_strategy(strategy_id: str, payload: dict[str, Any]):
        return manager.update_strategy_builder(_strategy_update_body(payload, strategy_id=strategy_id, default_activate=False))

    @app.post("/api/strategies/{strategy_id}/clone")
    def clone_strategy(strategy_id: str, payload: dict[str, Any]):
        return manager.clone_strategy_builder({"source_id": strategy_id, **payload})

    @app.post("/api/strategies/{strategy_id}/archive")
    def archive_strategy(strategy_id: str):
        return manager.archive_strategy_builder({"strategy_id": strategy_id})

    @app.post("/api/strategies/{strategy_id}/activate")
    def activate_strategy(strategy_id: str):
        strategy = get_strategy(strategy_id)
        return manager.update_strategy_builder({"strategy": strategy, "activate": True})

    @app.get("/api/strategy-templates")
    def strategy_templates():
        return manager.get_strategy_builder_templates()

    @app.post("/api/strategy-templates/apply")
    def apply_strategy_template(payload: dict[str, Any]):
        return manager.apply_strategy_builder_template(payload)

    @app.post("/api/strategies/{strategy_id}/preview")
    def preview_strategy(strategy_id: str, payload: dict[str, Any] | None = None):
        return manager.preview_strategy_builder({"strategy": get_strategy(strategy_id), **(payload or {})})

    @app.get("/api/strategies/{strategy_id}/preview/live")
    def preview_strategy_live(strategy_id: str, symbol: str = "BTCUSD"):
        return manager.preview_strategy_builder({"strategy": get_strategy(strategy_id), "symbol": symbol})

    @app.get("/api/strategies/{strategy_id}/preview/events")
    async def preview_strategy_events(request: Request, strategy_id: str, symbol: str = "BTCUSD"):
        async def stream():
            while not await request.is_disconnected():
                strategy = get_strategy(strategy_id)
                preview = manager.preview_strategy_builder({"strategy": strategy, "symbol": symbol})
                payload = preview_stream_payload(
                    preview,
                    strategy_id=str(strategy.get("id") or strategy_id),
                    symbol=symbol,
                    source="strategy_builder_preview_sse",
                )
                yield "event: preview\ndata: " + json.dumps(payload) + "\n\n"
                await asyncio.sleep(5)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @app.websocket("/ws/strategies/{strategy_id}/preview")
    async def preview_strategy_ws(websocket: WebSocket, strategy_id: str, symbol: str = "BTCUSD"):
        await websocket.accept()
        try:
            while True:
                strategy = get_strategy(strategy_id)
                preview = manager.preview_strategy_builder({"strategy": strategy, "symbol": symbol})
                payload = preview_stream_payload(
                    preview,
                    strategy_id=str(strategy.get("id") or strategy_id),
                    symbol=symbol,
                    source="strategy_builder_preview_ws",
                )
                await websocket.send_json(payload)
                await asyncio.sleep(5)
        except WebSocketDisconnect:
            return

    @app.get("/api/indicators")
    def indicators():
        return manager.get_strategy_builder_indicators()

    @app.get("/api/indicators/{indicator_id}")
    def indicator_detail(indicator_id: str):
        rows = manager.get_strategy_builder_indicators().get("indicators", [])
        return next((row for row in rows if str(row.get("id")) == indicator_id), {"error": "not_found", "indicator_id": indicator_id})

    @app.get("/api/market/{symbol}/features")
    def market_features(symbol: str):
        if hasattr(manager, "market_features"):
            return manager.market_features(symbol)
        intelligence_provider = getattr(manager, "_cached_dashboard_intelligence", None)
        intelligence = intelligence_provider() if callable(intelligence_provider) else {}
        row = intelligence.get(symbol, {}) if isinstance(intelligence, dict) else {}
        return {
            "symbol": symbol,
            "captured_at": row.get("captured_at"),
            "features": row.get("features") or {},
            "advisory_signals": row.get("advisory_signals") or [],
        }

    @app.get("/api/market/{symbol}/candles")
    def market_candles(symbol: str, tf: str = "1m", limit: int = 200):
        if hasattr(manager, "market_candles"):
            return manager.market_candles(symbol, tf=tf, limit=limit)
        candle_file = getattr(manager, "candle_file", "")
        rows = []
        if candle_file:
            from trading_ai.crypto_candle_capture import JsonlCryptoCandleStore

            candles = JsonlCryptoCandleStore(candle_file).read_symbol(symbol)
            candles.sort(key=lambda candle: candle.interval_start)
            rows = [candle.to_dict() for candle in candles[-max(1, min(limit, 2000)):]]
        return {"symbol": symbol, "timeframe": tf, "limit": limit, "candles": rows}

    @app.post("/api/strategies/{strategy_id}/backtest")
    def backtest_strategy(strategy_id: str, payload: dict[str, Any] | None = None):
        return manager.backtest_strategy_builder({"strategy": get_strategy(strategy_id), **(payload or {})})

    @app.post("/api/strategies/{strategy_id}/walk-forward")
    def walk_forward_strategy(strategy_id: str, payload: dict[str, Any] | None = None):
        return manager.walk_forward_strategy_builder({"strategy": get_strategy(strategy_id), **(payload or {})})

    @app.post("/api/strategies/{strategy_id}/replay")
    def replay_strategy(strategy_id: str, payload: dict[str, Any] | None = None):
        return manager.strategy_builder_service.replay({"strategy": get_strategy(strategy_id), **(payload or {})})

    @app.post("/api/strategies/{strategy_id}/compare")
    def compare_strategy(strategy_id: str, payload: dict[str, Any] | None = None):
        return manager.strategy_builder_service.compare({"strategy": get_strategy(strategy_id), **(payload or {})})

    @app.get("/api/strategies/{strategy_id}/validation-report")
    def validation_report(_strategy_id: str):
        return manager.get_strategy_validation_report()

    @app.get("/api/strategies/{strategy_id}/paper")
    def paper_status(_strategy_id: str):
        return manager.strategy_paper_status()

    @app.post("/api/strategies/{strategy_id}/paper/start")
    def paper_start(_strategy_id: str):
        return manager.start_strategy_paper_runner({})

    @app.post("/api/strategies/{strategy_id}/paper/stop")
    def paper_stop(_strategy_id: str):
        return manager.stop_strategy_paper_runner({})

    @app.get("/api/strategies/{strategy_id}/testnet")
    def testnet_status(_strategy_id: str):
        return manager.strategy_testnet_status()

    @app.post("/api/strategies/{strategy_id}/testnet/init")
    def testnet_init(_strategy_id: str, payload: dict[str, Any]):
        return manager.initialize_strategy_testnet(payload)

    @app.post("/api/strategies/{strategy_id}/testnet/start")
    def testnet_start(_strategy_id: str, payload: dict[str, Any] | None = None):
        body = {"base_url": "https://testnet.delta.exchange", **(payload or {}), "authenticated": False}
        return manager.initialize_strategy_testnet(body)

    @app.post("/api/live-guard/kill-switch")
    def kill_switch(payload: dict[str, Any]):
        return manager.update_live_kill_switch(payload)

    @app.post("/api/live-guard/operator-approval")
    def operator_approval(payload: dict[str, Any]):
        return manager.update_operator_approval(payload)

    @app.post("/api/live-guard/heartbeat")
    def live_guard_heartbeat():
        return manager.run_live_guard_heartbeat()

    return app
