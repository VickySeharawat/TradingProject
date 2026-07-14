from __future__ import annotations

import json
from datetime import datetime, timedelta

from trading_ai.crypto_candle_capture import JsonlCryptoCandleStore
from trading_ai.crypto_real_decision_report import (
    render_crypto_real_decision_validation_markdown,
    run_crypto_real_decision_validation,
    write_crypto_real_decision_validation_report,
)
from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.strategy_profile import StrategyProfileStore


def test_crypto_real_decision_validation_renders_strategy_indicators(tmp_path) -> None:
    candle_file = tmp_path / "candles.jsonl"
    journal_file = tmp_path / "journal.jsonl"
    profile_file = tmp_path / "strategy_profiles.json"
    report_json = tmp_path / "report.json"
    report_md = tmp_path / "report.md"
    candles = _seed_candles(candle_file)
    _seed_trend_only_vwap_profile(profile_file)
    journal_file.write_text(
        json.dumps(
            {
                "journal_id": "paper-test-1",
                "timestamp": candles[-1].interval_start.isoformat(),
                "symbol": "BTCUSD",
                "status": "ACCEPTED",
                "approved": True,
                "direction": "bullish",
                "strategy": "crypto_perpetual_momentum",
                "confidence": 100.0,
                "legs": [{"symbol": "BTCUSD", "side": "BUY", "quantity": 1}],
                "agent_consensus": {"strategy_profile": "bullish"},
                "rejected_reasons": [],
            }
        )
        + "\n",
        encoding="utf-8",
    )

    report = run_crypto_real_decision_validation(
        journal_file=str(journal_file),
        candle_file=str(candle_file),
        profile_file=str(profile_file),
        limit=1,
    )
    markdown = render_crypto_real_decision_validation_markdown(report)
    write_crypto_real_decision_validation_report(
        report,
        json_file=str(report_json),
        markdown_file=str(report_md),
    )

    assert report["summary"]["decisions_checked"] == 1
    assert report["decisions"][0]["indicator_rows"][0]["indicator"] == "vwap"
    assert "strategy_rows" not in report["decisions"][0]
    assert "Strategy Profile Indicators" in markdown
    assert "Strategy Profile Indicators" in markdown
    assert report_json.exists()
    assert report_md.exists()


def test_crypto_real_decision_validation_separates_position_limit_from_data_gap(tmp_path) -> None:
    candle_file = tmp_path / "candles.jsonl"
    journal_file = tmp_path / "journal.jsonl"
    profile_file = tmp_path / "strategy_profiles.json"
    candles = _seed_candles(candle_file)
    _seed_ema_profile(profile_file)
    journal_file.write_text(
        json.dumps(
            {
                "journal_id": "paper-test-limit",
                "timestamp": candles[-1].interval_start.isoformat(),
                "symbol": "BTCUSD",
                "status": "REJECTED",
                "approved": False,
                "direction": "bullish",
                "strategy": "crypto_perpetual_momentum",
                "confidence": 100.0,
                "legs": [{"symbol": "BTCUSD", "side": "BUY", "quantity": 1}],
                "agent_consensus": {"strategy_profile": "bullish"},
                "rejected_reasons": ["Position limit active: max_open_positions_6"],
            }
        )
        + "\n",
        encoding="utf-8",
    )

    report = run_crypto_real_decision_validation(
        journal_file=str(journal_file),
        candle_file=str(candle_file),
        profile_file=str(profile_file),
        limit=1,
    )

    decision = report["decisions"][0]
    assert decision["gate_ok"] is True
    assert report["summary"]["gate_mismatches"] == 0
    assert any("position-risk limits blocked" in item for item in decision["findings"])
    assert not any("VWAP unavailable" in item for item in decision["findings"])


def test_decision_report_counts_strategy_evidence_rows(tmp_path) -> None:
    candle_file = tmp_path / "candles.jsonl"
    journal_file = tmp_path / "journal.jsonl"
    profile_file = tmp_path / "strategy_profiles.json"
    candles = _seed_candles(candle_file)
    _seed_trend_only_vwap_profile(profile_file)
    journal_file.write_text(json.dumps({
        "journal_id": "paper-timeframes", "timestamp": candles[-1].interval_start.isoformat(),
        "symbol": "BTCUSD", "status": "REJECTED", "approved": False,
        "direction": "bullish", "strategy": "crypto_perpetual_momentum",
        "confidence": 50, "legs": [], "agent_consensus": {"strategy_profile": "bullish"},
        "rejected_reasons": [],
    }) + "\n", encoding="utf-8")

    report = run_crypto_real_decision_validation(
        journal_file=str(journal_file), candle_file=str(candle_file),
        profile_file=str(profile_file), limit=1,
    )

    assert "strategy_timeframe_rows" not in report["decisions"][0]
    assert report["summary"]["strategy_evidence_rows"] >= 1


def _seed_candles(path) -> list[OhlcCandle]:
    start = datetime(2026, 6, 20, 10, 0)
    candles = []
    for minute in range(45):
        close = 100.0 + minute
        candles.append(
            OhlcCandle(
                symbol="BTCUSD",
                interval_start=start + timedelta(minutes=minute),
                interval_seconds=60,
                open=close - 0.25,
                high=close + 0.5,
                low=close - 0.5,
                close=close,
                volume_delta=10,
                oi=1000 + minute,
                vwap=close - 0.25,
            )
        )
    JsonlCryptoCandleStore(str(path)).replace(candles)
    return candles


def _seed_trend_only_vwap_profile(path) -> None:
    store = StrategyProfileStore(str(path))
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


def _seed_ema_profile(path) -> None:
    store = StrategyProfileStore(str(path))
    payload = store.load()
    key = payload["active_profiles"]["crypto"]
    profile = payload["profiles"][key]
    profile["entry_gate_enabled"] = False
    profile["min_strategy_confirmation"] = 70.0
    profile["trend_rules"] = [
        {
            "id": "rule_1m_ema",
            "enabled": True,
            "timeframe": "1m",
            "indicator": "ema_9_21",
            "weight": 100.0,
            "required": True,
        }
    ]
    store.save(payload)


