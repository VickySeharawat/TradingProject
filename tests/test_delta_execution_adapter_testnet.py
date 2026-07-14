from __future__ import annotations

import hashlib
import hmac
import json

import pytest

from trading_ai.execution_engine.delta_client import DeltaApiError, DeltaClientConfig, DeltaRestClient
from trading_ai.execution_engine.delta_execution_adapter import DeltaExecutionAdapter
from trading_ai.execution_engine.delta_order_reconciler import DeltaOrderReconciler, DeltaReconciliationLoop, ReconciliationReportStore
from trading_ai.execution_engine.order_intent import OrderIntent, OrderIntentStore, build_exit_order_intent, build_order_intent, make_client_order_id
from trading_ai.strategy_builder import migrate_profile_to_strategy
from trading_ai.execution_engine.delta_private_stream import DeltaPrivateOrderStream
from trading_ai.execution_engine.execution_alerts import ExecutionAlertStore
from trading_ai.execution_engine.testnet_validation import REQUIRED_TESTNET_CHECKS, TestnetValidationStore


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, body))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def client(transport, *, environment="testnet", testnet_validation=None):
    return DeltaRestClient(
        DeltaClientConfig(api_key="key", api_secret="secret", base_url="https://testnet.invalid", environment=environment),
        transport=transport,
        clock=lambda: 1_700_000_000,
        testnet_validation=testnet_validation,
    )


def intent(size=2):
    return OrderIntent(
        client_order_id=make_client_order_id("strategy", "BTCUSD", "signal-1", "buy"),
        strategy_id="strategy",
        signal_id="signal-1",
        symbol="BTCUSD",
        product_id=27,
        side="buy",
        size=size,
    )


def test_delta_client_signs_canonical_order_request() -> None:
    transport = FakeTransport([{"result": {"id": 10, "state": "open"}}])
    api = client(transport)

    api.place_order({"side": "buy", "size": 1})

    method, url, headers, body = transport.calls[0]
    message = method + "1700000000" + "/v2/orders" + body
    expected = hmac.new(b"secret", message.encode(), hashlib.sha256).hexdigest()
    assert headers["signature"] == expected
    assert url == "https://testnet.invalid/v2/orders"


def test_delta_client_rejects_success_false_payloads() -> None:
    api = client(FakeTransport([{"success": False, "error": "invalid_signature"}]))

    with pytest.raises(DeltaApiError, match="invalid_signature"):
        api.get_positions()


def test_adapter_persists_before_send_and_prevents_duplicate_after_restart(tmp_path) -> None:
    transport = FakeTransport([{"result": {"id": 10, "state": "open", "unfilled_size": 2}}])
    store = OrderIntentStore(str(tmp_path / "intents.jsonl"))
    first = DeltaExecutionAdapter(client(transport), store).submit(intent())
    restarted = DeltaExecutionAdapter(client(transport), OrderIntentStore(str(tmp_path / "intents.jsonl"))).submit(intent())

    assert first.status == "open"
    assert restarted.exchange_order_id == "10"
    assert len(transport.calls) == 1


def test_adapter_records_network_failure_and_exchange_rejection(tmp_path) -> None:
    store = OrderIntentStore(str(tmp_path / "intents.jsonl"))
    failed = DeltaExecutionAdapter(client(FakeTransport([OSError("offline")])), store).submit(intent())
    rejected = DeltaExecutionAdapter(
        client(FakeTransport([{"result": {"state": "rejected", "reason": "insufficient_margin"}}])),
        store,
    ).submit(failed)

    assert failed.status == "send_failed"
    assert failed.error == "offline"
    assert rejected.status == "rejected"
    assert rejected.error == "insufficient_margin"


def test_reconciler_tracks_partial_fill_then_fill(tmp_path) -> None:
    store = OrderIntentStore(str(tmp_path / "intents.jsonl"))
    placed_transport = FakeTransport([{"result": {"id": 10, "state": "open", "unfilled_size": 2}}])
    DeltaExecutionAdapter(client(placed_transport), store).submit(intent())
    reconcile_transport = FakeTransport([
        {"result": {"id": 10, "state": "partially_filled", "unfilled_size": 1}},
        {"result": {"id": 10, "state": "filled", "unfilled_size": 0}},
    ])
    reconciler = DeltaOrderReconciler(client(reconcile_transport), store)

    partial = reconciler.reconcile()
    filled = reconciler.reconcile()

    assert partial["updated"][0]["filled_size"] == 1
    assert partial["updated"][0]["status"] == "partially_filled"
    assert filled["updated"][0]["filled_size"] == 2
    assert store.get(intent().client_order_id).status == "filled"


def test_production_client_is_blocked_by_global_switch(monkeypatch) -> None:
    monkeypatch.setenv("LIVE_TRADING_ENABLED", "false")

    with pytest.raises(ValueError, match="LIVE_TRADING_ENABLED"):
        client(FakeTransport([]), environment="production")


def test_cancel_and_private_stream_updates_are_durable(tmp_path) -> None:
    store = OrderIntentStore(str(tmp_path / "intents.jsonl"))
    transport = FakeTransport([
        {"result": {"id": 10, "state": "open", "unfilled_size": 2}},
        {"result": {"id": 10, "state": "cancelled"}},
    ])
    adapter = DeltaExecutionAdapter(client(transport), store)
    opened = adapter.submit(intent())
    stream_update = DeltaPrivateOrderStream(store).handle_message(
        {"client_order_id": opened.client_order_id, "id": 10, "state": "partially_filled", "unfilled_size": 1}
    )
    cancelled = adapter.cancel(opened.client_order_id)

    assert stream_update["filled_size"] == 1
    assert cancelled.status == "cancelled"
    assert transport.calls[1][0] == "DELETE"


def test_bracket_order_uses_dedicated_endpoint() -> None:
    transport = FakeTransport([{"result": {"id": 11}}])

    client(transport).place_bracket_order({"product_id": 27, "stop_loss_order": {"stop_price": 99}})

    assert transport.calls[0][1] == "https://testnet.invalid/v2/orders/bracket"


def test_testnet_lifecycle_evidence_is_captured_from_execution_path(tmp_path) -> None:
    validation = TestnetValidationStore(str(tmp_path / "testnet.json"))
    validation.initialize(base_url="https://testnet.invalid", authenticated=True)
    store = OrderIntentStore(str(tmp_path / "intents.jsonl"))

    opened = DeltaExecutionAdapter(
        client(FakeTransport([{"result": {"id": 10, "state": "open", "unfilled_size": 2}}])),
        store,
        testnet_validation=validation,
    ).submit(intent())
    duplicate = DeltaExecutionAdapter(
        client(FakeTransport([])),
        OrderIntentStore(str(tmp_path / "intents.jsonl")),
        testnet_validation=validation,
    ).submit(intent())
    DeltaPrivateOrderStream(store, testnet_validation=validation).handle_message(
        {"client_order_id": opened.client_order_id, "id": 10, "state": "partially_filled", "unfilled_size": 1}
    )
    DeltaExecutionAdapter(
        client(FakeTransport([{"result": {"id": 10, "state": "cancelled"}}])),
        store,
        testnet_validation=validation,
    ).cancel(opened.client_order_id)
    DeltaExecutionAdapter(
        client(FakeTransport([{"result": {"state": "rejected", "reason": "insufficient_margin"}}])),
        store,
        testnet_validation=validation,
    ).submit(OrderIntent(**{**intent(size=1).to_dict(), "client_order_id": "sb1-BTCUSD-b-reject"}))
    DeltaExecutionAdapter(
        client(FakeTransport([OSError("offline")])),
        store,
        testnet_validation=validation,
    ).submit(OrderIntent(**{**intent(size=1).to_dict(), "client_order_id": "sb1-BTCUSD-b-network"}))
    client(FakeTransport([{"result": {"id": 11}}]), testnet_validation=validation).place_bracket_order({"product_id": 27})
    DeltaOrderReconciler(
        client(FakeTransport([
            {"result": []},
            {"result": []},
        ])),
        store,
        testnet_validation=validation,
    ).reconcile_account({})

    report = validation.report()
    assert duplicate.exchange_order_id == "10"
    assert report["passed"] is True
    assert sorted(report["checks"]) == sorted(REQUIRED_TESTNET_CHECKS)


def test_strategy_definition_builds_deterministic_limit_order_intent() -> None:
    definition = migrate_profile_to_strategy("strategy", {
        "name": "Strategy", "market": "crypto", "entry_gate_enabled": True,
        "trend_rules": [{"id": "trend", "timeframe": "1m", "indicator": "vwap", "weight": 100}],
        "entry_execution": {"enabled": True, "mode": "limit_at_liquidity"},
    })

    created = build_order_intent(
        definition,
        signal_id="signal-1",
        symbol="BTCUSD",
        product_id=27,
        direction="bullish",
        size=2,
        planned_price=100.5,
    )

    assert created.order_type == "limit_order"
    assert created.limit_price == 100.5
    assert created.side == "buy"
    assert created.client_order_id == build_order_intent(definition, signal_id="signal-1", symbol="BTCUSD", product_id=27, direction="bullish", size=2, planned_price=100.5).client_order_id


def test_exit_order_intent_is_reduce_only_and_opposes_open_direction() -> None:
    definition = {"id": "strategy", "exit_action": {"mode": "limit_at_liquidity"}}

    created = build_exit_order_intent(
        definition,
        signal_id="exit-1",
        symbol="BTCUSD",
        product_id=27,
        open_direction="bullish",
        size=2,
        planned_price=101.5,
    )

    assert created.side == "sell"
    assert created.order_type == "limit_order"
    assert created.limit_price == 101.5
    assert created.reduce_only is True
    assert build_exit_order_intent(
        {"id": "strategy"},
        signal_id="exit-2",
        symbol="BTCUSD",
        product_id=27,
        open_direction="bearish",
        size=1,
    ).side == "buy"


def test_adapter_sends_reduce_only_exit_payload(tmp_path) -> None:
    transport = FakeTransport([{"result": {"id": 20, "state": "open", "unfilled_size": 0}}])
    exit_intent = build_exit_order_intent(
        {"id": "strategy"},
        signal_id="exit-1",
        symbol="BTCUSD",
        product_id=27,
        open_direction="bullish",
        size=2,
    )

    DeltaExecutionAdapter(client(transport), OrderIntentStore(str(tmp_path / "intents.jsonl"))).submit(exit_intent)

    payload = json.loads(transport.calls[0][3])
    assert payload["side"] == "sell"
    assert payload["reduce_only"] is True


def test_execution_failures_emit_sanitized_operational_alerts(tmp_path) -> None:
    alerts = ExecutionAlertStore(str(tmp_path / "alerts.jsonl"))
    adapter = DeltaExecutionAdapter(
        client(FakeTransport([OSError("offline")])),
        OrderIntentStore(str(tmp_path / "intents.jsonl")),
        alerts=alerts,
    )

    adapter.submit(intent())

    rows = alerts.read_all()
    assert rows[0]["category"] == "order_send_failed"
    assert rows[0]["context"] == {"client_order_id": intent().client_order_id}


def test_account_reconciliation_detects_unknown_orders_and_position_drift(tmp_path) -> None:
    report_store = ReconciliationReportStore(str(tmp_path / "reconciliation.json"))
    alerts = ExecutionAlertStore(str(tmp_path / "alerts.jsonl"))
    transport = FakeTransport([
        {"result": [{"client_order_id": "manual-order", "state": "open"}]},
        {"result": [{"product_symbol": "BTCUSD", "size": 2}]},
    ])
    reconciler = DeltaOrderReconciler(
        client(transport),
        OrderIntentStore(str(tmp_path / "intents.jsonl")),
        report_store=report_store,
        alerts=alerts,
    )

    report = reconciler.reconcile_account({"BTCUSD": 1})

    assert report["clean"] is False
    assert report["unknown_exchange_orders"] == ["manual-order"]
    assert report["position_mismatches"] == [{"symbol": "BTCUSD", "expected": 1, "actual": 2}]
    assert report_store.load()["clean"] is False
    assert alerts.read_all()[0]["category"] == "reconciliation_failed"


def test_account_reconciliation_is_clean_only_for_exact_restart_state(tmp_path) -> None:
    store = OrderIntentStore(str(tmp_path / "intents.jsonl"))
    opened = store.transition(intent(), "open", exchange_order_id="10")
    transport = FakeTransport([
        {"result": [{"client_order_id": opened.client_order_id, "id": "10", "state": "open"}]},
        {"result": [{"product_symbol": "BTCUSD", "size": 2}]},
    ])

    report = DeltaOrderReconciler(client(transport), store).reconcile_account({"BTCUSD": 2})

    assert report["clean"] is True
    assert report["unknown_exchange_orders"] == []
    assert report["missing_exchange_orders"] == []


def test_reconciliation_loop_runs_account_checks_and_tracks_status(tmp_path) -> None:
    store = OrderIntentStore(str(tmp_path / "intents.jsonl"))
    opened = store.transition(intent(), "open", exchange_order_id="10")
    transport = FakeTransport([
        {"result": [{"client_order_id": opened.client_order_id, "id": "10", "state": "open"}]},
        {"result": [{"product_symbol": "BTCUSD", "size": 2}]},
    ])
    loop = DeltaReconciliationLoop(
        DeltaOrderReconciler(client(transport), store),
        expected_positions_provider=lambda: {"BTCUSD": 2},
        interval_seconds=1,
    )

    report = loop.run_once()

    assert report["clean"] is True
    assert loop.status()["iterations"] == 1
    assert loop.status()["last_report"]["clean"] is True


def test_reconciliation_loop_repeats_until_stopped() -> None:
    reports = []

    class FakeReconciler:
        def reconcile_account(self, expected_positions):
            reports.append(expected_positions)
            return {"clean": True, "count": len(reports)}

    loop = DeltaReconciliationLoop(
        FakeReconciler(),
        expected_positions_provider=lambda: {"BTCUSD": 2},
        interval_seconds=0.01,
    )

    loop.start()
    loop._stopped.wait(0.04)
    status = loop.stop()

    assert status["active"] is False
    assert status["iterations"] >= 1
    assert reports[0] == {"BTCUSD": 2}


def test_reconciliation_loop_requires_positive_interval() -> None:
    with pytest.raises(ValueError, match="interval_seconds"):
        DeltaReconciliationLoop(object(), interval_seconds=0)
