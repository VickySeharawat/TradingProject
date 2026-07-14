import json
from io import BytesIO
from types import SimpleNamespace

from trading_ai.strategy_builder.http import (
    handle_strategy_builder_get,
    handle_strategy_builder_post,
)


class _Manager:
    def get_strategy_builder(self):
        return {"id": "active"}

    def list_strategy_builders(self):
        return {"strategies": []}

    def get_strategy_builder_indicators(self):
        return {"indicators": []}

    def get_strategy_builder_schema(self):
        return {"schema_version": "strategy_builder.v2"}

    def get_strategy_validation_report(self):
        return {"validation": "ok"}

    def strategy_paper_status(self):
        return {"paper": "ok"}

    def strategy_testnet_status(self):
        return {"testnet": "ok"}

    def preview_strategy_builder(self, body):
        return {"preview": body}

    def replay_strategy_builder(self, body):
        return {"replay": body}

    def compare_strategy_builder(self, body):
        return {"compare": body}

    def start_strategy_paper_runner(self, body):
        return {"paper_start": body}

    def stop_strategy_paper_runner(self, body):
        return {"paper_stop": body}

    def initialize_strategy_testnet(self, body):
        return {"testnet_init": body}

    def backtest_strategy_builder(self, body):
        return {"backtest": body}

    def walk_forward_strategy_builder(self, body):
        return {"walk_forward": body}

    def update_strategy_builder(self, body):
        return {"updated": body}

    def clone_strategy_builder(self, body):
        return {"cloned": body}

    def archive_strategy_builder(self, body):
        return {"archived": body}

    def migrate_strategy_builder_v2(self, body):
        return {"migrated": body}

    def apply_strategy_builder_template(self, body):
        return {"template": body}


class _Handler:
    def __init__(self, body=None):
        self.server = SimpleNamespace(manager=_Manager())
        self.body = body or {}
        self.writes = []

    def _read_json(self):
        return self.body

    def _write_json(self, status, payload):
        self.writes.append((status, payload))


class _SseStop:
    def wait(self, _seconds):
        return True


class _SseHandler:
    def __init__(self):
        manager = _Manager()
        manager._stopped = _SseStop()
        self.server = SimpleNamespace(manager=manager)
        self.headers = []
        self.responses = []
        self.wfile = BytesIO()

    def send_response(self, status):
        self.responses.append(status)

    def send_header(self, name, value):
        self.headers.append((name, value))

    def _write_cors_headers(self):
        self.headers.append(("Access-Control-Allow-Origin", "*"))

    def end_headers(self):
        self.headers.append(("END", ""))


def test_strategy_builder_get_routes_dispatch_to_manager():
    handler = _Handler()

    handled = handle_strategy_builder_get(
        handler,
        SimpleNamespace(path="/strategy-builder/validation", query=""),
    )

    assert handled is True
    assert handler.writes == [(200, {"validation": "ok"})]


def test_strategy_builder_schema_route_dispatches_to_manager():
    handler = _Handler()

    handled = handle_strategy_builder_get(
        handler,
        SimpleNamespace(path="/strategy-builder/schema", query=""),
    )

    assert handled is True
    assert handler.writes == [(200, {"schema_version": "strategy_builder.v2"})]


def test_strategy_builder_paper_status_route_dispatches_to_manager():
    handler = _Handler()

    handled = handle_strategy_builder_get(
        handler,
        SimpleNamespace(path="/strategy-builder/paper", query=""),
    )

    assert handled is True
    assert handler.writes == [(200, {"paper": "ok"})]


def test_strategy_builder_testnet_status_route_dispatches_to_manager():
    handler = _Handler()

    handled = handle_strategy_builder_get(
        handler,
        SimpleNamespace(path="/strategy-builder/testnet", query=""),
    )

    assert handled is True
    assert handler.writes == [(200, {"testnet": "ok"})]


def test_strategy_builder_preview_events_are_read_only_sse_frames():
    handler = _SseHandler()

    handled = handle_strategy_builder_get(
        handler,
        SimpleNamespace(path="/strategy-builder/events", query="symbol=ETHUSD"),
    )

    assert handled is True
    assert handler.responses == [200]
    assert ("Content-Type", "text/event-stream") in handler.headers
    frame = handler.wfile.getvalue().decode("utf-8")
    assert frame.startswith("event: preview\n")
    payload = json.loads(frame.split("data: ", 1)[1])
    assert payload["preview"] == {"symbol": "ETHUSD"}
    assert payload["stream"] == {
        "source": "strategy_builder_preview_sse",
        "symbol": "ETHUSD",
        "read_only": True,
        "live_execution": "blocked",
    }


def test_strategy_builder_post_routes_dispatch_to_manager():
    handler = _Handler({"strategy": {"id": "active"}})

    handled = handle_strategy_builder_post(handler, "/strategy-builder/replay")

    assert handled is True
    assert handler.writes == [
        (200, {"replay": {"strategy": {"id": "active"}}})
    ]


def test_strategy_builder_compare_route_dispatches_to_manager():
    handler = _Handler({"grid": {"minimum_score": [50]}})

    handled = handle_strategy_builder_post(handler, "/strategy-builder/compare")

    assert handled is True
    assert handler.writes == [
        (200, {"compare": {"grid": {"minimum_score": [50]}}})
    ]


def test_strategy_builder_template_apply_route_dispatches_to_manager():
    handler = _Handler({"template_id": "trend_pullback"})

    handled = handle_strategy_builder_post(
        handler,
        "/strategy-builder/templates/apply",
    )

    assert handled is True
    assert handler.writes == [
        (200, {"template": {"template_id": "trend_pullback"}})
    ]


def test_strategy_builder_walk_forward_route_dispatches_to_manager():
    handler = _Handler({"window_size": 10})

    handled = handle_strategy_builder_post(handler, "/strategy-builder/walk-forward")

    assert handled is True
    assert handler.writes == [(200, {"walk_forward": {"window_size": 10}})]


def test_strategy_builder_paper_control_routes_dispatch_to_manager():
    start_handler = _Handler({"strategy_id": "active"})
    stop_handler = _Handler({"strategy_id": "active"})

    assert handle_strategy_builder_post(start_handler, "/strategy-builder/paper/start") is True
    assert handle_strategy_builder_post(stop_handler, "/strategy-builder/paper/stop") is True
    assert start_handler.writes == [(200, {"paper_start": {"strategy_id": "active"}})]
    assert stop_handler.writes == [(200, {"paper_stop": {"strategy_id": "active"}})]


def test_strategy_builder_testnet_init_route_dispatches_to_manager():
    handler = _Handler({"authenticated": False})

    assert handle_strategy_builder_post(handler, "/strategy-builder/testnet/init") is True
    assert handler.writes == [(200, {"testnet_init": {"authenticated": False}})]


def test_strategy_builder_testnet_start_route_dispatches_to_manager():
    handler = _Handler({"authenticated": True, "base_url": "https://custom.invalid"})

    assert handle_strategy_builder_post(handler, "/strategy-builder/testnet/start") is True
    assert handler.writes == [(200, {"testnet_init": {"authenticated": False, "base_url": "https://custom.invalid"}})]


def test_strategy_builder_unknown_routes_are_ignored():
    handler = _Handler()

    assert handle_strategy_builder_get(
        handler,
        SimpleNamespace(path="/health", query=""),
    ) is False
    assert handle_strategy_builder_post(handler, "/runner/start") is False
    assert handler.writes == []
