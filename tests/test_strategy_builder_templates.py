from __future__ import annotations

from trading_ai.strategy_builder import (
    apply_strategy_template,
    migrate_profile_to_strategy,
    preview_strategy,
    strategy_templates,
)


def _base_strategy() -> dict:
    return migrate_profile_to_strategy(
        "crypto_default",
        {
            "name": "Crypto Default",
            "market": "crypto",
            "entry_gate_enabled": True,
            "min_trend_score": 60,
            "trend_rules": [],
        },
    )


def test_strategy_template_catalog_ships_revamp_templates() -> None:
    templates = strategy_templates()

    assert [row["id"] for row in templates] == [
        "trend_pullback",
        "breakout_retest",
        "orderbook_scalper",
        "funding_filter",
        "avoid_bad_market",
    ]
    assert templates[0]["label"] == "BTC/ETH Trend Pullback"


def test_strategy_templates_materialize_paper_only_valid_strategies() -> None:
    base = _base_strategy()

    for template in strategy_templates():
        definition = apply_strategy_template(base, template["id"])

        assert definition["schema_version"] == "strategy_builder.v1"
        assert definition["execution"] == {"mode": "paper", "live_enabled": False}
        assert definition["tags"] == template["tags"]
        assert definition["condition_groups"]
        assert all(group["stage"] in {"filter", "entry", "avoid"} for group in definition["condition_groups"])


def test_trend_pullback_template_matches_revamp_entry_and_exit_shape() -> None:
    definition = apply_strategy_template(_base_strategy(), "trend_pullback")

    assert [group["stage"] for group in definition["condition_groups"]] == ["filter", "entry", "avoid"]
    assert definition["condition_groups"][1]["minimum_score"] == 75
    assert [rule["indicator"] for rule in definition["condition_groups"][1]["rules"] if rule["type"] == "indicator_condition"] == [
        "ema_9_21",
        "rsi",
        "vwap",
    ]
    assert definition["entry_action"]["mode"] == "limit_at_liquidity"
    assert definition["entry_action"]["timeout_candles"] == 3
    assert definition["exit_action"]["name"] == "atr_trailing"
    assert definition["exit_action"]["mode"] == "multi_exit"
    assert [leg["qty_pct"] for leg in definition["exit_action"]["legs"]] == [50, 25, 25]
    assert definition["exit_action"]["hard_stop"] == {"type": "atr", "atr_multiplier": 1.5}
    assert definition["risk_policy"]["max_spread_pct"] == 0.2


def test_breakout_retest_template_includes_breakout_volume_adx_and_retest() -> None:
    definition = apply_strategy_template(_base_strategy(), "breakout_retest")

    indicators = [rule["indicator"] for rule in definition["condition_groups"][1]["rules"]]
    assert indicators == [
        "range_breakout",
        "volume_spike",
        "adx",
        "order_block_retest",
    ]


def test_avoid_bad_market_template_covers_all_safety_sources() -> None:
    definition = apply_strategy_template(_base_strategy(), "avoid_bad_market")

    metrics = [rule["metric"] for rule in definition["condition_groups"][1]["rules"]]
    assert metrics == [
        "funding_rate_abs",
        "trade_flow_imbalance_abs",
        "liquidation_notional",
        "system_degraded",
        "daily_loss_limit_hit",
    ]

    safe_values = {
        "spread_cap": {"available": True, "value": 0.1},
        "fresh_data": {"available": True, "value": 1},
        "funding_extreme": {"available": True, "value": 0.01},
        "trade_flow_extreme": {"available": True, "value": 0.1},
        "liquidation_spike": {"available": True, "value": 0},
        "system_degraded": {"available": True, "value": False},
        "daily_loss_limit": {"available": True, "value": False},
    }
    assert preview_strategy(definition, rule_values=safe_values)["passed"] is True
    degraded = {**safe_values, "system_degraded": {"available": True, "value": True}}
    assert preview_strategy(definition, rule_values=degraded)["passed"] is False


def test_funding_filter_template_matches_ui_catalog_shape() -> None:
    definition = apply_strategy_template(_base_strategy(), "funding_filter")

    assert [group["stage"] for group in definition["condition_groups"]] == ["filter", "entry", "avoid"]
    assert definition["condition_groups"][0]["label"] == "Funding Quality Filters"
    assert [rule["metric"] for rule in definition["condition_groups"][0]["rules"]] == [
        "funding_rate_abs",
        "basis_abs",
        "stale_data_seconds",
    ]
    assert definition["condition_groups"][1]["minimum_score"] == 65
    assert definition["condition_groups"][2]["operator"] == "NOT"
    assert definition["tags"] == ["funding/OI", "trend"]
