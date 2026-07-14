from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
import json
from pathlib import Path
from typing import Any

from trading_ai.models import (
    Bias,
    FeatureSet,
    RiskLevel,
    Strategy,
    TimeframeTechnicalFeatures,
    TradeLeg,
    TradeRecommendation,
)


TIMEFRAMES = ("1m", "5m", "15m")
INDICATORS = (
    "vwap",
    "ema_9_21",
    "ema_fast_slow",
    "supertrend",
    "macd",
    "rsi",
    "cpr",
    "range_breakout",
)
EXIT_STRATEGIES = (
    "fixed",
    "atr_trailing",
    "supertrend_reversal",
    "ema_reversal",
    "vwap_reclaim_loss",
    "hh_ll_break",
    "order_block_invalidation",
)
ENTRY_MODES = (
    "market",
    "limit_at_liquidity",
    "vwap_pullback",
    "ma_pullback",
    "hybrid",
)
PULLBACK_UNITS = ("rupees", "percent", "atr")
ENTRY_FALLBACKS = ("skip", "market_after_timeout", "reevaluate")


@dataclass(frozen=True)
class RiskLimitConfig:
    stop_loss: float = 1000.0
    target: float = 2000.0
    max_position_value: float = 10000.0
    max_loss_per_trade: float = 1000.0
    max_daily_loss: float = 3000.0
    max_open_positions: int = 3
    max_positions_per_symbol: int = 1
    max_open_risk: float = 3000.0
    max_average_reentries: int = 1
    max_trades_per_day: int = 5
    min_risk_reward: float = 1.5
    max_spread_pct: float = 0.2
    max_slippage_pct: float = 0.1
    max_stale_data_seconds: float = 30.0


@dataclass(frozen=True)
class ExitStrategyConfig:
    name: str = "fixed"
    timeframe: str = "1m"
    risk_reward_mode: str = "fixed"
    parameters: dict[str, float] = field(
        default_factory=lambda: {
            "atr_stop_multiplier": 2.0,
            "atr_target_multiplier": 3.0,
            "min_hold_bars": 5.0,
        }
    )


@dataclass(frozen=True)
class EntryExecutionConfig:
    enabled: bool = False
    mode: str = "market"
    use_liquidity_pullback: bool = True
    use_vwap_pullback: bool = True
    use_ma_pullback: bool = True
    max_pullback_value: float = 0.25
    max_pullback_unit: str = "percent"
    timeout_candles: int = 5
    fallback: str = "skip"
    min_score_while_waiting: float = 70.0


@dataclass(frozen=True)
class TrendRuleConfig:
    id: str = ""
    enabled: bool = True
    timeframe: str = "1m"
    indicator: str = "ema_9_21"
    weight: float = 100.0
    required: bool = False


@dataclass(frozen=True)
class StrategyProfile:
    name: str = "Default Unified Profile"
    market: str = "shared"
    timeframes: list[str] = field(default_factory=lambda: ["1m", "5m", "15m"])
    trend_indicators: list[str] = field(
        default_factory=lambda: ["ema_9_21", "supertrend", "macd"]
    )
    timeframe_weights: dict[str, float] = field(
        default_factory=lambda: {"1m": 0.40, "5m": 0.35, "15m": 0.25}
    )
    indicator_weights: dict[str, float] = field(
        default_factory=lambda: {
            "vwap": 0.10,
            "ema_9_21": 0.25,
            "ema_fast_slow": 0.20,
            "supertrend": 0.25,
            "macd": 0.15,
            "rsi": 0.10,
            "cpr": 0.10,
            "range_breakout": 0.10,
        }
    )
    trend_rules: list[TrendRuleConfig] = field(
        default_factory=lambda: [
            TrendRuleConfig(id="rule_1m_ema_9_21", timeframe="1m", indicator="ema_9_21", weight=40.0),
            TrendRuleConfig(id="rule_5m_supertrend", timeframe="5m", indicator="supertrend", weight=35.0),
            TrendRuleConfig(id="rule_15m_macd", timeframe="15m", indicator="macd", weight=25.0),
        ]
    )
    min_trend_score: float = 60.0
    min_strategy_confirmation: float = 0.0
    entry_gate_enabled: bool = False
    entry_execution: EntryExecutionConfig = field(default_factory=EntryExecutionConfig)
    exit_strategy: ExitStrategyConfig = field(default_factory=ExitStrategyConfig)
    risk_limits: RiskLimitConfig = field(default_factory=RiskLimitConfig)


@dataclass(frozen=True)
class IndicatorScore:
    timeframe: str
    indicator: str
    direction: str
    score: float
    available: bool
    reason: str


@dataclass(frozen=True)
class StrategyProfileScore:
    profile_name: str
    direction: str
    score: float
    strategy_confirmation: float
    entry_gate_enabled: bool
    passed: bool
    reasons: list[str]
    indicators: list[IndicatorScore]
    exit_strategy: ExitStrategyConfig
    risk_limits: RiskLimitConfig
    min_strategy_confirmation: float = 0.0
    strategy_confirmation_required: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class StrategyProfileStore:
    def __init__(self, file_path: str = "data/strategy_profiles.json") -> None:
        self.file_path = Path(file_path)

    def load(self) -> dict[str, Any]:
        if not self.file_path.exists():
            payload = default_strategy_profiles_payload()
            self.save(payload)
            return payload
        try:
            payload = json.loads(self.file_path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid strategy profile config: {exc}") from exc
        return normalize_strategy_profiles_payload(payload)

    def save(self, payload: dict[str, Any]) -> dict[str, Any]:
        normalized = normalize_strategy_profiles_payload(payload)
        self.file_path.parent.mkdir(parents=True, exist_ok=True)
        self.file_path.write_text(
            json.dumps(normalized, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        return normalized

    def active_profile(self, market: str = "shared") -> StrategyProfile:
        payload = self.load()
        active_by_market = payload.get("active_profiles") or {}
        active_name = str(
            active_by_market.get(market)
            if isinstance(active_by_market, dict)
            else ""
        ) or str(payload.get("active_profile") or "shared_default")
        profiles = payload.get("profiles", {})
        selected = (
            profiles.get(active_name)
            or profiles.get("shared_default")
            or profiles.get("default")
            or {}
        )
        profile = profile_from_dict(selected)
        if profile.market not in {"shared", market}:
            shared = next(
                (
                    profile_from_dict(item)
                    for item in profiles.values()
                    if str(item.get("market", "shared")) == "shared"
                ),
                StrategyProfile(),
            )
            return shared
        return profile


def default_strategy_profiles_payload() -> dict[str, Any]:
    return {
        "active_profile": "shared_default",
        "active_profiles": {
            "nse": "nse_default",
            "crypto": "crypto_default",
            "shared": "shared_default",
        },
        "profiles": {
            "shared_default": asdict(
                replace(StrategyProfile(), name="Shared Unified Profile", market="shared")
            ),
            "nse_default": asdict(
                replace(StrategyProfile(), name="NSE Unified Profile", market="nse")
            ),
            "crypto_default": asdict(
                replace(StrategyProfile(), name="Crypto Unified Profile", market="crypto")
            ),
        },
        "options": {
            "timeframes": list(TIMEFRAMES),
            "indicators": list(INDICATORS),
            "exit_strategies": list(EXIT_STRATEGIES),
            "entry_modes": list(ENTRY_MODES),
            "pullback_units": list(PULLBACK_UNITS),
            "entry_fallbacks": list(ENTRY_FALLBACKS),
        },
    }


def normalize_strategy_profiles_payload(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Strategy profile payload must be an object.")
    profiles_in = payload.get("profiles")
    if not isinstance(profiles_in, dict) or not profiles_in:
        profiles_in = default_strategy_profiles_payload()["profiles"]
    profiles = {
        str(key): asdict(profile_from_dict(value))
        for key, value in profiles_in.items()
        if isinstance(value, dict)
    }
    if not profiles:
        profiles = default_strategy_profiles_payload()["profiles"]
    profiles = _ensure_market_profiles(profiles)
    active = str(payload.get("active_profile") or "default")
    if active not in profiles:
        active = "shared_default" if "shared_default" in profiles else next(iter(profiles))
    active_profiles_in = payload.get("active_profiles")
    active_profiles = (
        {str(key): str(value) for key, value in active_profiles_in.items()}
        if isinstance(active_profiles_in, dict)
        else {}
    )
    for market in ("nse", "crypto", "shared"):
        active_profiles[market] = _active_key_for_market(
            market,
            profiles,
            preferred=active_profiles.get(market),
            fallback=active,
        )
    return {
        "active_profile": active,
        "active_profiles": active_profiles,
        "profiles": profiles,
        "options": {
            "timeframes": list(TIMEFRAMES),
            "indicators": list(INDICATORS),
            "exit_strategies": list(EXIT_STRATEGIES),
            "entry_modes": list(ENTRY_MODES),
            "pullback_units": list(PULLBACK_UNITS),
            "entry_fallbacks": list(ENTRY_FALLBACKS),
        },
    }


def _ensure_market_profiles(
    profiles: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    result = dict(profiles)
    markets = {
        str(profile.get("market", "shared"))
        for profile in result.values()
        if isinstance(profile, dict)
    }
    defaults = default_strategy_profiles_payload()["profiles"]
    if "shared" not in markets and "shared_default" not in result:
        result["shared_default"] = defaults["shared_default"]
    if "nse" not in markets and "nse_default" not in result:
        result["nse_default"] = defaults["nse_default"]
    if "crypto" not in markets and "crypto_default" not in result:
        result["crypto_default"] = defaults["crypto_default"]
    return result


def _active_key_for_market(
    market: str,
    profiles: dict[str, dict[str, Any]],
    *,
    preferred: str | None = None,
    fallback: str | None = None,
) -> str:
    if preferred in profiles and str(profiles[preferred].get("market", "shared")) in {
        market,
        "shared",
    }:
        return preferred
    if fallback in profiles and str(profiles[fallback].get("market", "shared")) in {
        market,
        "shared",
    }:
        return fallback
    exact = [
        key
        for key, profile in profiles.items()
        if str(profile.get("market", "shared")) == market
    ]
    if exact:
        return exact[0]
    shared = [
        key
        for key, profile in profiles.items()
        if str(profile.get("market", "shared")) == "shared"
    ]
    if shared:
        return shared[0]
    return next(iter(profiles))


def profile_from_dict(payload: dict[str, Any]) -> StrategyProfile:
    base = StrategyProfile()
    timeframes = _valid_strings(payload.get("timeframes"), TIMEFRAMES, base.timeframes)
    indicators = _valid_strings(
        payload.get("trend_indicators"),
        INDICATORS,
        base.trend_indicators,
    )
    trend_rules = _trend_rules_from_payload(
        payload.get("trend_rules"),
        timeframes=timeframes,
        indicators=indicators,
        timeframe_weights=_float_weights(
            payload.get("timeframe_weights"),
            TIMEFRAMES,
            base.timeframe_weights,
        ),
        indicator_weights=_float_weights(
            payload.get("indicator_weights"),
            INDICATORS,
            base.indicator_weights,
        ),
        default=base.trend_rules,
    )
    exit_payload = payload.get("exit_strategy") or {}
    entry_payload = payload.get("entry_execution") or {}
    risk_payload = payload.get("risk_limits") or {}
    return replace(
        base,
        name=str(payload.get("name") or base.name),
        market=str(payload.get("market") or base.market),
        timeframes=timeframes,
        trend_indicators=indicators,
        timeframe_weights=_float_weights(
            payload.get("timeframe_weights"),
            TIMEFRAMES,
            base.timeframe_weights,
        ),
        indicator_weights=_float_weights(
            payload.get("indicator_weights"),
            INDICATORS,
            base.indicator_weights,
        ),
        trend_rules=trend_rules,
        min_trend_score=_bounded_float(
            payload.get("min_trend_score"),
            base.min_trend_score,
            minimum=0.0,
            maximum=100.0,
        ),
        min_strategy_confirmation=_bounded_float(
            payload.get("min_strategy_confirmation"),
            base.min_strategy_confirmation,
            minimum=0.0,
            maximum=100.0,
        ),
        entry_gate_enabled=_bool_value(
            payload.get("entry_gate_enabled"),
            base.entry_gate_enabled,
        ),
        entry_execution=EntryExecutionConfig(
            enabled=_bool_value(
                entry_payload.get("enabled"),
                base.entry_execution.enabled,
            ),
            mode=(
                str(entry_payload.get("mode"))
                if entry_payload.get("mode") in ENTRY_MODES
                else base.entry_execution.mode
            ),
            use_liquidity_pullback=_bool_value(
                entry_payload.get(
                    "use_liquidity_pullback",
                ),
                base.entry_execution.use_liquidity_pullback,
            ),
            use_vwap_pullback=_bool_value(
                entry_payload.get(
                    "use_vwap_pullback",
                ),
                base.entry_execution.use_vwap_pullback,
            ),
            use_ma_pullback=_bool_value(
                entry_payload.get(
                    "use_ma_pullback",
                ),
                base.entry_execution.use_ma_pullback,
            ),
            max_pullback_value=_bounded_float(
                entry_payload.get("max_pullback_value"),
                base.entry_execution.max_pullback_value,
                minimum=0.0,
            ),
            max_pullback_unit=(
                str(entry_payload.get("max_pullback_unit"))
                if entry_payload.get("max_pullback_unit") in PULLBACK_UNITS
                else base.entry_execution.max_pullback_unit
            ),
            timeout_candles=int(
                _bounded_float(
                    entry_payload.get("timeout_candles"),
                    base.entry_execution.timeout_candles,
                    minimum=1.0,
                )
            ),
            fallback=(
                str(entry_payload.get("fallback"))
                if entry_payload.get("fallback") in ENTRY_FALLBACKS
                else base.entry_execution.fallback
            ),
            min_score_while_waiting=_bounded_float(
                entry_payload.get("min_score_while_waiting"),
                base.entry_execution.min_score_while_waiting,
                minimum=0.0,
                maximum=100.0,
            ),
        ),
        exit_strategy=ExitStrategyConfig(
            name=(
                str(exit_payload.get("name"))
                if exit_payload.get("name") in EXIT_STRATEGIES
                else base.exit_strategy.name
            ),
            timeframe=(
                str(exit_payload.get("timeframe"))
                if exit_payload.get("timeframe") in TIMEFRAMES
                else base.exit_strategy.timeframe
            ),
            risk_reward_mode=str(
                exit_payload.get("risk_reward_mode")
                or base.exit_strategy.risk_reward_mode
            ),
            parameters={
                key: _bounded_float(value, default=0.0, minimum=0.0)
                for key, value in (
                    exit_payload.get("parameters")
                    or base.exit_strategy.parameters
                ).items()
            },
        ),
        risk_limits=RiskLimitConfig(
            stop_loss=_bounded_float(risk_payload.get("stop_loss"), base.risk_limits.stop_loss, minimum=0.0),
            target=_bounded_float(risk_payload.get("target"), base.risk_limits.target, minimum=0.0),
            max_position_value=_bounded_float(risk_payload.get("max_position_value"), base.risk_limits.max_position_value, minimum=0.0),
            max_loss_per_trade=_bounded_float(risk_payload.get("max_loss_per_trade"), base.risk_limits.max_loss_per_trade, minimum=0.0),
            max_daily_loss=_bounded_float(risk_payload.get("max_daily_loss"), base.risk_limits.max_daily_loss, minimum=0.0),
            max_open_positions=int(_bounded_float(risk_payload.get("max_open_positions"), base.risk_limits.max_open_positions, minimum=1.0)),
            max_positions_per_symbol=int(_bounded_float(risk_payload.get("max_positions_per_symbol"), base.risk_limits.max_positions_per_symbol, minimum=1.0)),
            max_open_risk=_bounded_float(risk_payload.get("max_open_risk"), base.risk_limits.max_open_risk, minimum=0.0),
            max_average_reentries=int(_bounded_float(risk_payload.get("max_average_reentries"), base.risk_limits.max_average_reentries, minimum=0.0)),
            max_trades_per_day=int(_bounded_float(risk_payload.get("max_trades_per_day"), base.risk_limits.max_trades_per_day, minimum=1.0)),
            min_risk_reward=_bounded_float(risk_payload.get("min_risk_reward"), base.risk_limits.min_risk_reward, minimum=0.0),
            max_spread_pct=_bounded_float(risk_payload.get("max_spread_pct"), base.risk_limits.max_spread_pct, minimum=0.0),
            max_slippage_pct=_bounded_float(risk_payload.get("max_slippage_pct"), base.risk_limits.max_slippage_pct, minimum=0.0),
            max_stale_data_seconds=_bounded_float(risk_payload.get("max_stale_data_seconds"), base.risk_limits.max_stale_data_seconds, minimum=0.0),
        ),
    )


def evaluate_strategy_profile(
    profile: StrategyProfile,
    features: FeatureSet,
    external_context: dict[str, Any] | None = None,
) -> StrategyProfileScore:
    indicators: list[IndicatorScore] = []
    evaluated_rules: list[tuple[TrendRuleConfig, IndicatorScore]] = []
    bullish = bearish = available_weight = 0.0
    enabled_rules = [rule for rule in profile.trend_rules if rule.enabled]
    required_failures: list[str] = []
    for rule in enabled_rules:
        weight = max(float(rule.weight), 0.0)
        if weight <= 0:
            continue
        score = _score_indicator(rule.timeframe, rule.indicator, features)
        indicators.append(score)
        evaluated_rules.append((rule, score))
        if not score.available:
            if rule.required:
                required_failures.append(
                    f"Required {rule.timeframe} {rule.indicator} unavailable: {score.reason}"
                )
            continue
        available_weight += weight
        contribution = weight * score.score
        if score.direction == "bullish":
            bullish += contribution
        elif score.direction == "bearish":
            bearish += contribution

    total_directional = bullish + bearish
    direction = (
        "bullish" if bullish > bearish else "bearish" if bearish > bullish else "neutral"
    )
    trend_score = (
        abs(bullish - bearish) / available_weight * 100.0
        if available_weight > 0
        else 0.0
    )
    strategy_mode = "strategy_only"
    reasons = [
        f"Strategy profile {profile.name} score={trend_score:.1f} direction={direction}.",
        "Strategy rules own entry direction.",
        f"Exit strategy={profile.exit_strategy.name}; RR mode={profile.exit_strategy.risk_reward_mode}.",
        f"Decision mode={strategy_mode}.",
    ]
    passed = True
    required_rules_evaluated = [
        (rule, score)
        for rule, score in evaluated_rules
        if rule.required and score.available
    ]
    if profile.entry_gate_enabled:
        if trend_score < profile.min_trend_score:
            passed = False
            reasons.append(
                f"Trend score below profile minimum {profile.min_trend_score:.1f}."
            )
        for rule, score in evaluated_rules:
            if not rule.required:
                continue
            if not score.available:
                continue
            if direction not in {"bullish", "bearish"} or score.direction != direction:
                required_failures.append(
                    f"Required {rule.timeframe} {rule.indicator} is {score.direction}, not {direction}."
                )
        if required_failures:
            passed = False
            reasons.extend(required_failures)
    return StrategyProfileScore(
        profile_name=profile.name,
        direction=direction,
        score=round(trend_score, 2),
        strategy_confirmation=round(trend_score, 2),
        entry_gate_enabled=profile.entry_gate_enabled,
        passed=passed,
        reasons=reasons,
        indicators=indicators,
        exit_strategy=profile.exit_strategy,
        risk_limits=profile.risk_limits,
        min_strategy_confirmation=profile.min_strategy_confirmation,
        strategy_confirmation_required=False,
    )


def apply_strategy_profile_gate(
    recommendation: TradeRecommendation,
    profile_score: StrategyProfileScore,
) -> TradeRecommendation:
    reasons = [*recommendation.reasons, *profile_score.reasons]
    rejected = list(recommendation.rejected_reasons)
    if profile_score.entry_gate_enabled or profile_score.direction in {"bullish", "bearish"}:
        if not profile_score.passed:
            rejected.append("Strategy profile trend gate did not pass.")
        elif profile_score.direction in {
            "bullish",
            "bearish",
        }:
            recommendation = _trend_only_recommendation(recommendation, profile_score)
            rejected = _without_legacy_gate_rejections(rejected)
        elif (
            recommendation.direction in {Bias.BULLISH, Bias.BEARISH}
            and profile_score.direction in {"bullish", "bearish"}
            and profile_score.direction != recommendation.direction.value
        ):
            rejected.append(
                "Strategy profile trend direction conflicts with recommendation direction."
            )
    return replace(recommendation, reasons=reasons, rejected_reasons=rejected)


def _trend_only_recommendation(
    recommendation: TradeRecommendation,
    profile_score: StrategyProfileScore,
) -> TradeRecommendation:
    direction = Bias.BULLISH if profile_score.direction == "bullish" else Bias.BEARISH
    side = "BUY" if direction == Bias.BULLISH else "SELL"
    crypto = recommendation.execution_mode == "PAPER_CRYPTO"
    strategy = (
        Strategy.CRYPTO_PERPETUAL_MOMENTUM
        if crypto
        else recommendation.strategy
        if recommendation.strategy != Strategy.NO_TRADE
        else Strategy.FUTURES_MOMENTUM
    )
    leg_symbol = recommendation.symbol if crypto else f"{recommendation.symbol} FUT"
    confidence = max(float(recommendation.confidence or 0.0), float(profile_score.score))
    return replace(
        recommendation,
        strategy=strategy,
        direction=direction,
        legs=[TradeLeg(symbol=leg_symbol, side=side, quantity=1)],
        confidence=round(confidence, 2),
        risk_level=(
            recommendation.risk_level
            if confidence
            else RiskLevel.MODERATE
        ),
        agent_consensus={
            **recommendation.agent_consensus,
            "StrategyProfileTrend": profile_score.direction,
        },
        reasons=[
            *recommendation.reasons,
            "Strategy profile trend rules supplied the paper direction.",
        ],
    )


def _without_legacy_gate_rejections(rejected: list[str]) -> list[str]:
    legacy_gate_phrases = (
        "Legacy entry thresholds not met",
        "Multi-timeframe confirmation not met",
        "Required core engines did not fire",
        "Trend gateway did not fire",
    )
    return [
        reason
        for reason in rejected
        if not any(phrase in reason for phrase in legacy_gate_phrases)
    ]


def _score_indicator(
    timeframe: str,
    indicator: str,
    features: FeatureSet,
) -> IndicatorScore:
    tech = _technical_for_timeframe(timeframe, features)
    if indicator == "vwap":
        value = (
            features.price_vs_vwap_pct
            if timeframe == "1m"
            else tech.price_vs_vwap_pct
        )
        if value is None:
            return _unavailable(timeframe, indicator, f"{timeframe} VWAP data unavailable.")
        direction = "bullish" if value > 0 else "bearish" if value < 0 else "neutral"
        return IndicatorScore(timeframe, indicator, direction, _directional_score(direction), True, f"price_vs_vwap_pct={value:.3f}")
    if indicator in {"ema_9_21", "ema_fast_slow"}:
        fast = features.ema_9 if timeframe == "1m" and indicator == "ema_9_21" else tech.ema_fast
        slow = features.ema_21 if timeframe == "1m" and indicator == "ema_9_21" else tech.ema_slow
        if fast is None or slow is None:
            return _unavailable(timeframe, indicator, "EMA data unavailable.")
        direction = "bullish" if fast > slow else "bearish" if fast < slow else "neutral"
        return IndicatorScore(timeframe, indicator, direction, _directional_score(direction), True, f"fast={fast:.2f}, slow={slow:.2f}")
    if indicator == "supertrend":
        direction = features.supertrend_direction if timeframe == "1m" else tech.supertrend_direction
        if direction not in {"bullish", "bearish"}:
            return _unavailable(timeframe, indicator, "SuperTrend direction unavailable.")
        return IndicatorScore(timeframe, indicator, direction, 1.0, True, f"supertrend={direction}")
    if indicator == "macd":
        macd = features.macd if timeframe == "1m" else tech.macd
        signal = features.macd_signal if timeframe == "1m" else tech.macd_signal
        if macd is None or signal is None:
            return _unavailable(timeframe, indicator, "MACD data unavailable.")
        direction = "bullish" if macd > signal else "bearish" if macd < signal else "neutral"
        return IndicatorScore(timeframe, indicator, direction, _directional_score(direction), True, f"macd={macd:.3f}, signal={signal:.3f}")
    if indicator == "rsi":
        rsi = features.rsi if timeframe == "1m" else tech.rsi
        if rsi is None:
            return _unavailable(timeframe, indicator, "RSI data unavailable.")
        direction = "bullish" if rsi >= 55 else "bearish" if rsi <= 45 else "neutral"
        return IndicatorScore(timeframe, indicator, direction, _directional_score(direction), True, f"rsi={rsi:.2f}")
    if indicator == "cpr":
        if timeframe != "1m" or features.cpr_pivot is None:
            return _unavailable(timeframe, indicator, "CPR pivot unavailable.")
        price = _price_proxy(features)
        direction = "bullish" if price > features.cpr_pivot else "bearish" if price < features.cpr_pivot else "neutral"
        return IndicatorScore(timeframe, indicator, direction, _directional_score(direction), True, f"price_proxy={price:.2f}, cpr={features.cpr_pivot:.2f}")
    if indicator == "range_breakout":
        if features.range_breakout not in {"bullish", "bearish"}:
            return _unavailable(timeframe, indicator, "Range breakout unavailable.")
        return IndicatorScore(timeframe, indicator, features.range_breakout, 1.0, True, f"range_breakout={features.range_breakout}")
    return _unavailable(timeframe, indicator, "Unknown indicator.")


def score_strategy_indicator(
    timeframe: str,
    indicator: str,
    features: FeatureSet,
) -> IndicatorScore:
    """Public compatibility boundary used by the Strategy Builder registry."""
    return _score_indicator(timeframe, indicator, features)


def _technical_for_timeframe(
    timeframe: str,
    features: FeatureSet,
) -> TimeframeTechnicalFeatures:
    if timeframe == "5m":
        return features.technical_5m
    if timeframe == "15m":
        return features.technical_15m
    return TimeframeTechnicalFeatures(
        history_count=features.technical_history_count,
        ema_fast=features.ema_fast,
        ema_slow=features.ema_slow,
        previous_ema_fast=features.previous_ema_fast,
        previous_ema_slow=features.previous_ema_slow,
        rsi=features.rsi,
        macd=features.macd,
        macd_signal=features.macd_signal,
        atr=features.atr,
        supertrend_direction=features.supertrend_direction,
        price_vs_vwap_pct=features.price_vs_vwap_pct,
    )


def _price_proxy(features: FeatureSet) -> float:
    return float(features.previous_close or features.cpr_pivot or 0.0)


def _directional_score(direction: str) -> float:
    return 1.0 if direction in {"bullish", "bearish"} else 0.0


def _unavailable(timeframe: str, indicator: str, reason: str) -> IndicatorScore:
    return IndicatorScore(timeframe, indicator, "unavailable", 0.0, False, reason)


def _trend_rules_from_payload(
    value: Any,
    *,
    timeframes: list[str],
    indicators: list[str],
    timeframe_weights: dict[str, float],
    indicator_weights: dict[str, float],
    default: list[TrendRuleConfig],
) -> list[TrendRuleConfig]:
    if isinstance(value, list):
        rules: list[TrendRuleConfig] = []
        for index, raw in enumerate(value):
            if not isinstance(raw, dict):
                continue
            timeframe = str(raw.get("timeframe") or "")
            indicator = str(raw.get("indicator") or "")
            if timeframe not in TIMEFRAMES or indicator not in INDICATORS:
                continue
            rules.append(
                TrendRuleConfig(
                    id=str(raw.get("id") or f"rule_{index + 1}_{timeframe}_{indicator}"),
                    enabled=_bool_value(raw.get("enabled"), True),
                    timeframe=timeframe,
                    indicator=indicator,
                    weight=_bounded_float(raw.get("weight"), 100.0, minimum=0.0, maximum=100.0),
                    required=_bool_value(raw.get("required"), False),
                )
            )
        if rules:
            return rules

    legacy_rules: list[TrendRuleConfig] = []
    for timeframe in timeframes:
        for indicator in indicators:
            weight = (
                max(float(timeframe_weights.get(timeframe, 0.0)), 0.0)
                * max(float(indicator_weights.get(indicator, 0.0)), 0.0)
                * 100.0
            )
            if weight <= 0:
                continue
            legacy_rules.append(
                TrendRuleConfig(
                    id=f"rule_{timeframe}_{indicator}",
                    enabled=True,
                    timeframe=timeframe,
                    indicator=indicator,
                    weight=min(weight, 100.0),
                    required=False,
                )
            )
    return legacy_rules or list(default)


def _valid_strings(
    value: Any,
    allowed: tuple[str, ...],
    default: list[str],
) -> list[str]:
    if not isinstance(value, list):
        return list(default)
    selected = [str(item) for item in value if str(item) in allowed]
    return selected or list(default)


def _float_weights(
    value: Any,
    allowed: tuple[str, ...],
    default: dict[str, float],
) -> dict[str, float]:
    if not isinstance(value, dict):
        return dict(default)
    weights = dict(default)
    for key, raw in value.items():
        if str(key) in allowed:
            weights[str(key)] = _bounded_float(raw, weights.get(str(key), 0.0), minimum=0.0)
    return weights


def _bool_value(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return bool(default)
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"false", "0", "no", "off", "disabled"}:
            return False
        if normalized in {"true", "1", "yes", "on", "enabled"}:
            return True
    return bool(default)


def _bounded_float(
    value: Any,
    default: float,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        result = float(default)
    if minimum is not None:
        result = max(float(minimum), result)
    if maximum is not None:
        result = min(float(maximum), result)
    return result
