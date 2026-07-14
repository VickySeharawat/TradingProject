from __future__ import annotations

from copy import deepcopy
from typing import Any

from trading_ai.strategy_builder.schema import validate_strategy_definition


STRATEGY_TEMPLATES = [
    {"id": "trend_pullback", "label": "BTC/ETH Trend Pullback", "tags": ["trend", "mean-reversion"]},
    {"id": "breakout_retest", "label": "Breakout Retest", "tags": ["breakout", "trend"]},
    {"id": "orderbook_scalper", "label": "Orderbook Scalper", "tags": ["scalping", "orderbook"]},
    {"id": "funding_filter", "label": "Funding Filter", "tags": ["funding/OI", "trend"]},
    {"id": "avoid_bad_market", "label": "Avoid Bad Market", "tags": ["safety", "orderbook"]},
]


def strategy_templates() -> list[dict[str, Any]]:
    return deepcopy(STRATEGY_TEMPLATES)


def apply_strategy_template(builder: dict[str, Any], template_id: str) -> dict[str, Any]:
    template = _template(template_id)
    definition = deepcopy(builder)
    definition.update(
        {
            "name": f"{definition.get('name') or definition.get('id') or 'Strategy'} - {template['label']}",
            "tags": list(template["tags"]),
            "condition_groups": _template_groups(str(template["id"])),
            "execution": {"mode": "paper", "live_enabled": False},
        }
    )
    definition["entry_action"] = _entry_action(definition.get("entry_action") or {}, str(template["id"]))
    definition["exit_action"] = _exit_action(definition.get("exit_action") or {}, str(template["id"]))
    definition["risk_policy"] = {
        **(definition.get("risk_policy") or {}),
        "max_spread_pct": 0.08 if template["id"] == "orderbook_scalper" else 0.2,
        "max_stale_data_seconds": 30,
    }
    return validate_strategy_definition(definition)


def _template(template_id: str) -> dict[str, Any]:
    return next((row for row in STRATEGY_TEMPLATES if row["id"] == template_id), STRATEGY_TEMPLATES[0])


def _entry_action(current: dict[str, Any], template_id: str) -> dict[str, Any]:
    if template_id == "trend_pullback":
        return {**current, "enabled": True, "mode": "limit_at_liquidity", "fallback": "skip", "timeout_candles": 3}
    return {**current, "enabled": True, "fallback": "skip"}


def _exit_action(current: dict[str, Any], template_id: str) -> dict[str, Any]:
    if template_id == "trend_pullback":
        return {
            **current,
            "name": "atr_trailing",
            "mode": "multi_exit",
            "timeframe": "5m",
            "risk_reward_mode": "dynamic",
            "legs": [
                {"type": "take_profit", "qty_pct": 50, "r": 1.5},
                {"type": "take_profit", "qty_pct": 25, "r": 2.5},
                {"type": "trailing_stop", "qty_pct": 25, "trail": "atr", "atr_multiplier": 2},
            ],
            "hard_stop": {"type": "atr", "atr_multiplier": 1.5},
            "time_stop_candles": 12,
        }
    return current


def _indicator_rule(
    rule_id: str,
    indicator: str,
    timeframe: str,
    operator: str,
    value: Any,
    weight: float,
    required: bool = False,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "id": rule_id,
        "type": "indicator_condition",
        "enabled": True,
        "required": required,
        "timeframe": timeframe,
        "indicator": indicator,
        "operator": operator,
        "value": value,
        "weight": weight,
        "params": dict(params or {}),
    }


def _market_rule(rule_id: str, metric: str, operator: str, value: Any, weight: float, required: bool = False) -> dict[str, Any]:
    return {
        "id": rule_id,
        "type": "market_condition",
        "enabled": True,
        "required": required,
        "metric": metric,
        "operator": operator,
        "value": value,
        "weight": weight,
    }


def _group(group_id: str, label: str, stage: str, operator: str, rules: list[dict[str, Any]], minimum_score: float = 0) -> dict[str, Any]:
    return {
        "id": group_id,
        "label": label,
        "stage": stage,
        "enabled": True,
        "operator": operator,
        "minimum_score": minimum_score,
        "rules": rules,
    }


def _template_groups(template_id: str) -> list[dict[str, Any]]:
    if template_id == "breakout_retest":
        return [
            _group("market_filters", "Market Filters", "filter", "ALL", [_market_rule("spread_cap", "spread_pct", "<=", 0.2, 100, True)]),
            _group(
                "entry_breakout",
                "Breakout Retest",
                "entry",
                "WEIGHTED",
                [
                    _indicator_rule("range_breakout_1m", "range_breakout", "1m", "supports_direction", None, 30, True, {"lookback": 20}),
                    _indicator_rule("volume_spike_1m", "volume_spike", "1m", "supports_direction", None, 25, False, {"lookback": 20, "threshold": 1.5}),
                    _indicator_rule("adx_5m", "adx", "5m", ">=", 22, 25, False, {"period": 14}),
                    _indicator_rule("breakout_retest_1m", "order_block_retest", "1m", "supports_direction", None, 20, False, {"lookback": 12, "impulse_multiplier": 1.5}),
                ],
                70,
            ),
        ]
    if template_id == "orderbook_scalper":
        return [
            _group(
                "market_filters",
                "Scalper Market Filters",
                "filter",
                "ALL",
                [
                    _market_rule("tight_spread", "spread_pct", "<=", 0.08, 100, True),
                    _market_rule("depth_ready", "top15_depth_available", "is_true", True, 100, True),
                ],
            ),
            _group(
                "entry_orderflow",
                "Orderflow Entry",
                "entry",
                "WEIGHTED",
                [
                    _market_rule("depth_imbalance", "top15_depth_imbalance", ">", 0.2, 50, True),
                    _market_rule("trade_flow", "trade_flow_imbalance", ">", 0.1, 30),
                    _indicator_rule("atr_1m", "atr", "1m", "<=", 250, 20, False, {"period": 14}),
                ],
                70,
            ),
        ]
    if template_id == "avoid_bad_market":
        return [
            _group(
                "market_filters",
                "Quality Filters",
                "filter",
                "ALL",
                [
                    _market_rule("spread_cap", "spread_pct", "<=", 0.2, 100, True),
                    _market_rule("fresh_data", "stale_data_seconds", "<=", 30, 100, True),
                ],
            ),
            _group(
                "avoid_conditions",
                "Avoid Bad Market",
                "avoid",
                "NOT",
                [
                    _market_rule("funding_extreme", "funding_rate_abs", ">", 0.05, 100),
                    _market_rule("trade_flow_extreme", "trade_flow_imbalance_abs", ">", 0.75, 100),
                    _market_rule("liquidation_spike", "liquidation_notional", ">", 1000000, 100),
                    _market_rule("system_degraded", "system_degraded", "is_true", True, 100),
                    _market_rule("daily_loss_limit", "daily_loss_limit_hit", "is_true", True, 100),
                ],
            ),
        ]
    if template_id == "funding_filter":
        return [
            _group(
                "market_filters",
                "Funding Quality Filters",
                "filter",
                "ALL",
                [
                    _market_rule("funding_normal", "funding_rate_abs", "<=", 0.03, 100, True),
                    _market_rule("basis_normal", "basis_abs", "<=", 0.08, 100),
                    _market_rule("fresh_data", "stale_data_seconds", "<=", 30, 100, True),
                ],
            ),
            _group(
                "entry_funding_aligned",
                "Funding-Aligned Entry",
                "entry",
                "WEIGHTED",
                [
                    _indicator_rule("ema_5m", "ema_9_21", "5m", "supports_direction", None, 45, True, {"fast": 9, "slow": 21}),
                    _market_rule("positive_depth", "top15_depth_imbalance", ">", 0.1, 30),
                    _market_rule("positive_trade_flow", "trade_flow_imbalance", ">", 0.05, 25),
                ],
                65,
            ),
            _group(
                "avoid_funding_extreme",
                "Avoid Funding Extremes",
                "avoid",
                "NOT",
                [
                    _market_rule("funding_extreme", "funding_rate_abs", ">", 0.05, 100, True),
                    _market_rule("basis_extreme", "basis_abs", ">", 0.12, 100),
                ],
            ),
        ]
    return [
        _group(
            "market_filters",
            "Market Filters",
            "filter",
            "ALL",
            [
                _market_rule("spread_cap", "spread_pct", "<=", 0.2, 100, True),
                _market_rule("fresh_data", "stale_data_seconds", "<=", 30, 100, True),
                _market_rule("funding_normal", "funding_rate_abs", "<=", 0.05, 100),
            ],
        ),
        _group(
            "entry_trend_pullback",
            "Trend Pullback Entry",
            "entry",
            "WEIGHTED",
            [
                _indicator_rule("ema_15m", "ema_9_21", "15m", "is_bullish", True, 30, True, {"fast": 9, "slow": 21}),
                _indicator_rule("rsi_5m", "rsi", "5m", "between", [45, 68], 25, False, {"period": 14}),
                _indicator_rule("vwap_1m", "vwap", "1m", "is_bullish", True, 25),
                _market_rule("positive_depth", "top15_depth_imbalance", ">", 0.1, 20),
            ],
            75,
        ),
        _group(
            "avoid_conditions",
            "Avoid Conditions",
            "avoid",
            "NOT",
            [
                _market_rule("funding_extreme", "funding_rate_abs", ">", 0.05, 100),
                _market_rule("liquidation_spike", "liquidation_notional", ">", 1000000, 100),
            ],
        ),
    ]
