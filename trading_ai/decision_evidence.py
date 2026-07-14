from __future__ import annotations

from datetime import datetime
import hashlib
import json
from typing import Any

from trading_ai.models import MarketContext, TradeRecommendation


SCHEMA_VERSION = "decision_evidence.v2"


def canonical_fingerprint(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


def build_decision_evidence(
    *,
    context: MarketContext,
    strategy_definition: dict[str, Any],
    profile_score: dict[str, Any],
    builder_preview: dict[str, Any] | None,
    recommendation: TradeRecommendation,
) -> dict[str, Any]:
    indicators = _indicator_rows(strategy_definition, profile_score, builder_preview)
    timestamp = context.snapshot.timestamp.isoformat()
    return {
        "schema_version": SCHEMA_VERSION,
        "recorded_at": datetime.now().isoformat(),
        "market_data": {
            "symbol": context.snapshot.symbol,
            "source_timestamp": timestamp,
            "source": context.snapshot.regime_hint or "market_context",
        },
        "strategy": {
            "id": strategy_definition.get("id"),
            "name": strategy_definition.get("name"),
            "schema_version": strategy_definition.get("schema_version"),
            "fingerprint": canonical_fingerprint(strategy_definition),
            "definition": strategy_definition,
            "builder_preview": builder_preview,
            "profile_score": profile_score,
            "indicator_rows": indicators,
        },
        "strategy_score": _strategy_score(profile_score, builder_preview),
        "gates": {
            "approved": recommendation.approved,
            "rejected_reasons": list(recommendation.rejected_reasons),
            "direction": recommendation.direction.value,
            "strategy": recommendation.strategy.value,
            "confidence": recommendation.confidence,
        },
    }


def _indicator_rows(
    definition: dict[str, Any],
    profile_score: dict[str, Any],
    preview: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    rules: dict[str, dict[str, Any]] = {}
    for group in definition.get("condition_groups") or []:
        _collect_rules(group, rules)
    evaluated = {
        str(row.get("rule_id")): row
        for group in (preview or {}).get("groups") or []
        for row in group.get("rules") or []
    }
    legacy = {
        (str(row.get("timeframe")), str(row.get("indicator"))): row
        for row in profile_score.get("indicators") or []
    }
    rows = []
    for rule_id, rule in rules.items():
        result = evaluated.get(rule_id) or {}
        actual = result.get("actual") if isinstance(result.get("actual"), dict) else {}
        fallback = legacy.get((str(rule.get("timeframe")), str(rule.get("indicator"))), {})
        available = bool(result.get("available", fallback.get("available", False)))
        rows.append({
            "rule_id": rule_id,
            "timeframe": rule.get("timeframe"),
            "indicator": rule.get("indicator"),
            "params": rule.get("params") or {},
            "operator": rule.get("operator"),
            "threshold": rule.get("value"),
            "required": bool(rule.get("required", False)),
            "weight": float(rule.get("weight", 0.0)),
            "status": "ok" if available else "missing_data",
            "available": available,
            "passed": bool(result.get("passed", fallback.get("score", 0) > 0)),
            "direction": result.get("direction", fallback.get("direction")),
            "score": fallback.get("score"),
            "inputs": actual.get("value", actual),
            "source_timestamp": actual.get("candle_close_time"),
            "reason": result.get("reason") or fallback.get("reason") or "Evidence unavailable.",
        })
    return rows


def _collect_rules(group: dict[str, Any], output: dict[str, dict[str, Any]]) -> None:
    for rule in group.get("rules") or []:
        if rule.get("enabled", True) and rule.get("type") == "indicator_condition":
            output[str(rule.get("id"))] = rule
    for child in group.get("children") or []:
        _collect_rules(child, output)


def _strategy_score(
    profile_score: dict[str, Any],
    preview: dict[str, Any] | None,
) -> float:
    if preview and preview.get("strategy_score") is not None:
        return float(preview.get("strategy_score") or 0.0)
    return float(profile_score.get("score") or 0.0)
