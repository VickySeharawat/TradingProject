from __future__ import annotations

import json
from typing import Any

from trading_ai.strategy_builder.preview_stream import preview_stream_payload
from urllib.parse import parse_qs


def handle_strategy_builder_get(handler: Any, parsed: Any) -> bool:
    path = parsed.path
    if path == "/strategy-builder":
        handler._write_json(200, handler.server.manager.get_strategy_builder())
        return True
    if path == "/strategy-builders":
        handler._write_json(200, handler.server.manager.list_strategy_builders())
        return True
    if path == "/strategy-builder/indicators":
        handler._write_json(200, handler.server.manager.get_strategy_builder_indicators())
        return True
    if path == "/strategy-builder/schema":
        handler._write_json(200, handler.server.manager.get_strategy_builder_schema())
        return True
    if path == "/strategy-builder/templates":
        handler._write_json(200, handler.server.manager.get_strategy_builder_templates())
        return True
    if path == "/strategy-builder/validation":
        handler._write_json(200, handler.server.manager.get_strategy_validation_report())
        return True
    if path == "/strategy-builder/paper":
        handler._write_json(200, handler.server.manager.strategy_paper_status())
        return True
    if path == "/strategy-builder/testnet":
        handler._write_json(200, handler.server.manager.strategy_testnet_status())
        return True
    if path == "/strategy-builder/events":
        symbol = str((parse_qs(parsed.query).get("symbol") or ["BTCUSD"])[0] or "BTCUSD")
        write_strategy_builder_events(handler, symbol)
        return True
    return False


def handle_strategy_builder_post(handler: Any, path: str) -> bool:
    routes = {
        "/strategy-builder/preview": "preview_strategy_builder",
        "/strategy-builder/replay": "replay_strategy_builder",
        "/strategy-builder/compare": "compare_strategy_builder",
        "/strategy-builder/backtest": "backtest_strategy_builder",
        "/strategy-builder/walk-forward": "walk_forward_strategy_builder",
        "/strategy-builder": "update_strategy_builder",
        "/strategy-builder/clone": "clone_strategy_builder",
        "/strategy-builder/archive": "archive_strategy_builder",
        "/strategy-builder/migrate-v2": "migrate_strategy_builder_v2",
        "/strategy-builder/templates/apply": "apply_strategy_builder_template",
        "/strategy-builder/paper/start": "start_strategy_paper_runner",
        "/strategy-builder/paper/stop": "stop_strategy_paper_runner",
        "/strategy-builder/testnet/init": "initialize_strategy_testnet",
        "/strategy-builder/testnet/start": "initialize_strategy_testnet",
    }
    action_name = routes.get(path)
    if action_name is None:
        return False
    try:
        body = handler._read_json()
        if path == "/strategy-builder/testnet/start":
            body = {**body, "authenticated": False}
        action = getattr(handler.server.manager, action_name)
        handler._write_json(200, action(body))
    except Exception as exc:
        handler._write_json(400, {"error": str(exc)})
    return True


def write_strategy_builder_events(handler: Any, symbol: str) -> None:
    handler.send_response(200)
    handler.send_header("Content-Type", "text/event-stream")
    handler.send_header("Cache-Control", "no-cache")
    handler.send_header("Connection", "keep-alive")
    handler._write_cors_headers()
    handler.end_headers()
    for _ in range(120):
        try:
            preview = handler.server.manager.preview_strategy_builder({"symbol": symbol})
            payload = preview_stream_payload(
                preview,
                strategy_id=str(preview.get("strategy_id") or "active"),
                symbol=symbol,
                source="strategy_builder_preview_sse",
            )
            frame = f"event: preview\ndata: {json.dumps(payload)}\n\n".encode("utf-8")
            handler.wfile.write(frame)
            handler.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            frame = f"event: error\ndata: {json.dumps({'error': str(exc)})}\n\n".encode("utf-8")
            try:
                handler.wfile.write(frame)
                handler.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                return
        if handler.server.manager._stopped.wait(5):
            return
