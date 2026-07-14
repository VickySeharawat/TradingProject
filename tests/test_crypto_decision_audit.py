from __future__ import annotations

from datetime import datetime, timedelta

from trading_ai.crypto_candle_capture import JsonlCryptoCandleStore
from trading_ai.crypto_decision_audit import (
    render_crypto_decision_audit_markdown,
    run_crypto_decision_audit,
)
from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.strategy_builder import StrategyDefinitionStore
from trading_ai.strategy_profile import StrategyProfileStore


def _seed_candles(path, *, count: int = 45) -> list[OhlcCandle]:
    start = datetime(2026, 6, 19, 10, 0)
    candles = []
    for minute in range(count):
        close = 100.0 + minute
        candles.append(
            OhlcCandle(
                symbol="BTCUSD",
                interval_start=start + timedelta(minutes=minute),
                interval_seconds=60,
                open=close - 0.4,
                high=close + 0.2,
                low=close - 0.8,
                close=close,
                volume_delta=0,
                oi=1000 + minute,
                vwap=close - 0.25,
                tick_count=3,
            )
        )
    JsonlCryptoCandleStore(str(path)).replace(candles)
    return candles


def _seed_profile(path) -> None:
    store = StrategyProfileStore(str(path))
    payload = store.load()
    key = payload["active_profiles"]["crypto"]
    profile = payload["profiles"][key]
    profile["entry_gate_enabled"] = True
    profile["min_trend_score"] = 1.0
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


def test_crypto_decision_audit_accepts_manual_vwap_reference(tmp_path) -> None:
    candle_file = tmp_path / "candles.jsonl"
    profile_file = tmp_path / "strategy_profiles.json"
    candles = _seed_candles(candle_file)
    _seed_profile(profile_file)

    report = run_crypto_decision_audit(
        candle_file=str(candle_file),
        profile_file=str(profile_file),
        reference_vwap=candles[-1].vwap,
        reference_source="unit-test",
    )
    markdown = render_crypto_decision_audit_markdown(report)

    assert report["audit_validation"]["status"] == "pass"
    assert report["vwap_check"]["status"] == "pass"
    assert report["strategy_profile"]["score"]["indicators"][0]["indicator"] == "vwap"
    assert report["strategy_profile"]["score"]["strategy_confirmation_required"] is False
    assert not any(
        "Multi-timeframe confirmation not met" in reason
        for reason in report["paper_signal"]["rejected_reasons"]
    )
    assert report["timeframe_framework"]["1m"]["vwap_available"] is True
    assert "strategy_profile" in report
    assert "Why Paper Signal Was Rejected" in markdown


def test_crypto_decision_audit_flags_vwap_mismatch(tmp_path) -> None:
    candle_file = tmp_path / "candles.jsonl"
    profile_file = tmp_path / "strategy_profiles.json"
    _seed_candles(candle_file)
    _seed_profile(profile_file)

    report = run_crypto_decision_audit(
        candle_file=str(candle_file),
        profile_file=str(profile_file),
        reference_vwap=1.0,
        reference_source="bad-reference",
        tolerance_pct=0.01,
    )

    assert report["vwap_check"]["status"] == "fail"
    assert report["audit_validation"]["status"] == "fail"
    assert report["audit_validation"]["failed_reference_checks"]
    assert "Agent vwap" in report["audit_validation"]["failed_reference_checks"][0]["reason"]
    assert any("differs" in finding for finding in report["findings"])


def test_crypto_decision_audit_does_not_hardcode_vwap_when_profile_uses_ema(tmp_path) -> None:
    candle_file = tmp_path / "candles.jsonl"
    profile_file = tmp_path / "strategy_profiles.json"
    _seed_candles(candle_file)

    store = StrategyProfileStore(str(profile_file))
    payload = store.load()
    key = payload["active_profiles"]["crypto"]
    profile = payload["profiles"][key]
    profile["entry_gate_enabled"] = True
    profile["min_trend_score"] = 1.0
    profile["min_strategy_confirmation"] = 0.0
    profile["trend_rules"] = [
        {
            "id": "rule_1m_ema_9_21",
            "enabled": True,
            "timeframe": "1m",
            "indicator": "ema_9_21",
            "weight": 100.0,
            "required": True,
        }
    ]
    store.save(payload)

    report = run_crypto_decision_audit(
        candle_file=str(candle_file),
        profile_file=str(profile_file),
        reference_vwap=123.45,
        reference_source="should-not-apply",
    )

    assert report["audit_validation"]["status"] == "pass"
    assert report["vwap_check"]["status"] == "not_applicable"
    assert report["strategy_profile"]["score"]["indicators"][0]["indicator"] == "ema_9_21"
    assert report["indicator_reference_checks"][0]["indicator"] == "ema_9_21"
    assert report["indicator_reference_checks"][0]["status"] == "not_reference_checked"


def test_crypto_decision_audit_uses_selected_strategy_builder_gate(tmp_path) -> None:
    candle_file = tmp_path / "candles.jsonl"
    profile_file = tmp_path / "strategy_profiles.json"
    builder_file = tmp_path / "strategy_builder" / "strategies.json"
    _seed_candles(candle_file)
    _seed_profile(profile_file)

    profile_payload = StrategyProfileStore(str(profile_file)).load()
    store = StrategyDefinitionStore(str(builder_file))
    definition = store.active("crypto", profile_payload)
    definition["condition_groups"][0]["rules"][0]["indicator"] = "cpr"
    definition["condition_groups"][0]["rules"][0]["timeframe"] = "1m"
    definition["condition_groups"][0]["rules"][0]["required"] = True
    store.upsert(definition, profile_payload=profile_payload)

    report = run_crypto_decision_audit(
        candle_file=str(candle_file),
        profile_file=str(profile_file),
        builder_file=str(builder_file),
        reference_source="unit-test",
    )
    markdown = render_crypto_decision_audit_markdown(report)

    assert report["strategy_profile"]["score"]["passed"] is True
    assert report["strategy_builder"]["enabled"] is True
    assert report["strategy_builder"]["preview"]["decision"] == "BLOCKED"
    assert report["paper_signal"]["would_create_order"] is False
    assert "Strategy Builder gate did not pass." in report["paper_signal"]["rejected_reasons"]
    assert "Strategy Builder Preview" in markdown


