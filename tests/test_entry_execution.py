from __future__ import annotations

from datetime import datetime
from dataclasses import replace

from trading_ai.execution_engine.entry_execution import (
    attach_entry_execution_plan,
    plan_entry_execution,
)
from trading_ai.execution_engine.pending_entries import PendingEntry, PendingEntryStore
from trading_ai.models import (
    Bias,
    FeatureSet,
    MarketContext,
    MarketSnapshot,
    RiskLevel,
    Strategy,
    TradeLeg,
    TradeRecommendation,
)
from trading_ai.strategy_profile import EntryExecutionConfig, ExitStrategyConfig, RiskLimitConfig, StrategyProfileScore


def _context() -> MarketContext:
    return MarketContext(
        snapshot=MarketSnapshot(
            symbol="BTCUSD",
            timestamp=datetime(2026, 6, 18, 12, 0),
            last_price=100.0,
            open=99.0,
            high=101.0,
            low=98.8,
            close=100.0,
            volume=100,
            vwap=99.4,
            oi=0,
        )
    )


def _features() -> FeatureSet:
    return FeatureSet(
        symbol="BTCUSD",
        price_vs_vwap_pct=0.6,
        intraday_range_pct=2.0,
        momentum_pct=1.0,
        pcr=0.0,
        iv=0.0,
        india_vix=0.0,
        regime_hint="delta_crypto_stream",
        ema_9=99.7,
        ema_21=99.2,
        ema_fast=99.6,
        ema_slow=99.0,
        atr=1.0,
    )


def _recommendation() -> TradeRecommendation:
    return TradeRecommendation(
        symbol="BTCUSD",
        strategy=Strategy.CRYPTO_PERPETUAL_MOMENTUM,
        direction=Bias.BULLISH,
        legs=[TradeLeg(symbol="BTCUSD", side="BUY", quantity=1)],
        confidence=78.0,
        risk_level=RiskLevel.MODERATE,
        position_size=0.0,
        reasons=[],
        agent_consensus={},
        approved=True,
    )


def _profile_score() -> StrategyProfileScore:
    return StrategyProfileScore(
        profile_name="test",
        direction="bullish",
        score=76.0,
        strategy_confirmation=78.0,
        entry_gate_enabled=True,
        passed=True,
        reasons=[],
        indicators=[],
        exit_strategy=ExitStrategyConfig(),
        risk_limits=RiskLimitConfig(),
    )


def test_plan_entry_execution_selects_better_buy_pullback() -> None:
    plan = plan_entry_execution(
        config=EntryExecutionConfig(
            enabled=True,
            mode="vwap_pullback",
            max_pullback_value=1.0,
            max_pullback_unit="percent",
        ),
        recommendation=_recommendation(),
        context=_context(),
        features=_features(),
        profile_score=_profile_score(),
    )

    assert plan.status == "waiting"
    assert plan.planned_entry_price == 99.0
    assert {candidate.source for candidate in plan.candidates} >= {"vwap", "ema_slow"}


def test_hybrid_entry_uses_market_for_very_strong_score() -> None:
    strong = replace(_profile_score(), score=88.0, strategy_confirmation=91.0)

    plan = plan_entry_execution(
        config=EntryExecutionConfig(enabled=True, mode="hybrid"),
        recommendation=_recommendation(),
        context=_context(),
        features=_features(),
        profile_score=strong,
    )

    assert plan.status == "market_ready"
    assert plan.planned_entry_price == 100.0


def test_disabled_entry_execution_uses_normal_execution_path() -> None:
    plan = plan_entry_execution(
        config=EntryExecutionConfig(enabled=False, mode="vwap_pullback"),
        recommendation=_recommendation(),
        context=_context(),
        features=_features(),
        profile_score=_profile_score(),
    )

    assert plan.status == "disabled"
    assert plan.planned_entry_price == 100.0
    assert plan.candidates == []


def test_attach_entry_execution_plan_preserves_recommendation() -> None:
    attached = attach_entry_execution_plan(
        _recommendation(),
        config=EntryExecutionConfig(enabled=True, mode="market"),
        context=_context(),
        features=_features(),
        profile_score=_profile_score(),
    )

    assert attached.entry_execution_plan["status"] == "market_ready"
    assert "Entry execution plan=market_ready" in attached.reasons[-1]


def test_pending_entry_store_round_trip(tmp_path) -> None:
    store = PendingEntryStore(str(tmp_path / "pending_entries.json"))
    entry = PendingEntry.create(
        symbol="BTCUSD",
        side="BUY",
        signal_price=100.0,
        planned_entry_price=99.0,
        reason="VWAP pullback",
        expires_after_candles=5,
        min_score_while_waiting=70.0,
    )

    store.append(entry)
    updated = store.update_status(entry.entry_id, "cancelled", reason="score deteriorated")

    assert store.read_all()[0]["entry_id"] == entry.entry_id
    assert updated["status"] == "cancelled"
    assert updated["reason"] == "score deteriorated"

