from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import Any

from trading_ai.models import Bias, FeatureSet, MarketContext, TradeRecommendation
from trading_ai.strategy_profile import EntryExecutionConfig, StrategyProfileScore


@dataclass(frozen=True)
class EntryCandidate:
    price: float
    reason: str
    source: str


@dataclass(frozen=True)
class EntryExecutionPlan:
    mode: str
    status: str
    side: str
    signal_price: float | None
    planned_entry_price: float | None
    reason: str
    timeout_candles: int
    fallback: str
    min_score_while_waiting: float
    max_pullback_value: float
    max_pullback_unit: str
    candidates: list[EntryCandidate]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def attach_entry_execution_plan(
    recommendation: TradeRecommendation,
    *,
    config: EntryExecutionConfig,
    context: MarketContext,
    features: FeatureSet,
    profile_score: StrategyProfileScore,
) -> TradeRecommendation:
    plan = plan_entry_execution(
        config=config,
        recommendation=recommendation,
        context=context,
        features=features,
        profile_score=profile_score,
    )
    reasons = [*recommendation.reasons, _summary_reason(plan)]
    return replace(
        recommendation,
        reasons=reasons,
        entry_execution_plan=plan.to_dict(),
    )


def plan_entry_execution(
    *,
    config: EntryExecutionConfig,
    recommendation: TradeRecommendation,
    context: MarketContext,
    features: FeatureSet,
    profile_score: StrategyProfileScore,
) -> EntryExecutionPlan:
    signal_price = _positive_float(context.snapshot.last_price)
    side = _side(recommendation)
    base = {
        "mode": config.mode,
        "side": side,
        "signal_price": signal_price,
        "timeout_candles": config.timeout_candles,
        "fallback": config.fallback,
        "min_score_while_waiting": config.min_score_while_waiting,
        "max_pullback_value": config.max_pullback_value,
        "max_pullback_unit": config.max_pullback_unit,
    }
    if not config.enabled:
        return EntryExecutionPlan(
            **base,
            status="disabled",
            planned_entry_price=signal_price,
            reason="Entry execution planning is disabled; approved trade can use the normal execution path.",
            candidates=[],
        )

    if (
        not recommendation.approved
        or recommendation.direction not in {Bias.BULLISH, Bias.BEARISH}
        or signal_price is None
    ):
        return EntryExecutionPlan(
            **base,
            status="not_applicable",
            planned_entry_price=None,
            reason="Entry planning skipped because trade is not approved or price is unavailable.",
            candidates=[],
        )

    if _should_enter_market(config, recommendation, profile_score):
        return EntryExecutionPlan(
            **base,
            status="market_ready",
            planned_entry_price=signal_price,
            reason="Entry mode selects immediate market-style paper entry.",
            candidates=[],
        )

    candidates = _bounded_candidates(
        _candidates(config, recommendation.direction, signal_price, context, features),
        direction=recommendation.direction,
        signal_price=signal_price,
        max_pullback=_max_pullback(config, signal_price, features),
    )
    selected = _select_candidate(recommendation.direction, signal_price, candidates)
    if selected is None:
        return EntryExecutionPlan(
            **base,
            status="waiting_no_price",
            planned_entry_price=None,
            reason="No pullback/liquidity candidate is within the configured max pullback.",
            candidates=candidates,
        )
    return EntryExecutionPlan(
        **base,
        status="waiting",
        planned_entry_price=round(selected.price, 8),
        reason=selected.reason,
        candidates=candidates,
    )


def _should_enter_market(
    config: EntryExecutionConfig,
    recommendation: TradeRecommendation,
    profile_score: StrategyProfileScore,
) -> bool:
    if config.mode == "market":
        return True
    if config.mode != "hybrid":
        return False
    urgency_score = max(
        float(recommendation.confidence or 0.0),
        float(profile_score.score or 0.0),
    )
    return urgency_score >= 85.0


def _candidates(
    config: EntryExecutionConfig,
    direction: Bias,
    signal_price: float,
    context: MarketContext,
    features: FeatureSet,
) -> list[EntryCandidate]:
    snapshot = context.snapshot
    buy = direction == Bias.BULLISH
    candidates: list[EntryCandidate] = []

    extreme = _positive_float(features.prior_range_low if buy else features.prior_range_high)
    if extreme is None:
        extreme = _positive_float(snapshot.low if buy else snapshot.high)
    _append_candidate(
        candidates,
        extreme,
        signal_price,
        buy=buy,
        reason="Previous low/current low pullback" if buy else "Previous high/current high pullback",
        source="price_extreme",
    )

    if config.use_vwap_pullback:
        _append_candidate(
            candidates,
            _positive_float(snapshot.vwap),
            signal_price,
            buy=buy,
            reason="VWAP pullback entry",
            source="vwap",
        )

    if config.use_ma_pullback or config.mode == "ma_pullback":
        for source, value in (
            ("ema_21", features.ema_21),
            ("ema_slow", features.ema_slow),
            ("ema_9", features.ema_9),
        ):
            _append_candidate(
                candidates,
                _positive_float(value),
                signal_price,
                buy=buy,
                reason=f"Moving-average pullback entry at {source}",
                source=source,
            )

    if config.use_liquidity_pullback or config.mode == "limit_at_liquidity":
        liquidity = (
            features.strongest_bid_liquidity_strike
            if buy
            else features.strongest_ask_liquidity_strike
        )
        _append_candidate(
            candidates,
            _positive_float(liquidity),
            signal_price,
            buy=buy,
            reason="Liquidity reference pullback entry",
            source="liquidity",
        )

    return candidates


def _append_candidate(
    candidates: list[EntryCandidate],
    price: float | None,
    signal_price: float,
    *,
    buy: bool,
    reason: str,
    source: str,
) -> None:
    if price is None:
        return
    if buy and price > signal_price:
        return
    if not buy and price < signal_price:
        return
    candidates.append(EntryCandidate(price=round(price, 8), reason=reason, source=source))


def _bounded_candidates(
    candidates: list[EntryCandidate],
    *,
    direction: Bias,
    signal_price: float,
    max_pullback: float,
) -> list[EntryCandidate]:
    if max_pullback <= 0:
        return [item for item in candidates if item.price == signal_price]
    if direction == Bias.BULLISH:
        floor = signal_price - max_pullback
        return [item for item in candidates if item.price >= floor]
    ceiling = signal_price + max_pullback
    return [item for item in candidates if item.price <= ceiling]


def _select_candidate(
    direction: Bias,
    signal_price: float,
    candidates: list[EntryCandidate],
) -> EntryCandidate | None:
    if not candidates:
        return None
    if direction == Bias.BULLISH:
        return min(candidates, key=lambda item: (item.price, abs(signal_price - item.price)))
    return max(candidates, key=lambda item: (item.price, -abs(signal_price - item.price)))


def _max_pullback(
    config: EntryExecutionConfig,
    signal_price: float,
    features: FeatureSet,
) -> float:
    value = max(float(config.max_pullback_value), 0.0)
    if config.max_pullback_unit == "percent":
        return signal_price * value / 100.0
    if config.max_pullback_unit == "atr":
        return value * float(features.atr or 0.0)
    return value


def _positive_float(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _side(recommendation: TradeRecommendation) -> str:
    if recommendation.direction == Bias.BULLISH:
        return "BUY"
    if recommendation.direction == Bias.BEARISH:
        return "SELL"
    return "NONE"


def _summary_reason(plan: EntryExecutionPlan) -> str:
    if plan.planned_entry_price is None:
        return f"Entry execution plan={plan.status}: {plan.reason}"
    return (
        f"Entry execution plan={plan.status}: signal={plan.signal_price}, "
        f"planned={plan.planned_entry_price}; {plan.reason}"
    )
