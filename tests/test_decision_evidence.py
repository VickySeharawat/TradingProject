from datetime import datetime

from trading_ai.decision_evidence import build_decision_evidence, canonical_fingerprint
from trading_ai.execution_engine.journal import TradeJournal
from trading_ai.execution_engine.paper import PaperExecutionEngine
from trading_ai.models import Bias, MarketContext, MarketSnapshot, RiskLevel, Strategy, TradeRecommendation


def test_event_time_evidence_is_fingerprinted_and_round_trips_through_journal(tmp_path) -> None:
    definition = {
        "schema_version": "strategy_builder.v1", "id": "delta", "name": "Delta",
        "condition_groups": [{"id": "trend", "operator": "ALL", "rules": [{
            "id": "ema", "type": "indicator_condition", "enabled": True,
            "timeframe": "5m", "indicator": "ema_9_21", "operator": "supports_direction",
            "required": True, "weight": 100, "params": {"fast": 9, "slow": 21},
        }]}],
    }
    context = MarketContext(MarketSnapshot(
        symbol="BTCUSD", timestamp=datetime(2026, 6, 21, 10, 0), last_price=100,
        open=99, high=101, low=98, close=100, volume=10, vwap=99,
        regime_hint="delta_crypto_stream",
    ))
    recommendation = TradeRecommendation(
        symbol="BTCUSD", strategy=Strategy.CRYPTO_PERPETUAL_MOMENTUM,
        direction=Bias.BULLISH, legs=[], confidence=80, risk_level=RiskLevel.LOW,
        position_size=1, reasons=[], agent_consensus={"StrategyBuilder": "bullish"},
        approved=False, rejected_reasons=["paper gate"],
    )
    evidence = build_decision_evidence(
        context=context,
        strategy_definition=definition,
        profile_score={"score": 100, "direction": "bullish", "indicators": []},
        builder_preview={"groups": [{"rules": [{
            "rule_id": "ema", "available": True, "passed": True,
            "direction": "bullish", "actual": {"value": {"fast": 101, "slow": 99}, "candle_close_time": "2026-06-21T09:59:00"},
            "reason": "fast > slow",
        }]}]},
        recommendation=recommendation,
    )
    journal = TradeJournal(str(tmp_path / "journal.jsonl"))

    PaperExecutionEngine(journal=journal).execute(recommendation, decision_evidence=evidence)
    recorded = journal.read_all()[0]["decision_evidence"]

    assert recorded["schema_version"] == "decision_evidence.v2"
    assert recorded["strategy"]["fingerprint"] == canonical_fingerprint(definition)
    assert recorded["strategy"]["builder_preview"]["groups"][0]["rules"][0]["rule_id"] == "ema"
    assert recorded["strategy"]["indicator_rows"][0]["source_timestamp"] == "2026-06-21T09:59:00"
    assert recorded["strategy_score"] == 100.0
    assert "strategy_score" in recorded
