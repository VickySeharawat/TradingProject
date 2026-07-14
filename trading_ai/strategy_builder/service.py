from __future__ import annotations

from datetime import datetime
from typing import Any


def strategy_builder_rule_values(
    definition: dict[str, Any],
    intelligence: dict[str, Any],
    profile_score: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    indicators = profile_score.get("indicators") or []
    features = intelligence.get("features") or {}
    result: dict[str, dict[str, Any]] = {}
    for rule in iter_strategy_builder_rules(definition.get("condition_groups") or definition.get("groups") or []):
        if rule.get("type") == "market_condition":
            result[str(rule["id"])] = strategy_builder_market_rule_value(
                rule,
                features,
                captured_at=str(intelligence.get("captured_at") or ""),
            )
            continue
        if rule.get("type") == "indicator_condition":
            match = next(
                (
                    row
                    for row in indicators
                    if row.get("timeframe") == rule.get("timeframe")
                    and row.get("indicator") == rule.get("indicator")
                ),
                None,
            )
            if match and match.get("available"):
                result[str(rule["id"])] = {
                    "direction": match.get("direction"),
                    "score": match.get("score"),
                    "reason": match.get("reason"),
                    "is_stale": False,
                }
    return result


def iter_strategy_builder_rules(groups: list[dict[str, Any]]):
    for group in groups:
        yield from group.get("rules") or []
        yield from iter_strategy_builder_rules(group.get("children") or [])


def strategy_builder_market_rule_value(
    rule: dict[str, Any],
    features: dict[str, Any],
    *,
    captured_at: str,
) -> dict[str, Any]:
    metric = str(rule.get("metric") or "")
    metric_values = dict(features)
    if metric_values.get("spread_pct") is None:
        metric_values["spread_pct"] = spread_pct(
            metric_values.get("best_bid"),
            metric_values.get("best_ask"),
        )
    metric_values["funding_rate_abs"] = abs_or_none(metric_values.get("funding_rate"))
    metric_values["basis_abs"] = abs_or_none(metric_values.get("basis_pct"))
    metric_values["trade_flow_imbalance_abs"] = abs_or_none(metric_values.get("trade_flow_imbalance"))
    metric_values["liquidation_notional"] = (
        float(metric_values.get("long_liquidation_notional") or 0.0)
        + float(metric_values.get("short_liquidation_notional") or 0.0)
    )
    status = str(metric_values.get("exchange_status") or "").strip().lower()
    metric_values["system_degraded"] = (
        status not in {"", "normal", "operational", "ok", "active"}
        if status
        else None
    )
    metric_values["stale_data_seconds"] = stale_seconds(captured_at)
    value = metric_values.get(metric)
    available = value is not None
    return {
        "available": available,
        "value": value,
        "metric": metric,
        "reason": f"{metric}={value}" if available else f"{metric} is unavailable.",
        "is_stale": False,
    }


def abs_or_none(value: Any) -> float | None:
    try:
        return abs(float(value))
    except (TypeError, ValueError):
        return None


def spread_pct(best_bid: Any, best_ask: Any) -> float | None:
    try:
        bid = float(best_bid)
        ask = float(best_ask)
    except (TypeError, ValueError):
        return None
    midpoint = (bid + ask) / 2.0
    if midpoint <= 0:
        return None
    return abs(ask - bid) / midpoint * 100.0


def stale_seconds(captured_at: str) -> float | None:
    if not captured_at:
        return None
    try:
        captured = datetime.fromisoformat(captured_at)
        now = datetime.now(captured.tzinfo) if captured.tzinfo else datetime.now()
        return max((now - captured).total_seconds(), 0.0)
    except ValueError:
        return None
