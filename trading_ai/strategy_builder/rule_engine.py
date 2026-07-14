from __future__ import annotations

from typing import Any

from dataclasses import replace

from trading_ai.models import Bias, FeatureSet, RiskLevel, Strategy, TradeLeg, TradeRecommendation
from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.strategy_builder.evidence import normalize_rule_evidence
from trading_ai.strategy_builder.dynamic_indicators import resample_completed
from trading_ai.strategy_builder.indicator_engine import IndicatorEngine
from trading_ai.strategy_builder.indicator_registry import IndicatorRegistry
from trading_ai.strategy_builder.price_conditions import evaluate_price_condition
from trading_ai.strategy_builder.schema import SCHEMA_VERSION, validate_strategy_definition
from trading_ai.strategy_builder.schema_v2 import SCHEMA_VERSION_V2, validate_strategy_definition_v2


def preview_strategy(
    definition: dict[str, Any],
    *,
    rule_values: dict[str, dict[str, Any]] | None = None,
    _validated: bool = False,
) -> dict[str, Any]:
    """Evaluate precomputed evidence. This function never executes an order."""
    if not _validated:
        _validate_definition(definition)
    values = rule_values or {}
    group_results = [_evaluate_group(group, values) for group in _definition_groups(definition) if group.get("enabled", True)]
    required_passed = all(row["required_passed"] for row in group_results)
    conditions_passed = all(row["passed"] for row in group_results)
    strategy_score = max((float(group.get("score", 0.0)) for group in group_results), default=0.0)
    passed = conditions_passed and required_passed
    reasons = [reason for group in group_results for reason in group["reasons"]]
    explainability = _build_explainability(definition, group_results, passed, reasons)
    return {
        "schema_version": definition["schema_version"],
        "strategy_id": definition["id"],
        "mode": "paper_preview",
        "decision": "ELIGIBLE" if passed else "BLOCKED",
        "direction": next((row["direction"] for row in group_results if row.get("direction") in {"bullish", "bearish"}), "neutral"),
        "strategy_score": round(strategy_score, 2),
        "passed": passed,
        "required_rules_passed": required_passed,
        "groups": group_results,
        "risk_policy": definition.get("risk_policy") or {},
        "order_preview": explainability["order_preview"],
        "explainability": explainability,
        "reasons": reasons or (["All configured conditions passed."] if passed else ["No executable evidence supplied."]),
        "execution_blocked": True,
    }


def apply_builder_preview_to_recommendation(
    recommendation: TradeRecommendation,
    preview: dict[str, Any],
) -> TradeRecommendation:
    reasons = [*recommendation.reasons, *preview.get("reasons", [])]
    rejected = list(recommendation.rejected_reasons)
    if not preview.get("passed"):
        rejected.append("Strategy Builder gate did not pass.")
        return replace(recommendation, reasons=reasons, rejected_reasons=rejected)
    direction_value = str(preview.get("direction") or "neutral")
    if direction_value not in {"bullish", "bearish"}:
        rejected.append("Strategy Builder produced no directional signal.")
        return replace(recommendation, reasons=reasons, rejected_reasons=rejected)
    direction = Bias(direction_value)
    removable = (
        "Legacy entry thresholds not met",
        "Multi-timeframe confirmation not met",
        "Required core engines did not fire",
        "Trend gateway did not fire",
    )
    rejected = [row for row in rejected if not any(phrase in row for phrase in removable)]
    crypto = recommendation.execution_mode == "PAPER_CRYPTO"
    confidence = max(
        float(recommendation.confidence or 0.0),
        float(preview.get("strategy_score") or 0.0),
        max((float(group.get("score", 0.0)) for group in preview.get("groups", [])), default=0.0),
    )
    return replace(
        recommendation,
        strategy=Strategy.CRYPTO_PERPETUAL_MOMENTUM if crypto else recommendation.strategy,
        direction=direction,
        legs=[TradeLeg(symbol=recommendation.symbol if crypto else f"{recommendation.symbol} FUT", side="BUY" if direction == Bias.BULLISH else "SELL", quantity=1)],
        confidence=round(confidence, 2),
        risk_level=recommendation.risk_level if confidence else RiskLevel.MODERATE,
        reasons=reasons,
        rejected_reasons=rejected,
        agent_consensus={**recommendation.agent_consensus, "StrategyBuilder": direction_value},
    )


def preview_strategy_from_features(
    definition: dict[str, Any],
    *,
    features: FeatureSet,
    registry: IndicatorRegistry | None = None,
) -> dict[str, Any]:
    """Compute registered indicator evidence, then use the common preview path."""
    indicator_registry = registry or IndicatorRegistry()
    evidence: dict[str, dict[str, Any]] = {}
    for rule in _iter_rules(_definition_groups(definition)):
        if rule.get("type") not in {"indicator_condition", "price_condition"}:
            continue
        raw = (
            {
                "available": False,
                "reason": "Price conditions require completed candle history.",
                "is_stale": False,
            }
            if rule.get("type") == "price_condition"
            else indicator_registry.evaluate(
                str(rule.get("indicator") or ""),
                timeframe=str(rule.get("timeframe") or "1m"),
                features=features,
            )
        )
        evidence[str(rule["id"])] = normalize_rule_evidence(raw, rule=rule, symbol=features.symbol)
    return preview_strategy(definition, rule_values=evidence)


def preview_strategy_from_candles(
    definition: dict[str, Any],
    *,
    candles: list[OhlcCandle],
    features: FeatureSet,
    registry: IndicatorRegistry | None = None,
) -> dict[str, Any]:
    """Evaluate parameterized completed-candle rules for the live paper path."""
    indicator_registry = registry or IndicatorRegistry()
    indicator_engine = IndicatorEngine()
    evidence: dict[str, dict[str, Any]] = {}
    for rule in _iter_rules(_definition_groups(definition)):
        if rule.get("type") not in {"indicator_condition", "price_condition"}:
            continue
        timeframe = str(rule.get("timeframe") or "1m")
        if rule.get("type") == "price_condition":
            timeframe = str(rule.get("timeframe") or "1m")
            candle_evidence = evaluate_price_condition(rule, resample_completed(candles, timeframe))
        else:
            candle_evidence = indicator_engine.evaluate(rule, candles=candles, symbol=features.symbol)
        evidence[str(rule["id"])] = (
            normalize_rule_evidence(
                indicator_registry.evaluate(
                    str(rule.get("indicator") or ""),
                    timeframe=timeframe,
                    features=features,
                ),
                rule=rule,
                symbol=features.symbol,
            )
            if candle_evidence.get("runtime") == "unsupported_candle_indicator"
            else candle_evidence
        )
    return preview_strategy(definition, rule_values=evidence)


def _evaluate_group(group: dict[str, Any], values: dict[str, dict[str, Any]]) -> dict[str, Any]:
    rules = [_evaluate_rule(rule, values.get(str(rule.get("id"))) or {}) for rule in group.get("rules") or [] if rule.get("enabled", True)]
    children = [_evaluate_group(child, values) for child in group.get("children") or [] if child.get("enabled", True)]
    rules.extend(
        {
            "rule_id": child.get("id"),
            "passed": child["passed"],
            "available": True,
            "required": bool(child.get("required", False)),
            "weight": float(child.get("weight", 100.0)),
            "actual": {"group_score": child["score"]},
            "direction": child.get("direction"),
            "directional": child.get("direction") in {"bullish", "bearish"},
            "reason": "Nested condition group passed." if child["passed"] else f"Nested condition group {child.get('id')} blocked.",
        }
        for child in children
    )
    directional_weights = {"bullish": 0.0, "bearish": 0.0}
    for row in rules:
        if row.get("direction") in directional_weights and row["available"]:
            directional_weights[row["direction"]] += row["weight"]
    direction = (
        "bullish" if directional_weights["bullish"] > directional_weights["bearish"]
        else "bearish" if directional_weights["bearish"] > directional_weights["bullish"]
        else "neutral"
    )
    for row in rules:
        if row.pop("directional", False):
            row["passed"] = direction != "neutral" and row.get("direction") == direction
            if not row["passed"] and row["available"]:
                row["reason"] = f"Rule direction {row.get('direction')} conflicts with group direction {direction}."
    operator = str(group.get("operator") or "ALL").upper()
    required_passed = all(row["passed"] for row in rules if row["required"])
    available = [row for row in rules if row["available"]]
    total_weight = sum(row["weight"] for row in available)
    passed_weight = sum(row["weight"] for row in available if row["passed"])
    score = round(100.0 * passed_weight / total_weight, 2) if total_weight else 0.0
    if operator == "ANY":
        passed = any(row["passed"] for row in available)
    elif operator == "NOT":
        passed = bool(available) and not any(row["passed"] for row in available)
    elif operator == "WEIGHTED":
        passed = bool(available) and score >= float(group.get("minimum_score", 0.0))
    else:
        passed = bool(available) and all(row["passed"] for row in available)
    passed = passed and required_passed
    return {
        "id": group.get("id"),
        "label": group.get("label") or group.get("id"),
        "operator": operator,
        "direction": direction,
        "score": score,
        "passed": passed,
        "required_passed": required_passed,
        "rules": rules,
        "children": children,
        "reasons": [row["reason"] for row in rules if not row["passed"]],
    }


def _evaluate_rule(rule: dict[str, Any], evidence: dict[str, Any]) -> dict[str, Any]:
    normalized = normalize_rule_evidence(evidence, rule=rule)
    available = bool(evidence) and bool(normalized.get("available", True)) and not bool(normalized.get("is_stale", False))
    actual = normalized.get("value", normalized.get("direction"))
    expected = rule.get("value")
    passed = available and _compare(actual, str(rule.get("operator")), expected, normalized)
    weight = float(rule.get("weight", 0.0))
    score_contribution = weight if passed else 0.0
    normalized["passed"] = passed
    normalized["score_contribution"] = score_contribution
    reason = str(normalized.get("reason") or ("Evidence unavailable or stale." if not available else f"Condition {rule.get('operator')} did not pass."))
    return {
        "rule_id": rule.get("id"),
        "passed": passed,
        "available": available,
        "required": bool(rule.get("required", False)),
        "weight": weight,
        "actual": normalized,
        "direction": normalized.get("direction"),
        "directional": str(rule.get("operator")) == "supports_direction",
        "reason": reason,
    }


def _build_explainability(
    definition: dict[str, Any],
    group_results: list[dict[str, Any]],
    passed: bool,
    reasons: list[str],
) -> dict[str, Any]:
    direction = next((row["direction"] for row in group_results if row.get("direction") in {"bullish", "bearish"}), "neutral")
    side = "BUY" if direction == "bullish" else "SELL" if direction == "bearish" else None
    risk_policy = definition.get("risk_policy") or {}
    entry_plan = definition.get("entry_plan") or definition.get("entry_action") or {}
    exit_plan = definition.get("exit_plan") or definition.get("exit_action") or {}
    first_symbol = next(iter(definition.get("symbols") or []), None)
    failed_rules = [
        {
            "group_id": group.get("id"),
            "rule_id": rule.get("rule_id"),
            "reason": rule.get("reason"),
            "available": rule.get("available"),
        }
        for group in group_results
        for rule in group.get("rules") or []
        if not rule.get("passed")
    ]
    blocking_groups = [
        {
            "group_id": group.get("id"),
            "label": group.get("label"),
            "reason": "; ".join(group.get("reasons") or []) or "Group gate did not pass.",
        }
        for group in group_results
        if not group.get("passed")
    ]
    order_preview = {
        "symbol": first_symbol,
        "side": side,
        "order_type": entry_plan.get("mode") or entry_plan.get("order_type") or "paper_market",
        "quantity": entry_plan.get("quantity"),
        "quantity_mode": entry_plan.get("quantity_mode") or "risk_policy",
        "live_order_allowed": False,
        "blocked": True,
        "block_reason": "Strategy preview is read-only; live execution remains locked.",
    }
    return {
        "why_entered": "All enabled condition groups passed." if passed else None,
        "why_skipped": None if passed else (reasons[0] if reasons else "No executable evidence supplied."),
        "failed_rules": failed_rules,
        "blocking_groups": blocking_groups,
        "size_selected": {
            "mode": order_preview["quantity_mode"],
            "max_loss_per_trade": risk_policy.get("max_loss_per_trade") or risk_policy.get("stop_loss"),
            "max_daily_loss": risk_policy.get("max_daily_loss"),
            "max_open_risk": risk_policy.get("max_open_risk"),
            "max_open_positions": risk_policy.get("max_open_positions"),
            "reason": "Sizing is advisory in preview and bounded by the strategy risk policy.",
        },
        "target_stop": {
            "exit_mode": exit_plan.get("mode") or exit_plan.get("name") or "fixed",
            "stop_loss": risk_policy.get("stop_loss") or exit_plan.get("stop_loss"),
            "target": risk_policy.get("target") or exit_plan.get("target"),
            "hard_stop": exit_plan.get("hard_stop"),
            "legs": exit_plan.get("legs") or [],
        },
        "order_preview": order_preview,
        "risk_blocked": True,
        "risk_block_reason": "Preview cannot bypass paper/testnet/live guard gates.",
    }


def _compare(actual: Any, operator: str, expected: Any, evidence: dict[str, Any] | None = None) -> bool:
    evidence = evidence or {}
    if operator == "is_bullish":
        return str(actual).lower() == "bullish"
    if operator == "is_bearish":
        return str(actual).lower() == "bearish"
    if operator == "supports_direction":
        return str(actual).lower() in {"bullish", "bearish"}
    if operator == "is_true":
        return actual is True
    if operator == "is_false":
        return actual is False
    if operator == "between" and isinstance(expected, (list, tuple)) and len(expected) == 2:
        return float(expected[0]) <= float(actual) <= float(expected[1])
    if operator == "outside" and isinstance(expected, (list, tuple)) and len(expected) == 2:
        return float(actual) < float(expected[0]) or float(actual) > float(expected[1])
    if operator in {"crosses_above", "crosses_below", "rising", "falling", "changed_by_pct"}:
        previous = evidence.get("previous")
        if previous is None:
            return False
        if operator == "crosses_above":
            return float(previous) <= float(expected) < float(actual)
        if operator == "crosses_below":
            return float(previous) >= float(expected) > float(actual)
        if operator == "rising":
            return float(actual) > float(previous)
        if operator == "falling":
            return float(actual) < float(previous)
        if float(previous) == 0:
            return False
        return abs((float(actual) - float(previous)) / float(previous) * 100.0) >= float(expected)
    if operator == "near" and isinstance(expected, (list, tuple)) and len(expected) == 2:
        target, tolerance_pct = float(expected[0]), float(expected[1])
        return abs(float(actual) - target) <= abs(target) * tolerance_pct / 100.0
    if operator in {"above_percent", "below_percent"} and isinstance(expected, (list, tuple)) and len(expected) == 2:
        reference, pct = float(expected[0]), float(expected[1])
        threshold = reference * (1.0 + pct / 100.0) if operator == "above_percent" else reference * (1.0 - pct / 100.0)
        return float(actual) > threshold if operator == "above_percent" else float(actual) < threshold
    if operator == "contains":
        return str(expected) in str(actual)
    comparisons = {
        ">": lambda: float(actual) > float(expected),
        ">=": lambda: float(actual) >= float(expected),
        "<": lambda: float(actual) < float(expected),
        "<=": lambda: float(actual) <= float(expected),
        "==": lambda: actual == expected,
        "!=": lambda: actual != expected,
    }
    try:
        return bool(comparisons.get(operator, lambda: False)())
    except (TypeError, ValueError):
        return False


def _iter_rules(groups: list[dict[str, Any]]):
    for group in groups:
        yield from group.get("rules") or []
        yield from _iter_rules(group.get("children") or [])


def _validate_definition(definition: dict[str, Any]) -> None:
    if definition.get("schema_version") == SCHEMA_VERSION:
        validate_strategy_definition(definition)
        return
    if definition.get("schema_version") == SCHEMA_VERSION_V2:
        validate_strategy_definition_v2(definition)
        return
    validate_strategy_definition(definition)


def _definition_groups(definition: dict[str, Any]) -> list[dict[str, Any]]:
    if definition.get("schema_version") == SCHEMA_VERSION_V2:
        return definition.get("groups") or []
    return definition.get("condition_groups") or []
