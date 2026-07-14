import json
import os
from dataclasses import replace
from datetime import datetime, timedelta
from threading import Thread
from types import SimpleNamespace
from urllib.request import Request, urlopen

import pytest

from trading_ai.agents.advisory import (
    CryptoAdvisoryEngine,
    CryptoBasisAdvisoryAgent,
    CryptoDepthImbalanceAdvisoryAgent,
    CryptoFundingAdvisoryAgent,
    CryptoMarketContextAgent,
    CryptoOiTurnoverAdvisoryAgent,
    CryptoCorrelationAdvisoryAgent,
    CryptoSessionRegimeAdvisoryAgent,
    CryptoTrendAdvisoryAgent,
    CryptoVolatilityAdvisoryAgent,
    CryptoCandleTrendAdvisoryAgent,
    CryptoCandleVolatilityAdvisoryAgent,
    CryptoMultiLevelDepthAdvisoryAgent,
    CryptoTradeFlowAdvisoryAgent,
    CryptoExchangeHealthAdvisoryAgent,
    CryptoLongShortRatioAdvisoryAgent,
    CryptoLiquidationAdvisoryAgent,
)
from trading_ai.crypto_candle_capture import JsonlCryptoCandleStore
from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.config import (
    AppConfig,
    ExecutionBrokerName,
    ExecutionConfig,
    JournalConfig,
    MarketDataConfig,
    MarketDataProviderName,
    PositionConfig,
)
from trading_ai.data_engine.feature_engine import FeatureEngine
from trading_ai.data_engine.providers import DeltaExchangeMarketDataProvider
from trading_ai.delta_paper_runner import (
    DeltaContinuousConfig,
    DeltaContinuousPaperRunner,
    _exit_features_for_timeframe,
)
from trading_ai.delta_stream_service import (
    DeltaStreamHTTPServer,
    DeltaStreamManager,
    DeltaStreamRequestHandler,
    serve,
    _aggregate_timeframe_market_rows,
    _process_exists,
)
from trading_ai.strategy_builder.service import strategy_builder_rule_values
from trading_ai.strategy_builder.forward_paper import ForwardPaperTracker
from trading_ai.execution_engine.testnet_validation import REQUIRED_TESTNET_CHECKS, TestnetValidationStore
from trading_ai.execution_engine.delta_product_catalog import DeltaProductCatalog, DeltaProductCatalogStore
from trading_ai.crypto_strategy import CryptoPaperStrategy, CryptoRiskGate
from trading_ai.execution_engine.entry_pricing import PaperEntryPricer
from trading_ai.execution_engine.positions import PaperPositionStore
from trading_ai.models import (
    Bias,
    MarketContext,
    MarketSnapshot,
    PaperExecutionResult,
    RiskLevel,
    Strategy,
    TimeframeTechnicalFeatures,
    TradeLeg,
    TradeRecommendation,
)
from trading_ai.strategy_profile import StrategyProfileStore
from trading_ai.watchlist import PaperDecisionPipeline, WatchlistRunResult


def test_timeframe_market_rows_aggregate_flow_depth_oi_and_volatility():
    start = datetime(2026, 6, 20, 10, 0)
    rows = [
        (
            start + timedelta(minutes=index * 5),
            {
                "mark_price": 100 + index,
                "oi": 1000 + index * 10,
                "aggressive_buy_volume": 100 + index,
                "aggressive_sell_volume": 50,
                "top15_bid_quantity": 600 + index * 10,
                "top15_ask_quantity": 400,
            },
        )
        for index in range(3)
    ]

    result = _aggregate_timeframe_market_rows(rows, timeframe="15m")

    assert result.history_count == 3
    assert result.aggressive_buy_volume == 303
    assert result.aggressive_sell_volume == 150
    assert result.trade_flow_imbalance is not None
    assert result.oi_change == 20
    assert result.bid_depth > result.ask_depth
    assert result.depth_imbalance is not None
    assert result.realized_volatility_pct is not None
    assert result.candle_volatility_pct is not None


def test_strategy_builder_rule_values_include_market_conditions_and_nested_groups():
    definition = {
        "condition_groups": [
            {
                "id": "filters",
                "rules": [
                    {"id": "spread", "type": "market_condition", "metric": "spread_pct", "operator": "<=", "value": 0.2},
                    {"id": "system", "type": "market_condition", "metric": "system_degraded", "operator": "is_true", "value": True},
                    {"id": "daily_loss", "type": "market_condition", "metric": "daily_loss_limit_hit", "operator": "is_true", "value": True},
                ],
                "children": [
                    {
                        "id": "avoid",
                        "rules": [
                            {"id": "funding", "type": "market_condition", "metric": "funding_rate_abs", "operator": ">", "value": 0.05},
                        ],
                    }
                ],
            }
        ]
    }

    values = strategy_builder_rule_values(
        definition,
        {
            "captured_at": datetime.now().isoformat(),
            "features": {
                "best_bid": 99.95,
                "best_ask": 100.05,
                "funding_rate": -0.012,
                "basis_pct": -0.07,
                "exchange_status": "degraded_mode",
                "daily_loss_limit_hit": True,
            },
        },
        {"indicators": []},
    )

    assert values["spread"]["available"] is True
    assert round(values["spread"]["value"], 3) == 0.1
    assert values["funding"]["value"] == 0.012
    assert values["system"]["value"] is True
    assert values["daily_loss"]["value"] is True
    assert strategy_builder_rule_values(
        {"condition_groups": [{"id": "filters", "rules": [{"id": "basis", "type": "market_condition", "metric": "basis_abs"}]}]},
        {"captured_at": datetime.now().isoformat(), "features": {"basis_pct": -0.07}},
        {"indicators": []},
    )["basis"]["value"] == 0.07


def test_delta_stream_manager_subscribes_public_compact_channels():
    sent = []
    manager = DeltaStreamManager()

    manager.on_open(SimpleNamespace(send=lambda payload: sent.append(json.loads(payload))))

    assert sent == [
        {
            "type": "subscribe",
            "payload": {
                "channels": [
                    {"name": "ticker", "symbols": ["BTCUSD", "ETHUSD"]},
                    {"name": "ob_l1", "symbols": ["BTCUSD", "ETHUSD"]},
                    {"name": "funding_rate", "symbols": ["BTCUSD", "ETHUSD"]},
                    {"name": "ob_l2", "symbols": ["BTCUSD", "ETHUSD"]},
                    {"name": "trades", "symbols": ["BTCUSD", "ETHUSD"]},
                    {"name": "system_status"},
                ]
            },
        }
    ]
    assert manager.health()["socket_open"] is True


def test_delta_manual_exit_uses_current_contract_adjusted_pnl(tmp_path):
    positions_file = tmp_path / "positions.json"
    positions_file.write_text(
        json.dumps(
            [
                {
                    "position_id": "position-000001",
                    "opened_at": "2026-06-12T10:00:00",
                    "symbol": "BTCUSD",
                    "strategy": "watchlist",
                    "direction": "bullish",
                    "legs": [
                        {
                            "symbol": "BTCUSD",
                            "side": "BUY",
                            "quantity": 1,
                            "entry_price": 70000,
                        }
                    ],
                    "entry_confidence": 70,
                    "risk_level": "moderate",
                    "position_size": 1,
                    "entry_prices": {"BTCUSD": 70000},
                    "status": "open",
                }
            ]
        ),
        encoding="utf-8",
    )
    manager = DeltaStreamManager(positions_file=str(positions_file))
    manager.quotes["BTCUSD"] = {"mark_price": 71000}

    closed = manager.close_paper_position("position-000001")

    assert closed["status"] == "closed"
    assert closed["exit_reason"] == "manual_exit"
    assert closed["realized_pnl"] == 1000.0
    assert PaperPositionStore(str(positions_file)).open_positions() == []


def test_delta_manager_clear_paper_trades_resets_journal_positions_and_cache(tmp_path):
    journal_file = tmp_path / "journal.jsonl"
    positions_file = tmp_path / "positions.json"
    journal_file.write_text(
        '{"journal_id":"paper-000001","status":"REJECTED"}\n',
        encoding="utf-8",
    )
    positions_file.write_text(
        json.dumps(
            [
                {
                    "position_id": "position-000001",
                    "opened_at": "2026-06-12T10:00:00",
                    "symbol": "BTCUSD",
                    "strategy": "watchlist",
                    "direction": "bullish",
                    "legs": [
                        {
                            "symbol": "BTCUSD",
                            "side": "BUY",
                            "quantity": 1,
                            "entry_price": 70000,
                        }
                    ],
                    "entry_confidence": 70,
                    "risk_level": "moderate",
                    "position_size": 1,
                    "entry_prices": {"BTCUSD": 70000},
                    "status": "open",
                }
            ]
        ),
        encoding="utf-8",
    )
    manager = DeltaStreamManager(
        journal_file=str(journal_file),
        positions_file=str(positions_file),
    )

    assert manager.dashboard()["journal"]["total"] == 1
    result = manager.clear_paper_trades()

    assert result["status"] == "cleared"
    assert result["cleared_journal_rows"] == 1
    assert result["cleared_position_rows"] == 1
    assert journal_file.read_text(encoding="utf-8") == ""
    assert json.loads(positions_file.read_text(encoding="utf-8")) == []
    assert manager.dashboard()["journal"]["total"] == 0
    assert manager.dashboard()["positions"]["total"] == 0


def test_delta_stream_manager_captures_public_system_status():
    manager = DeltaStreamManager()

    manager.on_message(
        None,
        json.dumps(
            {
                "type": "system_status",
                "status": "degraded_mode",
                "event": "status_update",
            }
        ),
    )

    assert manager.health()["exchange_status"] == "degraded_mode"
    assert manager.health()["exchange_event"] == "status_update"


def test_delta_stream_manager_reconnects_after_socket_closes_until_stopped():
    sockets = []
    sent = []

    def factory(url, **callbacks):
        socket = SimpleNamespace()
        socket.send = lambda payload: sent.append(json.loads(payload))
        socket.close = lambda: None
        socket.run_forever = (
            lambda: callbacks["on_close"](socket, None, "closed")
            if not sockets
            else lambda: None
        )
        sockets.append(socket)
        if len(sockets) == 2:
            socket.run_forever = lambda: (
                callbacks["on_open"](socket),
                manager.close(),
            )
        return socket

    manager = DeltaStreamManager(
        websocket_factory=factory,
        reconnect_delay_seconds=0,
    )

    manager._run_forever()

    assert len(sockets) == 2
    assert len(sent) == 1
    assert manager.health()["socket_open"] is False


def test_delta_stream_manager_merges_compact_ticker_and_top_of_book():
    manager = DeltaStreamManager()
    manager.on_message(
        None,
        json.dumps(
            {
                "type": "ticker",
                "sy": "BTCUSD",
                "ts": 1780317900000000,
                "sp": "71510.0",
                "d": [
                    {
                        "s": "BTCUSD",
                        "m": "71500.5",
                        "ohlc": ["71000", "72000", "70500", "71505"],
                        "oi": ["1500"],
                        "q": ["71501.0", "120", "71500.0", "180", None],
                        "to": ["1250000.5"],
                    }
                ],
            }
        ),
    )
    manager.on_message(
        None,
        json.dumps(
            {
                "type": "ob_l1",
                "sy": "BTCUSD",
                "ts": 1780317901000000,
                "ap": "71501.0",
                "as": "120",
                "bp": "71500.0",
                "bs": "180",
            }
        ),
    )
    manager.on_message(
        None,
        json.dumps(
            {
                "type": "funding_rate",
                "sy": "BTCUSD",
                "ts": 1780317902000000,
                "fr": "0.0001",
            }
        ),
    )

    quote = manager.cached_quotes()["BTCUSD"]
    assert quote["mark_price"] == "71500.5"
    assert quote["spot_price"] == "71510.0"
    assert quote["oi"] == "1500"
    assert quote["funding_rate"] == "0.0001"
    assert quote["turnover"] == "1250000.5"
    assert quote["best_bid"] == "71500.0"
    assert quote["bid_quantity"] == "180"


def test_delta_stream_dashboard_reports_isolated_cached_crypto_pnl(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    positions_file = tmp_path / "delta_positions.json"
    positions_file.write_text(
        json.dumps(
            [
                {
                    "position_id": "position-000001",
                    "opened_at": "2026-06-01T10:15:00",
                    "symbol": "BTCUSD",
                    "strategy": "crypto_perpetual_momentum",
                    "direction": "bullish",
                    "legs": [
                        {
                            "symbol": "BTCUSD",
                            "side": "BUY",
                            "quantity": 1,
                            "entry_price": 71600,
                        }
                    ],
                    "entry_confidence": 0.6,
                    "risk_level": "moderate",
                    "position_size": 0.25,
                    "entry_prices": {"BTCUSD": 71600},
                    "status": "open",
                }
            ]
        ),
        encoding="utf-8",
    )
    manager = DeltaStreamManager(
        journal_file=str(tmp_path / "delta_journal.jsonl"),
        positions_file=str(positions_file),
    )
    manager.quotes["BTCUSD"] = {"mark_price": "71700"}

    dashboard = manager.dashboard()

    assert dashboard["positions"]["open"] == 1
    assert dashboard["mtm"]["total_unrealized_pnl"] == 25.0
    assert dashboard["session_risk"]["total_pnl"] == 25.0
    assert dashboard["exits"]["decisions"][0]["action"] == "HOLD"
    assert dashboard["paper_positions"][0]["symbol"] == "BTCUSD"
    assert dashboard["recent_decisions"] == []
    assert dashboard["latest_decision"] is None
    assert dashboard["latest_accepted_decision"] is None
    assert dashboard["risk_config"]["stop_loss"] == 1000.0
    assert dashboard["risk_config"]["target"] == 2000.0


def test_delta_dashboard_exposes_crypto_real_decision_report(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    reports_dir = tmp_path / "reports"
    reports_dir.mkdir()
    (reports_dir / "crypto_real_decision_validation.json").write_text(
        json.dumps(
            {
                "summary": {"status": "review", "decisions_checked": 1},
                "decisions": [{"journal_id": "paper-000001", "symbol": "ETHUSD"}],
            }
        ),
        encoding="utf-8",
    )
    manager = DeltaStreamManager(
        journal_file=str(tmp_path / "journal.jsonl"),
        positions_file=str(tmp_path / "positions.json"),
    )

    report = manager.dashboard()["crypto_real_decision_report"]

    assert report["summary"]["status"] == "review"
    assert report["decisions"][0]["symbol"] == "ETHUSD"


def test_delta_dashboard_uses_cached_intelligence_without_blocking_refresh(
    tmp_path,
    monkeypatch,
):
    manager = DeltaStreamManager(
        journal_file=str(tmp_path / "journal.jsonl"),
        positions_file=str(tmp_path / "positions.json"),
    )
    manager._dashboard_intelligence = {"BTCUSD": {"advisory_signals": []}}
    monkeypatch.setattr(
        manager,
        "crypto_intelligence",
        lambda **kwargs: (_ for _ in ()).throw(AssertionError("must run in background")),
    )

    dashboard = manager.dashboard()

    assert dashboard["intelligence"] == {"BTCUSD": {"advisory_signals": []}}


def test_delta_dashboard_exposes_crypto_strategy_profile_scores(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    store = StrategyProfileStore("data/strategy_profiles.json")
    payload = store.load()
    key = payload["active_profiles"]["crypto"]
    profile = payload["profiles"][key]
    profile["trend_rules"] = [
        {
            "id": "rule_1m_vwap",
            "enabled": True,
            "timeframe": "1m",
            "indicator": "vwap",
            "weight": 100.0,
            "required": True,
        }
    ]
    store.save(payload)

    manager = DeltaStreamManager(
        journal_file=str(tmp_path / "data" / "journal.jsonl"),
        positions_file=str(tmp_path / "data" / "positions.json"),
    )
    manager.quotes["BTCUSD"] = {
        "mark_price": "101",
        "spot_price": "101",
        "open": "100",
        "timestamp": "2026-06-19T10:01:00",
    }
    manager._dashboard_intelligence = manager.crypto_intelligence(refresh_depth=False)

    dashboard = manager.dashboard()
    score = dashboard["strategy_profile_scores"]["BTCUSD"]

    assert dashboard["strategy_profile_scores"]
    assert score["profile_name"] == "Crypto Unified Profile"
    assert score["indicators"][0]["timeframe"] == "1m"
    assert score["indicators"][0]["indicator"] == "vwap"
    assert "EMA bearish" not in json.dumps(score)


def test_delta_strategy_builder_endpoint_contract_is_paper_only(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    manager = DeltaStreamManager()

    definition = manager.get_strategy_builder()
    preview = manager.preview_strategy_builder({})
    schema = manager.get_strategy_builder_schema()
    templates = manager.get_strategy_builder_templates()
    templated = manager.apply_strategy_builder_template({"template_id": "trend_pullback", "strategy": definition})

    assert definition["schema_version"] == "strategy_builder.v1"
    assert definition["execution"]["live_enabled"] is False
    assert preview["mode"] == "paper_preview"
    assert preview["execution_blocked"] is True
    assert schema["schema_version"] == "strategy_builder.v2"
    assert schema["group_stages"] == ["filter", "entry", "avoid", "risk", "exit", "safety"]
    assert schema["templates"][0]["id"] == "trend_pullback"
    assert schema["json_schema"]["properties"]["schema_version"]["const"] == "strategy_builder.v2"
    assert any(row["id"] == "hh_ll_structure" for row in schema["indicators"])
    assert templates["templates"][0]["label"] == "BTC/ETH Trend Pullback"
    assert templated["execution"]["live_enabled"] is False
    assert templated["condition_groups"][1]["id"] == "entry_trend_pullback"


def test_delta_live_guard_endpoint_remains_unavailable_and_persists_kill_switch(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    manager = DeltaStreamManager()

    status = manager.update_live_kill_switch({"engaged": True, "reason": "test"})

    assert status["live_available"] is False
    assert status["kill_switch_engaged"] is True
    assert status["live_enabled"] is False
    assert status["testnet_validated"] is False
    assert status["reconciliation_clean"] is False
    assert status["production_adapter_attached"] is False
    assert status["checks"]["reconciliation_clean"] is False
    assert status["checks"]["stream_healthy"] is False
    assert status["checks"]["product_ids_resolved"] is False
    assert status["checks"]["api_trade_permission"] is False
    assert status["checks"]["api_withdrawal_disabled"] is False
    assert status["checks"]["ip_whitelisted"] is False
    assert status["api_safety"]["details"]["DELTA_API_TRADE_PERMISSION"] == "unset_or_invalid"
    assert status["checks"]["data_fresh"] is False
    assert status["checks"]["risk_limits_configured"] is True
    assert status["data_freshness"]["fresh"] is False
    assert status["can_operator_approve"] is False
    assert {
        "global_live_switch",
        "product_ids_resolved",
        "api_trade_permission",
        "testnet_passed",
        "production_adapter_attached",
    }.issubset(status["approval_blockers"])
    assert "product_ids_resolved" in status["failed_checks"]
    assert "api_trade_permission" in status["failed_checks"]
    assert "api_withdrawal_disabled" in status["failed_checks"]
    assert "ip_whitelisted" in status["failed_checks"]
    assert "data_fresh" in status["failed_checks"]
    assert "reconciliation_clean" in status["failed_checks"]
    assert manager.get_live_guard_status()["kill_switch_engaged"] is True

    monkeypatch.setenv("DELTA_API_TRADE_PERMISSION", "true")
    monkeypatch.setenv("DELTA_API_WITHDRAWAL_PERMISSION", "false")
    monkeypatch.setenv("DELTA_API_IP_WHITELISTED", "true")
    DeltaProductCatalogStore().save(DeltaProductCatalog.from_response({"result": [
        {
            "id": 27,
            "symbol": "BTCUSD",
            "state": "live",
            "tick_size": "0.5",
            "contract_value": "0.001",
            "minimum_order_size": 1,
            "contract_type": "perpetual_futures",
            "settling_asset": {"symbol": "INR"},
        },
        {
            "id": 28,
            "symbol": "ETHUSD",
            "state": "live",
            "tick_size": "0.05",
            "contract_value": "0.01",
            "minimum_order_size": 1,
            "contract_type": "perpetual_futures",
            "settling_asset": {"symbol": "INR"},
        },
    ]}))
    with manager._lock:
        manager.quotes["BTCUSD"] = {"symbol": "BTCUSD", "received_at": datetime.now().isoformat(), "mark_price": 100}
        manager.quotes["ETHUSD"] = {"symbol": "ETHUSD", "received_at": datetime.now().isoformat(), "mark_price": 100}
    resolved = manager.get_live_guard_status()
    assert resolved["checks"]["product_ids_resolved"] is True
    assert resolved["checks"]["api_trade_permission"] is True
    assert resolved["checks"]["api_withdrawal_disabled"] is True
    assert resolved["checks"]["ip_whitelisted"] is True
    assert resolved["checks"]["data_fresh"] is True
    assert "product_ids_resolved" not in resolved["approval_blockers"]
    assert "api_trade_permission" not in resolved["approval_blockers"]
    assert "data_fresh" not in resolved["approval_blockers"]
    assert "testnet_passed" in resolved["approval_blockers"]
    assert "global_live_switch" in resolved["approval_blockers"]
    assert "production_adapter_attached" in resolved["approval_blockers"]
    assert resolved["product_catalog"]["products"]["BTCUSD"]["product_id"] == 27
    assert resolved["production_adapter"]["attached"] is False
    assert "global_live_switch" in resolved["production_adapter"]["blockers"]

    monkeypatch.setenv("LIVE_TRADING_ENABLED", "true")
    monkeypatch.setenv("DELTA_ENVIRONMENT", "production")
    monkeypatch.setenv("DELTA_PRODUCTION_BASE_URL", "https://api.delta.exchange")
    monkeypatch.setenv("DELTA_API_KEY", "key")
    monkeypatch.setenv("DELTA_API_SECRET", "secret")
    attached = manager.get_live_guard_status()
    assert attached["production_adapter_attached"] is True
    assert attached["production_adapter"]["attached"] is True
    assert attached["production_adapter"]["risk_evaluator_attached"] is True
    assert attached["production_adapter"]["live_guard_attached"] is True
    assert "production_adapter_attached" not in attached["approval_blockers"]
    assert "validation_passed" in attached["approval_blockers"]


def test_delta_operator_approval_api_requires_all_preapproval_guards(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    manager = DeltaStreamManager()
    strategy_id = str(manager.get_strategy_builder()["id"])
    manager.validation_reports.save(
        strategy_id,
        {
            "promotion_gate": {"passed": True},
            "historical": {"metrics": {"total_trades": 100}},
        },
    )
    manager.testnet_validation.initialize(base_url="https://testnet.delta.exchange", authenticated=True)
    for check in REQUIRED_TESTNET_CHECKS:
        manager.testnet_validation.record(check, passed=True, evidence={"source": "test"})

    with pytest.raises(ValueError, match="Live approval blocked"):
        manager.update_operator_approval({
            "approved": True,
            "confirmation": manager.operator_approval.confirmation_phrase(strategy_id),
        })

    approval = manager.operator_approval.current(
        strategy_id,
        validation_report=manager.validation_reports.load(strategy_id) or {},
        testnet_report=manager.testnet_validation.report(),
    )
    assert approval.get("current") is False


def test_delta_live_guard_heartbeat_engages_kill_switch_and_alerts(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    manager = DeltaStreamManager()

    status = manager.run_live_guard_heartbeat()

    assert status["heartbeat"]["engaged_kill_switch"] is True
    assert {"stream_healthy", "reconciliation_clean"}.issubset(status["heartbeat"]["unhealthy_checks"])
    assert manager.live_kill_switch.engaged() is True
    assert manager.execution_alerts.read_all()[0]["category"] == "auto_kill_switch_engaged"


def test_delta_strategy_builder_backtests_stored_completed_candles(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    candle_file = tmp_path / "data" / "candles.jsonl"
    start = datetime(2026, 6, 20, 10, 0)
    JsonlCryptoCandleStore(str(candle_file)).replace([
        OhlcCandle(
            symbol="BTCUSD",
            interval_start=start + timedelta(minutes=index),
            interval_seconds=60,
            open=100 + index,
            high=102 + index,
            low=99 + index,
            close=101 + index,
            volume_delta=10,
            oi=1000 + index,
            vwap=100 + index,
        )
        for index in range(12)
    ])
    manager = DeltaStreamManager(candle_file=str(candle_file))
    strategy = manager.get_strategy_builder()
    strategy["condition_groups"] = [{
        "id": "trend",
        "label": "Trend",
        "enabled": True,
        "operator": "WEIGHTED",
        "minimum_score": 0,
        "rules": [{"id": "vwap", "type": "indicator_condition", "enabled": True, "required": True, "timeframe": "1m", "indicator": "vwap", "weight": 100, "operator": "supports_direction", "params": {}}],
    }]
    report = manager.backtest_strategy_builder({
        "strategy": strategy,
        "source": "stored_candles",
        "symbol": "BTCUSD",
        "fee_bps": 0,
        "slippage_bps": 0,
    })

    total_frames = report["historical"]["frame_count"] + report["out_of_sample"]["frame_count"]
    assert total_frames == 12
    assert report["promotion_gate"]["passed"] is False
    assert manager.get_strategy_validation_report()["historical"]["frame_count"] == report["historical"]["frame_count"]


def test_delta_journal_cache_reads_only_appended_rows(tmp_path):
    journal_file = tmp_path / "journal.jsonl"
    journal_file.write_text('{"journal_id":"paper-000001"}\n', encoding="utf-8")
    manager = DeltaStreamManager(journal_file=str(journal_file))

    assert len(manager._read_journal_rows_cached()) == 1
    with journal_file.open("a", encoding="utf-8") as journal:
        journal.write('{"journal_id":"paper-000002"}\n')

    rows = manager._read_journal_rows_cached()

    assert [row["journal_id"] for row in rows] == [
        "paper-000001",
        "paper-000002",
    ]


def test_delta_dashboard_summarizes_scaled_symbol_exposure(tmp_path):
    positions_file = tmp_path / "delta_positions.json"
    positions_file.write_text(
        json.dumps(
            [
                    {
                        "position_id": f"position-{index:06d}",
                        "opened_at": f"2026-06-01T10:{14 + index}:00",
                        "symbol": "BTCUSD",
                        "strategy": "crypto_perpetual_momentum",
                        "direction": "bullish",
                    "legs": [{
                        "symbol": "BTCUSD",
                        "side": "BUY",
                        "quantity": 1,
                        "entry_price": entry,
                        }],
                        "entry_confidence": 0.7,
                        "risk_level": "moderate",
                        "position_size": 0.25,
                    "entry_prices": {"BTCUSD": entry},
                    "status": "open",
                }
                for index, entry in ((1, 71600), (2, 71400))
            ]
        ),
        encoding="utf-8",
    )
    manager = DeltaStreamManager(
        journal_file=str(tmp_path / "delta_journal.jsonl"),
        positions_file=str(positions_file),
    )
    manager.quotes["BTCUSD"] = {"mark_price": "71700"}

    exposure = manager.dashboard()["symbol_exposure"][0]

    assert exposure["symbol"] == "BTCUSD"
    assert exposure["side"] == "BUY"
    assert exposure["entry_count"] == 2
    assert exposure["total_quantity"] == 0.5
    assert exposure["weighted_average_entry"] == 71500
    assert exposure["latest_price"] == 71700
    assert exposure["unrealized_pnl"] == 100.0
    assert exposure["planned_risk"] == 2000
    assert exposure["position_ids"] == ["position-000001", "position-000002"]


def test_delta_dashboard_retains_latest_accepted_decision_beyond_recent_window(tmp_path):
    journal_file = tmp_path / "delta_journal.jsonl"
    rows = [
        {
            "journal_id": "paper-000001",
            "status": "PAPER_ORDER_CREATED",
            "approved": True,
            "symbol": "BTCUSD",
            "strategy": "crypto_perpetual_momentum",
            "direction": "bearish",
            "confidence": 70,
        },
        *[
            {
                "journal_id": f"paper-{index:06d}",
                "status": "REJECTED",
                "approved": False,
                "symbol": "BTCUSD",
                "strategy": "crypto_perpetual_momentum",
                "direction": "no_trade",
                "confidence": 0,
            }
            for index in range(2, 24)
        ],
    ]
    journal_file.write_text(
        "\n".join(json.dumps(row) for row in rows) + "\n",
        encoding="utf-8",
    )
    manager = DeltaStreamManager(
        journal_file=str(journal_file),
        positions_file=str(tmp_path / "positions.json"),
    )

    dashboard = manager.dashboard()

    assert len(dashboard["recent_decisions"]) == 20
    assert dashboard["latest_decision"]["journal_id"] == "paper-000023"
    assert dashboard["latest_accepted_decision"]["journal_id"] == "paper-000001"


def test_delta_stream_manager_exposes_paper_only_runner_controls(tmp_path, monkeypatch):
    class FakeRunnerController:
        active = False

        def status(self):
            return {
                "active": self.active,
                "pid": 123 if self.active else None,
                "mode": "paper_only",
                "apply_exits": True,
            }

        def start(self):
            self.active = True
            return self.status() | {"message": "Delta paper runner started."}

        def stop(self):
            self.active = False
            return self.status() | {"message": "Delta paper runner stopped."}

    monkeypatch.chdir(tmp_path)
    manager = DeltaStreamManager(
        journal_file=str(tmp_path / "delta_journal.jsonl"),
        positions_file=str(tmp_path / "delta_positions.json"),
        runner_controller=FakeRunnerController(),
    )
    strategy_id = str(manager.get_strategy_builder()["id"])
    journal_file = tmp_path / "delta_journal.jsonl"
    journal_file.write_text(
        "\n".join([
            json.dumps({
                "journal_id": "paper-000001",
                "strategy_id": strategy_id,
                "status": "PAPER_ORDER_CREATED",
                "approved": True,
                "symbol": "BTCUSD",
            }),
            json.dumps({
                "journal_id": "paper-000002",
                "strategy_id": strategy_id,
                "status": "REJECTED",
                "approved": False,
                "symbol": "BTCUSD",
            }),
        ]) + "\n",
        encoding="utf-8",
    )
    (tmp_path / "delta_positions.json").write_text(
        json.dumps([
            {
                "position_id": "position-000001",
                "opened_at": "2026-07-06T10:00:00",
                "symbol": "BTCUSD",
                "strategy": "crypto_perpetual_momentum",
                "direction": "bullish",
                "legs": [{"symbol": "BTCUSD", "side": "buy", "quantity": 1, "entry_price": 100.0}],
                "entry_confidence": 80,
                "risk_level": "moderate",
                "position_size": 1,
                "entry_prices": {"BTCUSD": 100.0},
                "status": "open",
                "opened_from_journal_id": "paper-000001",
            }
        ]),
        encoding="utf-8",
    )
    with manager._lock:
        manager.quotes["BTCUSD"] = {"symbol": "BTCUSD", "mark_price": 105.0, "received_at": datetime.now().isoformat()}
    manager.reconciliation_reports.save({"clean": True, "reason": "test clean"})
    manager.execution_alerts.emit("reconciliation_failed", "test alert", severity="critical")
    manager.forward_paper_tracker = ForwardPaperTracker(str(tmp_path / "forward_paper.json"))
    manager.strategy_builder_service.forward_paper_tracker = manager.forward_paper_tracker
    manager.testnet_validation = TestnetValidationStore(str(tmp_path / "testnet.json"))
    manager.strategy_builder_service.testnet_validation = manager.testnet_validation

    assert manager.dashboard()["runner"]["active"] is False
    assert manager.start_paper_runner()["active"] is True
    assert manager.runner_status()["mode"] == "paper_only"
    assert manager.stop_paper_runner()["active"] is False
    paper_status = manager.strategy_paper_status()
    assert paper_status["mode"] == "paper_only"
    assert paper_status["monitor"]["accepted_decisions"] == 1
    assert paper_status["monitor"]["rejected_decisions"] == 1
    assert paper_status["monitor"]["latest_accepted_decision"]["journal_id"] == "paper-000001"
    assert paper_status["monitor"]["open_positions"][0]["position_id"] == "position-000001"
    assert paper_status["monitor"]["mtm"]["total_unrealized_pnl"] == 5.0
    assert paper_status["monitor"]["marked_positions"][0]["position_id"] == "position-000001"
    assert paper_status["monitor"]["marked_positions"][0]["unrealized_pnl"] == 5.0
    assert paper_status["monitor"]["reconciliation"]["clean"] is True
    assert paper_status["monitor"]["alerts"][0]["category"] == "reconciliation_failed"
    assert paper_status["monitor"]["report_links"]["paper"] == "/strategy-builder/paper"
    strategy_start = manager.start_strategy_paper_runner()
    assert strategy_start["runner"]["active"] is True
    assert strategy_start["live_execution"] == "blocked"
    assert strategy_start["forward_paper"]["strategy_id"]
    strategy_stop = manager.stop_strategy_paper_runner()
    assert strategy_stop["runner"]["active"] is False
    testnet = manager.initialize_strategy_testnet({"authenticated": False, "base_url": "https://testnet.invalid"})
    assert testnet["testnet"]["authenticated"] is False
    assert testnet["testnet"]["passed"] is False
    assert manager.strategy_testnet_status()["live_execution"] == "blocked"


def test_delta_runner_process_probe_recognizes_current_process():
    assert _process_exists(os.getpid()) is True


def test_delta_provider_uses_fresh_stream_cache(monkeypatch):
    provider = DeltaExchangeMarketDataProvider(
        MarketDataConfig(provider=MarketDataProviderName.DELTA)
    )
    monkeypatch.setattr(
        provider,
        "_fetch_stream_snapshot",
        lambda symbol: {
            "received_at": datetime.now().isoformat(),
            "timestamp": 1780317901000000,
            "mark_price": "71500.5",
            "spot_price": "71510.0",
            "funding_rate": "0.0001",
            "open": "71000",
            "high": "72000",
            "low": "70500",
            "close": "71505",
            "volume": "12500",
            "oi": "1500",
            "best_bid": "71500.0",
            "best_ask": "71501.0",
            "bid_quantity": "180",
            "ask_quantity": "120",
        },
    )
    monkeypatch.setattr(
        provider,
        "_fetch_public_json",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("REST fallback should not run")),
    )

    snapshot = provider.get_latest_context("BTCUSD").snapshot

    assert snapshot.regime_hint == "delta_crypto_stream"
    assert snapshot.last_price == 71500.5
    assert snapshot.best_ask == 71501.0
    assert snapshot.bid_quantity == 180


def test_crypto_feature_history_reports_intraday_changes():
    def context(
        *,
        mark_price: float,
        spot_price: float,
        funding_rate: float,
        oi: int,
        turnover: float,
        bid_quantity: int,
        ask_quantity: int,
    ) -> MarketContext:
        return MarketContext(
            snapshot=MarketSnapshot(
                symbol="BTCUSD",
                timestamp=datetime(2026, 6, 1, 10, 15),
                last_price=mark_price,
                open=71000,
                high=72000,
                low=70500,
                close=mark_price,
                volume=0,
                vwap=mark_price,
                oi=oi,
                regime_hint="delta_crypto_stream",
                mark_price=mark_price,
                spot_price=spot_price,
                funding_rate=funding_rate,
                best_bid=mark_price - 0.5,
                best_ask=mark_price + 0.5,
                bid_quantity=bid_quantity,
                ask_quantity=ask_quantity,
                turnover=turnover,
            )
        )

    engine = FeatureEngine()
    baseline_context = context(
        mark_price=71500,
        spot_price=71450,
        funding_rate=0.0001,
        oi=1500,
        turnover=1_000_000,
        bid_quantity=180,
        ask_quantity=120,
    )
    current_context = context(
        mark_price=71600,
        spot_price=71500,
        funding_rate=0.0002,
        oi=1750,
        turnover=1_250_000,
        bid_quantity=120,
        ask_quantity=180,
    )

    baseline = engine.build(baseline_context)
    current = engine.build(current_context)
    advisory = CryptoMarketContextAgent().analyze(current_context, current)

    assert baseline.crypto_baseline_available is False
    assert current.crypto_baseline_available is True
    assert current.crypto_oi_change == 250
    assert current.crypto_turnover_change == 250_000
    assert round(current.crypto_basis_change_pct or 0, 4) == 0.0699
    assert current.crypto_funding_rate_change == 0.0001
    assert round(current.crypto_depth_imbalance_change or 0, 3) == -0.4
    assert advisory.opinion == "positive_basis_with_oi_build"
    assert advisory.influenced_decision is False
    high_funding = replace(
        current,
        crypto_funding_rate=0.06,
        order_book_imbalance=0.2,
    )
    rejected = CryptoRiskGate().evaluate(
        CryptoPaperStrategy().recommend(high_funding),
        high_funding,
    )
    assert rejected.approved is False
    assert "Crypto funding rate exceeds the paper risk limit." in rejected.rejected_reasons


def test_crypto_advisory_engine_reports_isolated_live_context():
    context = MarketContext(
        snapshot=MarketSnapshot(
            symbol="BTCUSD",
            timestamp=datetime(2026, 6, 1, 10, 15),
            last_price=71600,
            open=71000,
            high=72000,
            low=70500,
            close=71600,
            volume=0,
            vwap=71600,
            oi=1750,
            regime_hint="delta_crypto_stream",
            mark_price=71600,
            spot_price=71500,
            funding_rate=0.0002,
            best_bid=71599.5,
            best_ask=71600.5,
            bid_quantity=180,
            ask_quantity=120,
            turnover=1_250_000,
            peer_correlation=0.85,
        )
    )
    features = FeatureEngine().build(context)
    signals = CryptoAdvisoryEngine().analyze(context, features)

    assert any(isinstance(agent, CryptoFundingAdvisoryAgent) for agent in CryptoAdvisoryEngine().agents)
    assert any(isinstance(agent, CryptoBasisAdvisoryAgent) for agent in CryptoAdvisoryEngine().agents)
    assert any(isinstance(agent, CryptoOiTurnoverAdvisoryAgent) for agent in CryptoAdvisoryEngine().agents)
    assert any(isinstance(agent, CryptoDepthImbalanceAdvisoryAgent) for agent in CryptoAdvisoryEngine().agents)
    assert any(isinstance(agent, CryptoSessionRegimeAdvisoryAgent) for agent in CryptoAdvisoryEngine().agents)
    assert any(isinstance(agent, CryptoCorrelationAdvisoryAgent) for agent in CryptoAdvisoryEngine().agents)
    assert any(isinstance(agent, CryptoTrendAdvisoryAgent) for agent in CryptoAdvisoryEngine().agents)
    assert any(isinstance(agent, CryptoVolatilityAdvisoryAgent) for agent in CryptoAdvisoryEngine().agents)
    assert any(isinstance(agent, CryptoCandleTrendAdvisoryAgent) for agent in CryptoAdvisoryEngine().agents)
    assert any(isinstance(agent, CryptoCandleVolatilityAdvisoryAgent) for agent in CryptoAdvisoryEngine().agents)
    assert any(isinstance(agent, CryptoMultiLevelDepthAdvisoryAgent) for agent in CryptoAdvisoryEngine().agents)
    assert any(isinstance(agent, CryptoTradeFlowAdvisoryAgent) for agent in CryptoAdvisoryEngine().agents)
    assert any(isinstance(agent, CryptoExchangeHealthAdvisoryAgent) for agent in CryptoAdvisoryEngine().agents)
    assert any(isinstance(agent, CryptoLongShortRatioAdvisoryAgent) for agent in CryptoAdvisoryEngine().agents)
    assert any(isinstance(agent, CryptoLiquidationAdvisoryAgent) for agent in CryptoAdvisoryEngine().agents)
    assert len(signals) == 21
    assert any(
        signal.agent_name == "meta_strategy_advisory_agent"
        and signal.opinion.startswith("crypto_")
        for signal in signals
    )
    assert any(
        signal.agent_name == "advisory_risk_capital_agent"
        for signal in signals
    )
    assert all(signal.influenced_decision is False for signal in signals)


def test_delta_stream_intelligence_reports_bounded_btc_eth_correlation():
    manager = DeltaStreamManager()
    manager.crypto_mark_history = {
        "BTCUSD": [100, 101, 103],
        "ETHUSD": [200, 202, 206],
    }
    manager.quotes = {
        "BTCUSD": {"mark_price": "103", "spot_price": "102", "open": "100"},
        "ETHUSD": {"mark_price": "206", "spot_price": "205", "open": "200"},
    }

    intelligence = manager.crypto_intelligence()

    assert intelligence["BTCUSD"]["features"]["btc_eth_correlation"] == 1.0
    assert intelligence["BTCUSD"]["features"]["session_return_pct"] == 3.0
    assert any(
        signal["opinion"] == "btc_eth_high_positive_correlation"
        for signal in intelligence["BTCUSD"]["advisory_signals"]
    )


def test_delta_stream_merges_top15_depth_and_public_trade_flow():
    manager = DeltaStreamManager()
    manager.on_message(
        None,
        json.dumps(
            {
                "type": "ob_l2",
                "sy": "BTCUSD",
                "b": [["100", "30"], ["99", "20"]],
                "a": [["101", "10"], ["102", "10"]],
            }
        ),
    )
    manager.on_message(
        None,
        json.dumps({"type": "trades", "sy": "BTCUSD", "s": "12", "r": "t"}),
    )
    manager.on_message(
        None,
        json.dumps({"type": "trades", "sy": "BTCUSD", "s": "4", "r": "m"}),
    )

    quote = manager.cached_quotes()["BTCUSD"]
    assert quote["top15_depth_imbalance"] == (50 - 20) / 70
    assert quote["trade_flow_imbalance"] == 0.5
    assert quote["trade_flow_window_seconds"] == 300


def test_delta_trade_flow_drops_events_outside_bounded_window():
    now = [1000.0]
    manager = DeltaStreamManager(
        trade_flow_window_seconds=60,
        clock=lambda: now[0],
    )
    manager.on_message(
        None,
        json.dumps({"type": "trades", "sy": "BTCUSD", "s": "12", "r": "t"}),
    )
    now[0] += 61
    manager.on_message(
        None,
        json.dumps({"type": "trades", "sy": "BTCUSD", "s": "4", "r": "m"}),
    )

    quote = manager.cached_quotes()["BTCUSD"]
    assert quote["aggressive_buy_volume"] == 0
    assert quote["aggressive_sell_volume"] == 4
    assert quote["trade_flow_imbalance"] == -1


def test_delta_stream_uses_injected_rest_top15_fallback():
    manager = DeltaStreamManager(
        rest_l2_fetcher=lambda symbol: {
            "result": {
                "buy": [{"size": "30"}, {"size": "20"}],
                "sell": [{"size": "10"}],
            }
        }
    )
    manager.quotes["BTCUSD"] = {"mark_price": "100", "spot_price": "100", "open": "100"}

    intelligence = manager.crypto_intelligence()

    assert intelligence["BTCUSD"]["features"]["top15_depth_source"] == "delta_rest_l2_top15"
    assert intelligence["BTCUSD"]["features"]["top15_depth_imbalance"] == 2 / 3


def test_delta_stream_uses_durable_candles_for_crypto_agents(tmp_path):
    candle_file = tmp_path / "candles.jsonl"
    store = JsonlCryptoCandleStore(str(candle_file))
    candles = [
        OhlcCandle(
            symbol="BTCUSD",
            interval_start=datetime(2026, 6, 2, 10, minute),
            interval_seconds=60,
            open=100 + minute,
            high=100 + minute,
            low=100 + minute,
            close=100 + minute,
            volume_delta=0,
            oi=1000,
            vwap=100 + minute,
        )
        for minute in range(13)
    ]
    store.replace(candles)
    manager = DeltaStreamManager(candle_file=str(candle_file))
    manager.quotes["BTCUSD"] = {"mark_price": "112", "spot_price": "112", "open": "100"}

    features = manager.crypto_intelligence()["BTCUSD"]["features"]

    assert features["candle_history_count"] == 13
    assert features["candle_return_pct"] == 12.0


def test_delta_provider_uses_recent_durable_candle_vwap_for_stream_snapshot(tmp_path):
    candle_file = tmp_path / "candles.jsonl"
    JsonlCryptoCandleStore(str(candle_file)).replace(
        [
            OhlcCandle(
                symbol="BTCUSD",
                interval_start=datetime(2026, 6, 19, 10, 0),
                interval_seconds=60,
                open=100,
                high=102,
                low=99,
                close=101,
                volume_delta=0,
                oi=1000,
                vwap=99.5,
            )
        ]
    )
    provider = DeltaExchangeMarketDataProvider(
        MarketDataConfig(
            provider=MarketDataProviderName.DELTA,
            delta_candle_store_file=str(candle_file),
        )
    )

    snapshot = provider._normalize_stream_snapshot(
        "BTCUSD",
        {
            "received_at": "2026-06-19T10:01:00",
            "mark_price": "101",
            "close": "101",
        },
    )

    assert snapshot.vwap == 99.5


def test_delta_pipeline_primes_feature_engine_from_saved_crypto_candles(tmp_path):
    candle_file = tmp_path / "candles.jsonl"
    start = datetime(2026, 6, 20, 10, 0)
    JsonlCryptoCandleStore(str(candle_file)).replace(
        [
            OhlcCandle(
                symbol="BTCUSD",
                interval_start=start.replace(minute=minute),
                interval_seconds=60,
                open=100 + minute,
                high=101 + minute,
                low=99 + minute,
                close=100.5 + minute,
                volume_delta=10,
                oi=1000 + minute,
                vwap=100.25 + minute,
            )
            for minute in range(40)
        ]
    )
    pipeline = PaperDecisionPipeline(
        AppConfig(
            market_data=MarketDataConfig(
                provider=MarketDataProviderName.DELTA,
                delta_candle_store_file=str(candle_file),
            ),
            journal=JournalConfig(enabled=False),
            positions=PositionConfig(enabled=False),
        )
    )

    features = pipeline.feature_engine.build(
        MarketContext(
            snapshot=MarketSnapshot(
                symbol="BTCUSD",
                timestamp=start.replace(hour=11),
                last_price=141,
                open=140,
                high=142,
                low=139,
                close=141,
                volume=10,
                vwap=140.5,
            )
        )
    )

    assert features.technical_history_count >= 35
    assert features.ema_fast is not None
    assert features.ema_slow is not None


def test_delta_stream_does_not_treat_gapped_candles_as_contiguous(tmp_path):
    candle_file = tmp_path / "candles.jsonl"
    store = JsonlCryptoCandleStore(str(candle_file))
    candles = [
        OhlcCandle(
            symbol="BTCUSD",
            interval_start=datetime(2026, 6, 2, 10, minute),
            interval_seconds=60,
            open=100 + minute,
            high=100 + minute,
            low=100 + minute,
            close=100 + minute,
            volume_delta=0,
            oi=1000,
            vwap=100 + minute,
        )
        for minute in range(12)
    ]
    candles.append(
        OhlcCandle(
            symbol="BTCUSD",
            interval_start=datetime(2026, 6, 6, 10, 0),
            interval_seconds=60,
            open=50,
            high=50,
            low=50,
            close=50,
            volume_delta=0,
            oi=1000,
            vwap=50,
        )
    )
    store.replace(candles)
    manager = DeltaStreamManager(candle_file=str(candle_file))
    manager.quotes["BTCUSD"] = {"mark_price": "50", "spot_price": "50", "open": "50"}

    features = manager.crypto_intelligence()["BTCUSD"]["features"]

    assert features["candle_history_count"] == 1
    assert features["candle_return_pct"] is None


def test_delta_strategy_builder_vwap_creates_paper_order_with_safe_exchange_context(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    store = StrategyProfileStore("data/strategy_profiles.json")
    payload = store.load()
    key = payload["active_profiles"]["crypto"]
    profile = payload["profiles"][key]
    profile["entry_gate_enabled"] = True
    profile["min_trend_score"] = 0.0
    profile["min_strategy_confirmation"] = 0.0
    profile["trend_rules"] = [
        {
            "id": "rule_1m_vwap",
            "enabled": True,
            "timeframe": "1m",
            "indicator": "vwap",
            "weight": 100.0,
            "required": True,
        }
    ]
    store.save(payload)

    class VwapOnlyProvider:
        def get_latest_context(self, symbol):
            return MarketContext(
                snapshot=MarketSnapshot(
                    symbol=symbol,
                    timestamp=datetime(2026, 6, 19, 10, 1),
                    last_price=101,
                    open=100,
                    high=102,
                    low=99,
                    close=101,
                    volume=0,
                    vwap=100,
                    oi=0,
                    regime_hint="delta_crypto_stream",
                    mark_price=101,
                    spot_price=101,
                    funding_rate=0.0001,
                    best_bid=100.99,
                    best_ask=101.01,
                    bid_quantity=100,
                    ask_quantity=100,
                )
            )

    provider = VwapOnlyProvider()
    pipeline = PaperDecisionPipeline(
        AppConfig(
            market_data=MarketDataConfig(provider=MarketDataProviderName.DELTA),
            journal=JournalConfig(enabled=False),
            positions=PositionConfig(enabled=False),
        )
    )
    pipeline.market_data_provider = provider
    pipeline.paper_execution.entry_pricer = PaperEntryPricer(provider)

    pipeline.run_symbol("BTCUSD")
    result = pipeline.run_symbol("BTCUSD")

    assert result.status == "PAPER_ORDER_CREATED", result.recommendation.rejected_reasons
    assert result.recommendation.approved is True
    assert result.recommendation.legs[0].side == "BUY"
    assert result.recommendation.agent_consensus["StrategyBuilder"] == "bullish"
    assert "Crypto funding risk could not be evaluated." not in result.recommendation.rejected_reasons
    assert "Crypto spread risk could not be evaluated." not in result.recommendation.rejected_reasons


def test_delta_pipeline_opens_isolated_crypto_paper_position_after_warmup(tmp_path):
    class CryptoProvider:
        def __init__(self):
            self.calls = 0

        def get_latest_context(self, symbol):
            self.calls += 1
            return MarketContext(
                snapshot=MarketSnapshot(
                    symbol=symbol,
                    timestamp=datetime(2026, 6, 1, 10, 15),
                    last_price=71600,
                    open=71000,
                    high=72000,
                    low=70500,
                    close=71600,
                    volume=0,
                    vwap=71600,
                    oi=1500 if self.calls == 1 else 1750,
                    regime_hint="delta_crypto_stream",
                    mark_price=71500 if self.calls == 1 else 71600,
                    spot_price=71450 if self.calls == 1 else 71500,
                    funding_rate=0.0002,
                    best_bid=71599.5,
                    best_ask=71600.5,
                    bid_quantity=180,
                    ask_quantity=120,
                    turnover=1_000_000 if self.calls == 1 else 1_250_000,
                )
            )

    positions_file = tmp_path / "delta_positions.json"
    provider = CryptoProvider()
    pipeline = PaperDecisionPipeline(
        AppConfig(
            market_data=MarketDataConfig(provider=MarketDataProviderName.DELTA),
            journal=JournalConfig(enabled=False),
            positions=PositionConfig(enabled=True, file_path=str(positions_file)),
        ),
        strategy_mode="legacy",
    )
    pipeline.market_data_provider = provider
    pipeline.paper_execution.entry_pricer = PaperEntryPricer(provider)

    warmup = pipeline.run_symbol("BTCUSD")
    result = pipeline.run_symbol("BTCUSD")
    positions = PaperPositionStore(str(positions_file)).read_all()

    assert warmup.status == "REJECTED"
    assert result.status == "PAPER_ORDER_CREATED"
    assert result.recommendation.execution_mode == "PAPER_CRYPTO"
    assert result.recommendation.position_size == 0.25
    assert result.recommendation.legs[0].symbol == "BTCUSD"
    assert result.recommendation.legs[0].side == "BUY"
    assert result.recommendation.legs[0].entry_price == 71600
    assert positions[0]["symbol"] == "BTCUSD"


def test_delta_pipeline_never_builds_shoonya_execution_adapter():
    pipeline = PaperDecisionPipeline(
        AppConfig(
            market_data=MarketDataConfig(provider=MarketDataProviderName.DELTA),
            execution=ExecutionConfig(broker=ExecutionBrokerName.SHOONYA),
            journal=JournalConfig(enabled=False),
            positions=PositionConfig(enabled=False),
        )
    )

    assert pipeline.paper_execution.broker_execution is None
    assert pipeline.paper_execution.intended_order_store is None


def test_delta_continuous_runner_tracks_and_applies_isolated_crypto_pnl(tmp_path):
    class MutableCryptoProvider:
        def __init__(self):
            self.snapshot = None

        def get_latest_context(self, symbol):
            return MarketContext(snapshot=self.snapshot)

    def snapshot(*, mark_price: float, oi: int, turnover: float) -> MarketSnapshot:
        return MarketSnapshot(
            symbol="BTCUSD",
            timestamp=datetime(2026, 6, 1, 10, 15),
            last_price=mark_price,
            open=71000,
            high=72000,
            low=70500,
            close=mark_price,
            volume=0,
            vwap=mark_price,
            oi=oi,
            regime_hint="delta_crypto_stream",
            mark_price=mark_price,
            spot_price=71500,
            funding_rate=0.0002,
            best_bid=mark_price - 0.5,
            best_ask=mark_price + 0.5,
            bid_quantity=180,
            ask_quantity=120,
            turnover=turnover,
        )

    positions_file = tmp_path / "delta_continuous_positions.json"
    app_config = AppConfig(
        market_data=MarketDataConfig(provider=MarketDataProviderName.DELTA),
        journal=JournalConfig(enabled=False),
        positions=PositionConfig(enabled=True, file_path=str(positions_file)),
    )
    runner = DeltaContinuousPaperRunner(
        app_config,
        DeltaContinuousConfig(
            symbols=("BTCUSD",),
            interval_seconds=0,
            iterations=3,
            stop_loss=0.05,
            target=0.02,
            apply_exits=True,
            max_open_positions=1,
            max_positions_per_symbol=1,
            max_open_risk=0.05,
        ),
        sleep=lambda seconds: None,
    )
    exit_profile_store = StrategyProfileStore(str(tmp_path / "strategy_profiles.json"))
    exit_profiles = exit_profile_store.load()
    crypto_key = exit_profiles["active_profiles"]["crypto"]
    exit_profiles["profiles"][crypto_key]["risk_limits"]["stop_loss"] = 0.05
    exit_profiles["profiles"][crypto_key]["risk_limits"]["target"] = 0.02
    exit_profile_store.save(exit_profiles)
    runner.strategy_profiles = exit_profile_store
    provider = MutableCryptoProvider()
    runner.pipeline.market_data_provider = provider
    runner.pipeline.paper_execution.entry_pricer = PaperEntryPricer(provider)

    opened = PaperPositionStore(str(positions_file)).open_from_execution(
        PaperExecutionResult(
            status="PAPER_ORDER_CREATED",
            recommendation=TradeRecommendation(
                symbol="BTCUSD",
                strategy=Strategy.CRYPTO_PERPETUAL_MOMENTUM,
                direction=Bias.BULLISH,
                legs=[TradeLeg(symbol="BTCUSD", side="BUY", quantity=1, entry_price=71600)],
                confidence=80,
                risk_level=RiskLevel.MODERATE,
                position_size=1,
                reasons=["deterministic runner PnL fixture"],
                agent_consensus={},
                approved=True,
            ),
            message="paper",
            journal_id="delta-runner-pnl-fixture",
        )
    )
    assert opened is not None
    runner.pipeline.run_watchlist = lambda _symbols: WatchlistRunResult(results=[], errors={})
    provider.snapshot = snapshot(mark_price=78000, oi=1800, turnover=1_400_000)
    closed = runner.run_iteration(1)

    assert closed.watchlist.results == []
    assert closed.exits.applied
    assert closed.session_risk.realized_pnl > 0


def test_delta_exit_features_follow_selected_timeframe():
    features = FeatureEngine().build(
        MarketContext(
            snapshot=MarketSnapshot(
                symbol="BTCUSD",
                timestamp=datetime(2026, 6, 1, 10, 15),
                last_price=100,
                open=100,
                high=101,
                low=99,
                close=100,
                volume=1,
                vwap=100,
                oi=1,
                regime_hint="delta_crypto_stream",
            )
        )
    )
    features = replace(
        features,
        technical_history_count=100,
        ema_fast=101,
        ema_slow=100,
        previous_ema_fast=102,
        previous_ema_slow=100,
        technical_5m=TimeframeTechnicalFeatures(
            history_count=20,
            ema_fast=99,
            ema_slow=100,
            previous_ema_fast=101,
            previous_ema_slow=100,
            atr=5,
            supertrend_direction="bearish",
        ),
    )

    exit_features = _exit_features_for_timeframe(features, "5m")

    assert exit_features.history_count == 20
    assert exit_features.ema_fast == 99
    assert exit_features.previous_ema_fast == 101
    assert exit_features.atr == 5



def test_delta_manager_strategy_profile_round_trip(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    manager = DeltaStreamManager()

    loaded = manager.get_strategy_profile()
    key = loaded["active_profiles"]["crypto"]
    loaded["profiles"][key]["entry_gate_enabled"] = True
    saved = manager.update_strategy_profile(loaded)

    assert saved["profiles"][key]["entry_gate_enabled"] is True
    assert (tmp_path / "data" / "strategy_profiles.json").exists()





def test_delta_http_cors_restricts_origins_and_supports_optional_api_token(monkeypatch):
    handler = object.__new__(DeltaStreamRequestHandler)
    sent_headers = []
    handler.send_header = lambda name, value: sent_headers.append((name, value))
    handler.headers = {"Origin": "https://malicious.example"}

    assert handler._origin_allowed() is False
    handler._write_cors_headers()
    assert not any(name == "Access-Control-Allow-Origin" for name, _ in sent_headers)

    handler.headers = {"Origin": "http://127.0.0.1:4173"}
    sent_headers.clear()
    assert handler._origin_allowed() is True
    handler._write_cors_headers()
    assert ("Access-Control-Allow-Origin", "http://127.0.0.1:4173") in sent_headers

    monkeypatch.setenv("TRADING_API_TOKEN", "expected-token")
    handler.headers = {"X-Trading-Project-Token": "expected-token"}
    assert handler._mutation_authorized() is True


def test_delta_service_rejects_remote_bind_by_default(monkeypatch):
    monkeypatch.delenv("ALLOW_REMOTE_TRADING_API", raising=False)
    with pytest.raises(ValueError, match="must bind to localhost"):
        serve("0.0.0.0", 0)
