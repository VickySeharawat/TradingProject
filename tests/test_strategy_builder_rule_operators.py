from __future__ import annotations

import pytest

from trading_ai.strategy_builder import preview_strategy
from trading_ai.strategy_builder.schema import RULE_OPERATORS


def _definition(operator: str, expected) -> dict:
    return {
        "schema_version": "strategy_builder.v1",
        "id": f"operator_{operator.replace('=', 'eq').replace('>', 'gt').replace('<', 'lt')}",
        "name": f"Operator {operator}",
        "market": "crypto",
        "status": "paper",
        "symbols": ["BTCUSD"],
        "condition_groups": [
            {
                "id": "entry",
                "label": "Entry",
                "enabled": True,
                "operator": "ALL",
                "minimum_score": 0,
                "rules": [
                    {
                        "id": "rule",
                        "type": "market_condition",
                        "enabled": True,
                        "required": True,
                        "metric": "test_value",
                        "operator": operator,
                        "value": expected,
                        "weight": 100,
                    }
                ],
            }
        ],
        "entry_action": {},
        "exit_action": {},
        "risk_policy": {},
        "execution": {"mode": "paper", "live_enabled": False},
    }


@pytest.mark.parametrize(
    ("operator", "expected", "evidence"),
    [
        (">", 10, {"value": 11}),
        (">=", 10, {"value": 10}),
        ("<", 10, {"value": 9}),
        ("<=", 10, {"value": 10}),
        ("==", "ready", {"value": "ready"}),
        ("!=", "blocked", {"value": "ready"}),
        ("between", [45, 68], {"value": 55}),
        ("outside", [45, 68], {"value": 72}),
        ("crosses_above", 50, {"value": 51, "previous": 49}),
        ("crosses_below", 50, {"value": 49, "previous": 51}),
        ("rising", None, {"value": 12, "previous": 10}),
        ("falling", None, {"value": 8, "previous": 10}),
        ("changed_by_pct", 10, {"value": 112, "previous": 100}),
        ("near", [100, 2], {"value": 101.5}),
        ("above_percent", [100, 5], {"value": 106}),
        ("below_percent", [100, 5], {"value": 94}),
        ("contains", "BTC", {"value": "BTCUSD"}),
        ("is_bullish", True, {"value": "bullish"}),
        ("is_bearish", True, {"value": "bearish"}),
        ("supports_direction", None, {"value": "bullish", "direction": "bullish"}),
        ("is_true", True, {"value": True}),
        ("is_false", False, {"value": False}),
    ],
)
def test_strategy_builder_rule_operator_passes_through_preview(operator: str, expected, evidence: dict) -> None:
    preview = preview_strategy(
        _definition(operator, expected),
        rule_values={"rule": {"available": True, "is_stale": False, "reason": f"{operator} passed.", **evidence}},
    )

    assert preview["passed"] is True
    assert preview["groups"][0]["rules"][0]["passed"] is True


@pytest.mark.parametrize(
    ("operator", "expected", "evidence"),
    [
        (">", 10, {"value": 10}),
        (">=", 10, {"value": 9}),
        ("<", 10, {"value": 10}),
        ("<=", 10, {"value": 11}),
        ("==", "ready", {"value": "blocked"}),
        ("!=", "ready", {"value": "ready"}),
        ("between", [45, 68], {"value": 70}),
        ("outside", [45, 68], {"value": 55}),
        ("crosses_above", 50, {"value": 51, "previous": 50.5}),
        ("crosses_below", 50, {"value": 49, "previous": 49.5}),
        ("rising", None, {"value": 10, "previous": 12}),
        ("falling", None, {"value": 12, "previous": 10}),
        ("changed_by_pct", 10, {"value": 105, "previous": 100}),
        ("near", [100, 2], {"value": 103}),
        ("above_percent", [100, 5], {"value": 104}),
        ("below_percent", [100, 5], {"value": 96}),
        ("contains", "ETH", {"value": "BTCUSD"}),
        ("is_bullish", True, {"value": "bearish"}),
        ("is_bearish", True, {"value": "bullish"}),
        ("supports_direction", None, {"value": "neutral"}),
        ("is_true", True, {"value": False}),
        ("is_false", False, {"value": True}),
    ],
)
def test_strategy_builder_rule_operator_blocks_through_preview(operator: str, expected, evidence: dict) -> None:
    preview = preview_strategy(
        _definition(operator, expected),
        rule_values={"rule": {"available": True, "is_stale": False, "reason": f"{operator} blocked.", **evidence}},
    )

    assert preview["passed"] is False
    assert preview["groups"][0]["rules"][0]["passed"] is False


def test_rule_operator_tests_cover_declared_operator_set() -> None:
    covered = {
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

    assert covered == RULE_OPERATORS
