from __future__ import annotations

from copy import deepcopy
from typing import Any


SCHEMA_VERSION = "strategy_builder.v1"
GROUP_OPERATORS = {"ALL", "ANY", "NOT", "WEIGHTED"}
RULE_TYPES = {"indicator_condition", "market_condition", "price_condition"}
RULE_OPERATORS = {
    ">",
    ">=",
    "<",
    "<=",
    "==",
    "!=",
    "between",
    "outside",
    "crosses_above",
    "crosses_below",
    "rising",
    "falling",
    "changed_by_pct",
    "near",
    "above_percent",
    "below_percent",
    "contains",
    "is_bullish",
    "is_bearish",
    "supports_direction",
    "is_true",
    "is_false",
}


def migrate_profile_to_strategy(
    profile_id: str,
    profile: dict[str, Any],
    *,
    symbols: list[str] | None = None,
) -> dict[str, Any]:
    """Create a v1 builder definition without mutating the legacy profile."""
    rules = []
    for index, row in enumerate(profile.get("trend_rules") or []):
        if not isinstance(row, dict):
            continue
        rules.append(
            {
                "id": str(row.get("id") or f"trend_{index + 1}"),
                "type": "indicator_condition",
                "enabled": bool(row.get("enabled", True)),
                "required": bool(row.get("required", False)),
                "timeframe": str(row.get("timeframe") or "1m"),
                "indicator": str(row.get("indicator") or "ema_9_21"),
                "weight": float(row.get("weight", 0.0)),
                "operator": "supports_direction",
                "params": {},
            }
        )
    definition = {
        "schema_version": SCHEMA_VERSION,
        "id": str(profile_id),
        "name": str(profile.get("name") or profile_id),
        "market": str(profile.get("market") or "shared"),
        "status": "paper",
        "symbols": list(symbols or (["BTCUSD", "ETHUSD"] if profile.get("market") == "crypto" else [])),
        "condition_groups": [
            {
                "id": "trend",
                "label": "Trend rules",
                "enabled": bool(profile.get("entry_gate_enabled", False)),
                "operator": "WEIGHTED",
                "minimum_score": float(profile.get("min_trend_score", 60.0)),
                "rules": rules,
            }
        ],
        "entry_action": deepcopy(profile.get("entry_execution") or {}),
        "exit_action": deepcopy(profile.get("exit_strategy") or {}),
        "risk_policy": deepcopy(profile.get("risk_limits") or {}),
        "execution": {"mode": "paper", "live_enabled": False},
    }
    validate_strategy_definition(definition)
    return definition


def validate_strategy_definition(definition: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(definition, dict):
        raise ValueError("Strategy definition must be an object.")
    if definition.get("schema_version") != SCHEMA_VERSION:
        raise ValueError(f"schema_version must be {SCHEMA_VERSION}.")
    if not str(definition.get("id") or "").strip():
        raise ValueError("Strategy id is required.")
    groups = definition.get("condition_groups")
    if not isinstance(groups, list) or not groups:
        raise ValueError("At least one condition group is required.")
    seen: set[str] = set()
    for group in groups:
        _validate_group(group, seen)
    execution = definition.get("execution") or {}
    if execution.get("live_enabled") is not False:
        raise ValueError("Strategy Builder v1 is paper-only; live_enabled must be false.")
    return definition


def _validate_group(group: dict[str, Any], seen: set[str]) -> None:
        if not isinstance(group, dict):
            raise ValueError("Condition groups must be objects.")
        operator = str(group.get("operator") or "").upper()
        if operator not in GROUP_OPERATORS:
            raise ValueError(f"Unsupported group operator: {operator}.")
        for rule in group.get("rules") or []:
            rule_id = str(rule.get("id") or "")
            if not rule_id or rule_id in seen:
                raise ValueError("Rule ids must be present and unique.")
            seen.add(rule_id)
            if rule.get("type") not in RULE_TYPES:
                raise ValueError(f"Unsupported rule type for {rule_id}.")
            rule_operator = str(rule.get("operator") or "")
            if rule_operator not in RULE_OPERATORS:
                raise ValueError(f"Unsupported rule operator for {rule_id}: {rule_operator}.")
            weight = float(rule.get("weight", 0.0))
            if weight < 0 or weight > 100:
                raise ValueError(f"Rule weight must be between 0 and 100: {rule_id}.")
        for child in group.get("children") or []:
            _validate_group(child, seen)
