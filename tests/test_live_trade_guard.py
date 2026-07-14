from __future__ import annotations

from dataclasses import replace
import json

import pytest

from trading_ai.execution_engine.delta_client import DeltaClientConfig, DeltaRestClient
from trading_ai.execution_engine.delta_execution_adapter import DeltaExecutionAdapter
from trading_ai.execution_engine.live_trade_guard import KillSwitchStore, LiveGuardContext, LiveTradeGuard
from trading_ai.execution_engine.order_intent import OrderIntent, OrderIntentStore, make_client_order_id
from trading_ai.execution_engine.delta_product_catalog import DeltaProductCatalog, DeltaProductCatalogStore


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, method, url, headers, body):
        self.calls.append((method, url, headers, body))
        return self.responses.pop(0)


def intent():
    return OrderIntent(
        client_order_id=make_client_order_id("strategy", "BTCUSD", "signal-1", "buy"),
        strategy_id="strategy",
        signal_id="signal-1",
        symbol="BTCUSD",
        product_id=27,
        side="buy",
        size=2,
    )


def catalog():
    return DeltaProductCatalog.from_response({"result": [{
        "id": 27,
        "symbol": "BTCUSD",
        "state": "live",
        "tick_size": "0.5",
        "contract_value": "0.001",
        "minimum_order_size": 1,
        "maximum_order_size": 10,
        "contract_type": "perpetual_futures",
        "settling_asset": {"symbol": "INR"},
    }]})


def healthy_context() -> LiveGuardContext:
    return LiveGuardContext(
        strategy_status="live_enabled",
        auto_trade_enabled=True,
        api_trade_permission=True,
        api_withdrawal_permission=False,
        ip_whitelisted=True,
        promotion_passed=True,
        websocket_healthy=True,
        rest_healthy=True,
        reconciliation_clean=True,
        data_fresh=True,
        daily_loss=0,
        max_daily_loss=1000,
        open_risk=100,
        max_open_risk=500,
        margin_usage_pct=20,
        max_margin_usage_pct=50,
        leverage=2,
        max_leverage=3,
    )



def test_kill_switch_defaults_to_engaged_when_state_is_missing_or_corrupt(tmp_path) -> None:
    state_path = tmp_path / "kill.json"
    kill = KillSwitchStore(str(state_path))

    assert kill.engaged() is True

    state_path.write_text("{not-json", encoding="utf-8")
    assert kill.engaged() is True

    kill.set(False, reason="operator_verified")
    assert kill.engaged() is False

def test_guard_fails_closed_and_lists_every_blocker(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("LIVE_TRADING_ENABLED", "false")
    kill = KillSwitchStore(str(tmp_path / "kill.json"))
    kill.set(True)
    guard = LiveTradeGuard(lambda: replace(healthy_context(), data_fresh=False), kill)

    result = guard.evaluate()

    assert result["allowed"] is False
    assert {"global_live_switch", "data_fresh", "kill_switch_off"}.issubset(result["failed_checks"])


def test_production_adapter_requires_guard_even_with_global_switch(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("LIVE_TRADING_ENABLED", "true")
    client = DeltaRestClient(
        DeltaClientConfig(api_key="key", api_secret="secret", base_url="https://production.invalid", environment="production"),
        transport=FakeTransport([{"result": {"id": 1, "state": "open"}}]),
    )
    adapter = DeltaExecutionAdapter(client, OrderIntentStore(str(tmp_path / "intents.jsonl")))

    with pytest.raises(PermissionError, match="live trade guard"):
        adapter.submit(intent())


def test_healthy_guard_allows_production_submission(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("LIVE_TRADING_ENABLED", "true")
    kill = KillSwitchStore(str(tmp_path / "kill.json"))
    kill.set(False)
    guard = LiveTradeGuard(healthy_context, kill)
    transport = FakeTransport([{"result": {"id": 1, "state": "open", "unfilled_size": 2}}])
    client = DeltaRestClient(
        DeltaClientConfig(api_key="key", api_secret="secret", base_url="https://production.invalid", environment="production"),
        transport=transport,
    )

    submitted = DeltaExecutionAdapter(client, OrderIntentStore(str(tmp_path / "intents.jsonl")), live_guard=guard, product_catalog=catalog(), risk_evaluator=lambda _: {"allowed": True}).submit(intent())

    assert submitted.status == "open"
    assert len(transport.calls) == 1


def test_emergency_stop_engages_kill_switch_and_cancels_open_orders(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("LIVE_TRADING_ENABLED", "true")
    kill = KillSwitchStore(str(tmp_path / "kill.json"))
    kill.set(False)
    guard = LiveTradeGuard(healthy_context, kill)
    transport = FakeTransport([
        {"result": {"id": 1, "state": "open", "unfilled_size": 2}},
        {"result": {"id": 1, "state": "cancelled"}},
    ])
    client = DeltaRestClient(
        DeltaClientConfig(api_key="key", api_secret="secret", base_url="https://production.invalid", environment="production"),
        transport=transport,
    )
    adapter = DeltaExecutionAdapter(client, OrderIntentStore(str(tmp_path / "intents.jsonl")), live_guard=guard, product_catalog=catalog(), risk_evaluator=lambda _: {"allowed": True})
    adapter.submit(intent())

    stopped = guard.emergency_stop(adapter)

    assert stopped["cancelled"] == [intent().client_order_id]
    assert kill.engaged() is True
    assert guard.evaluate()["allowed"] is False


def test_production_adapter_blocks_order_specific_risk_before_transport(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("LIVE_TRADING_ENABLED", "true")
    kill = KillSwitchStore(str(tmp_path / "kill.json"))
    kill.set(False)
    transport = FakeTransport([{"result": {"id": 1}}])
    client = DeltaRestClient(
        DeltaClientConfig(api_key="key", api_secret="secret", base_url="https://production.invalid", environment="production"),
        transport=transport,
    )
    adapter = DeltaExecutionAdapter(
        client,
        OrderIntentStore(str(tmp_path / "intents.jsonl")),
        live_guard=LiveTradeGuard(healthy_context, kill),
        product_catalog=catalog(),
        risk_evaluator=lambda _: {"allowed": False, "failed_checks": ["margin_usage"]},
    )

    with pytest.raises(PermissionError, match="margin_usage"):
        adapter.submit(intent())
    assert transport.calls == []


def test_product_catalog_blocks_symbol_mismatch_and_unsafe_size() -> None:
    product = catalog().require_tradable(27, "BTCUSD", 2)

    assert product.settlement_asset == "INR"
    with pytest.raises(ValueError, match="mismatch"):
        catalog().require_tradable(27, "ETHUSD", 2)
    with pytest.raises(ValueError, match="maximum"):
        catalog().require_tradable(27, "BTCUSD", 11)
    with pytest.raises(ValueError, match="tick size"):
        catalog().validate_price(product, 100.25)


def test_product_catalog_store_persists_contract_metadata(tmp_path) -> None:
    store = DeltaProductCatalogStore(str(tmp_path / "delta_products.json"))

    saved = store.save(catalog())
    loaded = store.load()
    product = loaded.require_tradable(27, "BTCUSD", 2)

    assert saved["schema_version"] == "delta_product_catalog.v1"
    assert saved["products"][0]["product_id"] == 27
    assert saved["products"][0]["min_order_size"] == 1
    assert saved["products"][0]["trading_status"] == "live"
    assert product.tick_size == catalog().by_symbol["BTCUSD"].tick_size
    assert product.contract_value == catalog().by_symbol["BTCUSD"].contract_value
    assert product.contract_type == "perpetual_futures"
    assert product.settlement_asset == "INR"


def test_product_catalog_store_loads_revamp_alias_fields(tmp_path) -> None:
    store_path = tmp_path / "delta_products.json"
    store_path.write_text(
        json.dumps({
            "schema_version": "delta_product_catalog.v1",
            "products": [{
                "product_id": 27,
                "symbol": "BTCUSD",
                "trading_status": "live",
                "tick_size": "0.5",
                "contract_value": "0.001",
                "min_order_size": 1,
                "maximum_order_size": 10,
                "contract_type": "perpetual_futures",
                "settlement_asset": "INR",
            }],
        }),
        encoding="utf-8",
    )

    loaded = DeltaProductCatalogStore(str(store_path)).load()
    product = loaded.require_tradable(27, "BTCUSD", 1)

    assert product.state == "live"
    assert product.minimum_order_size == 1
