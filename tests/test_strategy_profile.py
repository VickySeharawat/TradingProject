from __future__ import annotations

from dataclasses import replace

from trading_ai.models import (
    Bias,
    FeatureSet,
    RiskLevel,
    Strategy,
    TimeframeTechnicalFeatures,
    TradeRecommendation,
)
from trading_ai.execution_engine.exit_rules import (
    ExitRuleConfig,
    ExitRuleEngine,
    ExitSignalContext,
)
from trading_ai.execution_engine.mark_to_market import MarkToMarketReport, PositionMark
from trading_ai.risk_engine.gate import RiskGate
from trading_ai.strategy_profile import (
    EntryExecutionConfig,
    StrategyProfile,
    StrategyProfileStore,
    TrendRuleConfig,
    apply_strategy_profile_gate,
    evaluate_strategy_profile,
    profile_from_dict,
)


def _features() -> FeatureSet:
    return FeatureSet(
        symbol="NIFTY",
        price_vs_vwap_pct=0.4,
        intraday_range_pct=0.8,
        momentum_pct=0.3,
        pcr=1.0,
        iv=14.0,
        india_vix=13.0,
        regime_hint="trend",
        ema_9=101.0,
        ema_21=100.0,
        ema_fast=101.0,
        ema_slow=100.0,
        macd=0.4,
        macd_signal=0.1,
        rsi=58.0,
        supertrend_direction="bullish",
        technical_5m=TimeframeTechnicalFeatures(
            history_count=50,
            ema_fast=102.0,
            ema_slow=100.0,
            rsi=60.0,
            macd=0.5,
            macd_signal=0.1,
            supertrend_direction="bullish",
        ),
        technical_15m=TimeframeTechnicalFeatures(
            history_count=20,
            ema_fast=103.0,
            ema_slow=100.0,
            rsi=62.0,
            macd=0.6,
            macd_signal=0.1,
            supertrend_direction="bullish",
        ),
    )


def test_strategy_profile_store_creates_and_normalizes_payload(tmp_path) -> None:
    store = StrategyProfileStore(str(tmp_path / "strategy_profiles.json"))

    payload = store.load()

    assert payload["active_profiles"]["nse"] == "nse_default"
    assert payload["active_profiles"]["crypto"] == "crypto_default"
    assert "nse_default" in payload["profiles"]
    assert "crypto_default" in payload["profiles"]
    assert "ema_9_21" in payload["options"]["indicators"]
    assert "hybrid" in payload["options"]["entry_modes"]
    assert payload["profiles"]["crypto_default"]["exit_strategy"]["timeframe"] == "1m"


def test_exit_strategy_timeframe_is_normalized() -> None:
    profile = profile_from_dict(
        {
            "exit_strategy": {
                "name": "ema_reversal",
                "timeframe": "5m",
                "risk_reward_mode": "dynamic_exit",
            }
        }
    )
    fallback = profile_from_dict(
        {"exit_strategy": {"timeframe": "1h"}},
    )

    assert profile.exit_strategy.timeframe == "5m"
    assert fallback.exit_strategy.timeframe == "1m"


def test_strategy_profile_store_selects_market_specific_active_profile(tmp_path) -> None:
    store = StrategyProfileStore(str(tmp_path / "strategy_profiles.json"))
    payload = store.load()
    payload["profiles"]["nse_custom"] = {
        **payload["profiles"]["nse_default"],
        "name": "NSE Custom",
        "market": "nse",
        "min_strategy_confirmation": 81,
    }
    payload["active_profiles"]["nse"] = "nse_custom"
    store.save(payload)

    nse = store.active_profile("nse")
    crypto = store.active_profile("crypto")

    assert nse.name == "NSE Custom"
    assert nse.market == "nse"
    assert nse.min_strategy_confirmation == 81.0
    assert crypto.market == "crypto"


def test_strategy_profile_store_normalizes_legacy_crypto_default_for_nse(tmp_path) -> None:
    profile_file = tmp_path / "strategy_profiles.json"
    profile_file.write_text(
        """
{
  "active_profile": "default",
  "profiles": {
    "default": {
      "name": "Legacy Crypto",
      "market": "crypto"
    }
  }
}
""",
        encoding="utf-8",
    )
    store = StrategyProfileStore(str(profile_file))

    payload = store.load()
    nse = store.active_profile("nse")

    assert payload["active_profiles"]["crypto"] == "default"
    assert payload["active_profiles"]["nse"] == "nse_default"
    assert nse.market == "nse"


def test_strategy_profile_normalizes_entry_execution_config() -> None:
    profile = profile_from_dict(
        {
            "entry_execution": {
                "enabled": False,
                "mode": "limit_at_liquidity",
                "max_pullback_value": 1.5,
                "max_pullback_unit": "rupees",
                "timeout_candles": 3,
                "fallback": "reevaluate",
                "min_score_while_waiting": 65,
                "use_vwap_pullback": False,
            }
        }
    )

    assert profile.entry_execution == EntryExecutionConfig(
        enabled=False,
        mode="limit_at_liquidity",
        use_liquidity_pullback=True,
        use_vwap_pullback=False,
        use_ma_pullback=True,
        max_pullback_value=1.5,
        max_pullback_unit="rupees",
        timeout_candles=3,
        fallback="reevaluate",
        min_score_while_waiting=65.0,
    )


def test_strategy_profile_persists_disabled_entry_execution(tmp_path) -> None:
    store = StrategyProfileStore(str(tmp_path / "strategy_profiles.json"))
    payload = store.load()
    nse_key = payload["active_profiles"]["nse"]
    payload["profiles"][nse_key]["entry_execution"]["enabled"] = False

    saved = store.save(payload)
    reloaded = store.load()

    assert saved["profiles"][nse_key]["entry_execution"]["enabled"] is False
    assert reloaded["profiles"][nse_key]["entry_execution"]["enabled"] is False
    assert store.active_profile("nse").entry_execution.enabled is False


def test_strategy_profile_parses_string_false_booleans() -> None:
    profile = profile_from_dict(
        {
            "entry_gate_enabled": "false",
            "entry_execution": {
                "enabled": "false",
                "use_vwap_pullback": "false",
            },
            "trend_rules": [
                {
                    "id": "rule",
                    "enabled": "false",
                    "required": "true",
                    "timeframe": "1m",
                    "indicator": "vwap",
                }
            ],
        }
    )

    assert profile.entry_gate_enabled is False
    assert profile.entry_execution.enabled is False
    assert profile.entry_execution.use_vwap_pullback is False
    assert profile.trend_rules[0].enabled is False
    assert profile.trend_rules[0].required is True


def test_strategy_profile_scores_selected_timeframes_and_indicators() -> None:
    profile = StrategyProfile(
        timeframes=["1m", "5m", "15m"],
        trend_indicators=["ema_9_21", "supertrend", "macd"],
        entry_gate_enabled=True,
        min_trend_score=50.0,
        min_strategy_confirmation=60.0,
    )

    score = evaluate_strategy_profile(
        profile,
        _features(),
        {"bullish_score": 0.8, "bearish_score": 0.1, "consensus_strength": 0.75},
    )

    assert score.direction == "bullish"
    assert score.score >= 50.0
    assert score.strategy_confirmation == score.score
    assert score.strategy_confirmation_required is False
    assert score.passed is True
    assert any(item.timeframe == "15m" for item in score.indicators)


def test_strategy_profile_scores_dropdown_trend_rules() -> None:
    profile = StrategyProfile(
        trend_rules=[
            TrendRuleConfig(
                id="one_min_vwap",
                timeframe="1m",
                indicator="vwap",
                weight=60.0,
                required=True,
            ),
            TrendRuleConfig(
                id="five_min_supertrend",
                timeframe="5m",
                indicator="supertrend",
                weight=40.0,
                required=True,
            ),
        ],
        entry_gate_enabled=True,
        min_trend_score=50.0,
        min_strategy_confirmation=60.0,
    )

    score = evaluate_strategy_profile(
        profile,
        _features(),
        {"bullish_score": 0.8, "bearish_score": 0.1, "consensus_strength": 0.75},
    )

    assert score.direction == "bullish"
    assert score.passed is True
    assert [item.indicator for item in score.indicators] == ["vwap", "supertrend"]


def test_required_trend_rule_blocks_conflicting_indicator_state() -> None:
    features = replace(
        _features(),
        technical_5m=TimeframeTechnicalFeatures(
            history_count=50,
            ema_fast=102.0,
            ema_slow=100.0,
            rsi=60.0,
            macd=0.5,
            macd_signal=0.1,
            supertrend_direction="bearish",
        ),
    )
    profile = StrategyProfile(
        trend_rules=[
            TrendRuleConfig(id="one_min_vwap", timeframe="1m", indicator="vwap", weight=80.0),
            TrendRuleConfig(
                id="five_min_supertrend",
                timeframe="5m",
                indicator="supertrend",
                weight=20.0,
                required=True,
            ),
        ],
        entry_gate_enabled=True,
        min_trend_score=10.0,
        min_strategy_confirmation=60.0,
    )

    score = evaluate_strategy_profile(
        profile,
        features,
        {"bullish_score": 0.8, "bearish_score": 0.1, "consensus_strength": 0.75},
    )

    assert score.direction == "bullish"
    assert score.passed is False
    assert any("Required 5m supertrend is bearish" in reason for reason in score.reasons)


def test_required_vwap_rule_uses_indicator_state_not_distance_score() -> None:
    profile = StrategyProfile(
        trend_rules=[
            TrendRuleConfig(
                id="one_min_vwap",
                timeframe="1m",
                indicator="vwap",
                weight=100.0,
                required=True,
            )
        ],
        entry_gate_enabled=True,
        min_trend_score=90.0,
        min_strategy_confirmation=60.0,
    )
    features = replace(_features(), price_vs_vwap_pct=0.01)

    score = evaluate_strategy_profile(
        profile,
        features,
        {"bullish_score": 0.8, "bearish_score": 0.1, "consensus_strength": 0.75},
    )

    assert score.direction == "bullish"
    assert score.score == 100.0
    assert score.passed is True


def test_vwap_rules_work_on_5m_and_15m_timeframes() -> None:
    profile = StrategyProfile(
        trend_rules=[
            TrendRuleConfig(id="five_min_vwap", timeframe="5m", indicator="vwap", weight=50.0, required=True),
            TrendRuleConfig(id="fifteen_min_vwap", timeframe="15m", indicator="vwap", weight=50.0, required=True),
        ],
        entry_gate_enabled=True,
        min_trend_score=90.0,
        min_strategy_confirmation=60.0,
    )
    features = replace(
        _features(),
        technical_5m=replace(_features().technical_5m, price_vs_vwap_pct=-0.2),
        technical_15m=replace(_features().technical_15m, price_vs_vwap_pct=-0.1),
    )

    score = evaluate_strategy_profile(
        profile,
        features,
        {"bullish_score": 0.1, "bearish_score": 0.8, "consensus_strength": 0.75},
    )

    assert score.direction == "bearish"
    assert score.passed is True
    assert [item.timeframe for item in score.indicators] == ["5m", "15m"]


def test_strategy_profile_gate_rejects_low_score_when_enabled() -> None:
    profile = StrategyProfile(
        entry_gate_enabled=True,
        min_trend_score=90.0,
        min_strategy_confirmation=95.0,
    )
    score = evaluate_strategy_profile(
        profile,
        _features(),
        {"bullish_score": 0.6, "bearish_score": 0.1, "consensus_strength": 0.55},
    )
    recommendation = TradeRecommendation(
        symbol="NIFTY",
        strategy=Strategy.FUTURES_MOMENTUM,
        direction=Bias.BULLISH,
        legs=[],
        confidence=70.0,
        risk_level=RiskLevel.MODERATE,
        position_size=0.0,
        reasons=[],
        agent_consensus={},
    )

    gated = apply_strategy_profile_gate(recommendation, score)

    assert "Strategy profile trend gate did not pass." not in gated.rejected_reasons


def test_zero_strategy_confirmation_uses_trend_only_direction() -> None:
    profile = StrategyProfile(
        trend_rules=[
            TrendRuleConfig(
                id="one_min_vwap",
                timeframe="1m",
                indicator="vwap",
                weight=100.0,
                required=True,
            )
        ],
        entry_gate_enabled=True,
        min_trend_score=90.0,
        min_strategy_confirmation=0.0,
    )
    score = evaluate_strategy_profile(
        profile,
        replace(_features(), price_vs_vwap_pct=-0.01),
        {"bullish_score": 1.0, "bearish_score": 0.0, "consensus_strength": 1.0},
    )
    recommendation = TradeRecommendation(
        symbol="BTCUSD",
        strategy=Strategy.CRYPTO_PERPETUAL_MOMENTUM,
        direction=Bias.BULLISH,
        legs=[],
        confidence=95.0,
        risk_level=RiskLevel.MODERATE,
        position_size=0.0,
        reasons=[],
        agent_consensus={"StrategyProfile": "bullish"},
        execution_mode="PAPER_CRYPTO",
        rejected_reasons=[
            "Legacy entry thresholds not met: consensus >= 0.70, directional score >= 0.60, and confidence >= 70.0 are required.",
        ],
    )

    gated = apply_strategy_profile_gate(recommendation, score)

    assert score.strategy_confirmation_required is False
    assert gated.direction == Bias.BEARISH
    assert gated.legs[0].side == "SELL"
    assert "Strategy profile trend direction conflicts with strategy profile direction." not in gated.rejected_reasons
    assert not any("Legacy entry thresholds" in reason for reason in gated.rejected_reasons)


def test_risk_gate_uses_dynamic_minimum_confidence() -> None:
    recommendation = TradeRecommendation(
        symbol="NIFTY",
        strategy=Strategy.FUTURES_MOMENTUM,
        direction=Bias.BULLISH,
        legs=[],
        confidence=70.0,
        risk_level=RiskLevel.MODERATE,
        position_size=0.0,
        reasons=[],
        agent_consensus={},
    )

    rejected = RiskGate(min_trade_confidence=75.0).evaluate(recommendation)
    accepted_confidence = RiskGate(min_trade_confidence=65.0).evaluate(
        replace(recommendation, legs=[object()])
    )

    assert "Confidence is below the minimum trading threshold." in rejected.rejected_reasons
    assert accepted_confidence.approved is True


def test_exit_rule_uses_selected_exit_strategy() -> None:
    report = MarkToMarketReport(
        total_unrealized_pnl=10.0,
        positions=[
            PositionMark(
                position_id="position-1",
                symbol="NIFTY",
                strategy="futures_momentum",
                unrealized_pnl=10.0,
                legs=[],
            )
        ],
        errors={},
    )
    context = ExitSignalContext(
        direction="bullish",
        technical_history_count=10,
        entry_technical_history_count=1,
        ema_fast=99.0,
        ema_slow=100.0,
        previous_ema_fast=101.0,
        previous_ema_slow=100.0,
        supertrend_direction="bearish",
    )

    fixed = ExitRuleEngine(
        ExitRuleConfig(stop_loss=50, target=100, exit_strategy="fixed")
    ).evaluate(report, {"position-1": context})
    supertrend = ExitRuleEngine(
        ExitRuleConfig(
            stop_loss=50,
            target=100,
            exit_strategy="supertrend_reversal",
        )
    ).evaluate(report, {"position-1": context})

    assert fixed.decisions[0].action == "HOLD"
    assert supertrend.decisions[0].action == "CLOSE"
    assert supertrend.decisions[0].reason == "supertrend_reversal_exit_after_9_bars"

