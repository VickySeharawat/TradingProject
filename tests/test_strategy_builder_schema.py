from __future__ import annotations

from contextlib import closing

from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from trading_ai.data_engine.indian_market_data import OhlcCandle
from trading_ai.models import FeatureSet, TimeframeTechnicalFeatures
from trading_ai.strategy_builder import (
    StrategyDefinitionStore,
    StrategyDefinitionV2,
    SQLiteStrategyDefinitionStore,
    IndicatorRegistry,
    compile_canvas_to_v2,
    migrate_profile_to_strategy,
    migrate_v1_to_v2,
    preview_strategy,
    preview_strategy_from_candles,
    preview_strategy_from_features,
    strategy_definition_v2_json_schema,
    validate_strategy_definition,
    validate_strategy_definition_v2,
)
from trading_ai.strategy_engine import (
    IndicatorEngine as StrategyEngineIndicatorEngine,
    RuleEvidence as StrategyEngineRuleEvidence,
    SCHEMA_VERSION_V2 as STRATEGY_ENGINE_SCHEMA_VERSION_V2,
)
from trading_ai.strategy_engine.compiler import compile_canvas_to_v2 as strategy_engine_compile_canvas_to_v2
from trading_ai.strategy_engine.evidence import normalize_rule_evidence as strategy_engine_normalize_rule_evidence
from trading_ai.strategy_engine.rule_engine_v2 import preview_strategy as strategy_engine_preview_strategy
from trading_ai.strategy_profile import StrategyProfileStore
from trading_ai.strategy_profile import profile_from_dict


def legacy_profile() -> dict:
    return {
        "name": "Crypto Unified Profile",
        "market": "crypto",
        "min_trend_score": 70,
        "min_strategy_confirmation": 65,
        "entry_gate_enabled": True,
        "trend_rules": [
            {
                "id": "ema_5m",
                "enabled": True,
                "required": True,
                "timeframe": "5m",
                "indicator": "ema_9_21",
                "weight": 100,
            }
        ],
        "risk_limits": {"max_daily_loss": 1000},
    }


def test_strategy_engine_boundary_reexports_revamp_modules() -> None:
    canvas = {
        "id": "strategy_engine_boundary",
        "name": "Boundary",
        "market": "crypto",
        "blocks": [{"id": "entry", "type": "entry_conditions", "rules": []}],
    }
    compiled = strategy_engine_compile_canvas_to_v2(canvas)
    evidence = strategy_engine_normalize_rule_evidence(
        {"value": "bullish", "available": True},
        rule={"id": "ema", "indicator": "ema_9_21", "timeframe": "5m", "operator": "supports_direction"},
        symbol="BTCUSD",
    )

    assert STRATEGY_ENGINE_SCHEMA_VERSION_V2 == "strategy_builder.v2"
    assert compiled["schema_version"] == STRATEGY_ENGINE_SCHEMA_VERSION_V2
    assert evidence["source"] == "strategy_builder.ema_9_21.5m"
    assert StrategyEngineIndicatorEngine().__class__.__name__ == "IndicatorEngine"
    assert callable(strategy_engine_preview_strategy)


def test_rule_evidence_model_round_trips_normalized_metadata() -> None:
    evidence = strategy_engine_normalize_rule_evidence(
        {
            "value": 61.5,
            "available": True,
            "source": "delta_candlestick_5m",
            "candle_close_time": "2026-07-12T09:20:00+00:00",
            "latency_ms": "12.25",
            "warmup": {"required": 70, "available": 75, "passed": True},
        },
        rule={"id": "rsi_filter", "indicator": "rsi", "timeframe": "5m", "operator": ">=", "value": 55},
        symbol="BTCUSD",
    )
    typed = StrategyEngineRuleEvidence.from_dict(evidence)

    assert typed.rule_id == "rsi_filter"
    assert typed.symbol == "BTCUSD"
    assert typed.source == "delta_candlestick_5m"
    assert typed.timestamp == datetime(2026, 7, 12, 9, 20, tzinfo=timezone.utc)
    assert typed.latency_ms == 12.25
    assert typed.candle_time == "2026-07-12T09:20:00+00:00"
    assert typed.warmup_status["passed"] is True

    payload = typed.to_dict()
    assert payload["timestamp"] == "2026-07-12T09:20:00+00:00"
    assert payload["warmup_status"]["required"] == 70
    with pytest.raises(FrozenInstanceError):
        typed.reason = "mutated"  # type: ignore[misc]


def test_profile_migration_is_paper_only_and_strategy_only() -> None:
    definition = migrate_profile_to_strategy("crypto_default", legacy_profile())

    assert definition["schema_version"] == "strategy_builder.v1"
    assert definition["execution"] == {"mode": "paper", "live_enabled": False}
    assert "strategy_confirmation" not in definition
    assert definition["condition_groups"][0]["rules"][0]["id"] == "ema_5m"


def test_preview_requires_fresh_strategy_rules() -> None:
    definition = migrate_profile_to_strategy("crypto_default", legacy_profile())
    preview = preview_strategy(
        definition,
        rule_values={
            "ema_5m": {
                "direction": "bullish",
                "is_stale": False,
                "reason": "5m EMA 9 is above EMA 21.",
            }
        },
    )

    assert preview["decision"] == "ELIGIBLE"
    assert preview["execution_blocked"] is True
    assert preview["strategy_score"] == 100.0
    evidence = preview["groups"][0]["rules"][0]["actual"]
    assert evidence["rule_id"] == "ema_5m"
    assert evidence["indicator"] == "ema_9_21"
    assert evidence["timeframe"] == "5m"
    assert evidence["source"] == "strategy_builder.ema_9_21.5m"
    assert evidence["is_closed"] is True
    assert evidence["operator"] == "supports_direction"
    assert evidence["score_contribution"] == 100.0
    assert evidence["passed"] is True
    assert preview["explainability"]["why_entered"] == "All enabled condition groups passed."
    assert preview["explainability"]["why_skipped"] is None
    assert preview["explainability"]["size_selected"]["max_daily_loss"] == 1000
    assert preview["explainability"]["target_stop"]["exit_mode"] == "fixed"
    assert preview["order_preview"]["side"] == "BUY"
    assert preview["order_preview"]["live_order_allowed"] is False
    assert preview["explainability"]["risk_blocked"] is True


def test_preview_explainability_answers_skip_and_risk_questions() -> None:
    definition = migrate_profile_to_strategy("crypto_default", legacy_profile())
    preview = preview_strategy(definition, rule_values={})

    explainability = preview["explainability"]

    assert preview["decision"] == "BLOCKED"
    assert explainability["why_entered"] is None
    assert explainability["why_skipped"] == "Evidence unavailable or stale."
    assert explainability["failed_rules"][0]["rule_id"] == "ema_5m"
    assert explainability["blocking_groups"][0]["group_id"] == "trend"
    assert explainability["order_preview"]["blocked"] is True
    assert explainability["risk_block_reason"] == "Preview cannot bypass paper/testnet/live guard gates."


def test_live_enablement_is_rejected_by_v1_schema() -> None:
    definition = migrate_profile_to_strategy("crypto_default", legacy_profile())
    definition["execution"]["live_enabled"] = True

    with pytest.raises(ValueError, match="paper-only"):
        validate_strategy_definition(definition)


def test_strategy_store_migrates_profiles_and_round_trips_import_export(tmp_path) -> None:
    profiles = StrategyProfileStore(str(tmp_path / "strategy_profiles.json")).load()
    store = StrategyDefinitionStore(str(tmp_path / "builder" / "strategies.json"))

    migrated = store.load(profiles)
    definition = store.active("crypto", profiles)
    definition["name"] = "Imported Crypto Strategy"
    saved = store.upsert(definition, profile_payload=profiles)
    exported = store.active("crypto", profiles)

    assert migrated["schema_version"] == "strategy_builder.v1"
    assert saved["active_strategy_by_market"]["crypto"] == definition["id"]
    assert exported["name"] == "Imported Crypto Strategy"
    assert exported["execution"]["live_enabled"] is False


def test_strategy_store_clones_and_archives_only_inactive_strategies(tmp_path) -> None:
    profiles = StrategyProfileStore(str(tmp_path / "profiles.json")).load()
    store = StrategyDefinitionStore(str(tmp_path / "strategies.json"))
    active = store.active("crypto", profiles)

    cloned = store.clone(active["id"], "crypto_copy", profile_payload=profiles)
    archived = store.archive("crypto_copy", profile_payload=profiles)

    assert cloned["status"] == "draft"
    assert archived["status"] == "archived"
    with pytest.raises(ValueError, match="Active strategy"):
        store.archive(active["id"], profile_payload=profiles)


def test_sqlite_strategy_store_matches_json_store_contract(tmp_path) -> None:
    profiles = StrategyProfileStore(str(tmp_path / "profiles.json")).load()
    store = SQLiteStrategyDefinitionStore(str(tmp_path / "builder" / "strategies.sqlite3"))
    active = store.active("crypto", profiles)
    active["name"] = "SQLite Crypto Strategy"

    saved = store.upsert(active, profile_payload=profiles)
    cloned = store.clone(active["id"], "sqlite_copy", profile_payload=profiles)
    archived = store.archive("sqlite_copy", profile_payload=profiles)

    with closing(sqlite3.connect(tmp_path / "builder" / "strategies.sqlite3")) as connection:
        table_count = connection.execute("SELECT COUNT(*) FROM strategy_definitions").fetchone()[0]
        active_market = connection.execute("SELECT strategy_id FROM active_strategy_by_market WHERE market='crypto'").fetchone()[0]

    assert saved["active_strategy_by_market"]["crypto"] == active["id"]
    assert store.active("crypto", profiles)["name"] == "SQLite Crypto Strategy"
    assert cloned["status"] == "draft"
    assert archived["status"] == "archived"
    assert table_count >= 2
    assert active_market == active["id"]


def test_indicator_registry_reuses_current_feature_evaluators_and_exposes_planned_items() -> None:
    registry = IndicatorRegistry()
    features = FeatureSet(
        symbol="BTCUSD",
        price_vs_vwap_pct=0.1,
        intraday_range_pct=0.5,
        momentum_pct=0.2,
        pcr=None,
        iv=None,
        india_vix=None,
        regime_hint="trend",
        technical_5m=TimeframeTechnicalFeatures(
            history_count=50,
            ema_fast=102.0,
            ema_slow=100.0,
        ),
    )

    ema = registry.evaluate("ema_9_21", timeframe="5m", features=features)
    atr = registry.evaluate("atr", timeframe="5m", features=features)

    assert ema["available"] is True
    assert ema["direction"] == "bullish"
    assert atr["available"] is False
    assert "data unavailable" in atr["reason"]
    definitions = registry.definitions()
    assert any(row["id"] == "orderbook_imbalance" and row["implemented"] for row in definitions)
    assert any(row["id"] == "bollinger_bands" and row["runtime_scope"] == "backtest" for row in definitions)


def test_feature_preview_uses_registry_and_strategy_gate() -> None:
    definition = migrate_profile_to_strategy("crypto_default", legacy_profile())
    features = FeatureSet(
        symbol="BTCUSD",
        price_vs_vwap_pct=0.1,
        intraday_range_pct=0.5,
        momentum_pct=0.2,
        pcr=None,
        iv=None,
        india_vix=None,
        regime_hint="trend",
        technical_5m=TimeframeTechnicalFeatures(
            history_count=50,
            ema_fast=102.0,
            ema_slow=100.0,
        ),
    )

    preview = preview_strategy_from_features(
        definition,
        features=features,
    )

    assert preview["decision"] == "ELIGIBLE"
    assert preview["groups"][0]["rules"][0]["actual"]["direction"] == "bullish"
    evidence = preview["groups"][0]["rules"][0]["actual"]
    assert evidence["symbol"] == "BTCUSD"
    assert evidence["source"] == "strategy_builder.ema_9_21.5m"
    assert evidence["values"]["ema_9_21"] == "bullish"


def test_candle_preview_returns_closed_candle_evidence_metadata() -> None:
    definition = migrate_profile_to_strategy("crypto_default", legacy_profile())
    definition["condition_groups"][0]["rules"][0]["params"] = {"fast": 3, "slow": 8}
    start = datetime(2026, 6, 20, 10, 0)
    candles = [
        OhlcCandle(
            symbol="BTCUSD",
            interval_start=start + timedelta(minutes=index),
            interval_seconds=60,
            open=100 + index,
            high=102 + index,
            low=99 + index,
            close=101 + index,
            volume_delta=10 + index,
            oi=1000 + index,
            vwap=100.5 + index,
        )
        for index in range(50)
    ]
    features = FeatureSet(
        symbol="BTCUSD",
        price_vs_vwap_pct=0.1,
        intraday_range_pct=0.5,
        momentum_pct=0.2,
        pcr=None,
        iv=None,
        india_vix=None,
        regime_hint="trend",
    )

    preview = preview_strategy_from_candles(definition, candles=candles, features=features)

    evidence = preview["groups"][0]["rules"][0]["actual"]
    assert evidence["available"] is True
    assert evidence["symbol"] == "BTCUSD"
    assert evidence["source"] == "delta_candlestick_5m"
    assert evidence["is_closed"] is True
    assert evidence["candle_open_time"] == "2026-06-20T10:45:00"
    assert evidence["candle_close_time"] == "2026-06-20T10:50:00+00:00"
    assert evidence["warmup"] == {"required": 32, "available": 10, "passed": False}
    assert evidence["score_contribution"] == 100.0


def test_nested_groups_and_stateful_operators_are_evaluated_recursively() -> None:
    definition = migrate_profile_to_strategy("nested", legacy_profile())
    definition["condition_groups"] = [{
        "id": "root",
        "operator": "ALL",
        "rules": [],
        "children": [
            {
                "id": "momentum",
                "operator": "ALL",
                "weight": 50,
                "rules": [
                    {"id": "cross", "type": "market_condition", "operator": "crosses_above", "value": 50, "weight": 50},
                    {"id": "range", "type": "market_condition", "operator": "between", "value": [50, 70], "weight": 50},
                ],
            },
            {
                "id": "exclusion",
                "operator": "NOT",
                "weight": 50,
                "rules": [
                    {"id": "funding_extreme", "type": "market_condition", "operator": ">", "value": 0.01, "weight": 100},
                ],
            },
        ],
    }]

    preview = preview_strategy(
        definition,
        rule_values={
            "cross": {"value": 55, "previous": 49, "reason": "crossed"},
            "range": {"value": 55, "reason": "in range"},
            "funding_extreme": {"value": 0.001, "reason": "normal funding"},
        },
    )

    assert preview["passed"] is True
    assert preview["groups"][0]["children"][0]["passed"] is True
    assert preview["groups"][0]["children"][1]["passed"] is True


def test_builder_risk_entry_and_exit_actions_remain_profile_compatible() -> None:
    definition = migrate_profile_to_strategy("crypto", legacy_profile())
    definition["risk_policy"]["stop_loss"] = 42
    definition["entry_action"]["mode"] = "hybrid"
    definition["exit_action"]["name"] = "atr_trailing"
    compatibility = legacy_profile() | {
        "risk_limits": definition["risk_policy"],
        "entry_execution": definition["entry_action"],
        "exit_strategy": definition["exit_action"],
    }

    profile = profile_from_dict(compatibility)

    assert profile.risk_limits.stop_loss == 42
    assert profile.entry_execution.mode == "hybrid"
    assert profile.exit_strategy.name == "atr_trailing"


def test_v2_migration_keeps_v1_strategy_as_entry_group_and_live_locked() -> None:
    v1 = migrate_profile_to_strategy("crypto_default", legacy_profile())

    v2 = migrate_v1_to_v2(v1)

    assert v2["schema_version"] == "strategy_builder.v2"
    assert v2["deployment"]["live_enabled"] is False
    assert [group["stage"] for group in v2["groups"]] == ["filter", "entry", "avoid", "risk", "exit", "safety"]
    assert v2["groups"][1]["rules"][0]["id"] == "ema_5m"
    assert all(group["enabled"] is False for group in v2["groups"] if group["stage"] in {"risk", "exit", "safety"})
    validate_strategy_definition_v2(v2)


def test_v2_migration_preserves_existing_v1_group_stages() -> None:
    v1 = migrate_profile_to_strategy("crypto_default", legacy_profile())
    v1["condition_groups"] = [
        {
            "id": "avoid_conditions",
            "label": "Avoid Conditions",
            "stage": "avoid",
            "enabled": True,
            "operator": "NOT",
            "rules": [{"id": "funding_extreme", "type": "market_condition", "operator": ">", "value": 0.05, "weight": 100}],
        },
        {
            "id": "market_filters",
            "label": "Market Filters",
            "stage": "filter",
            "enabled": True,
            "operator": "ALL",
            "rules": [{"id": "spread_cap", "type": "market_condition", "operator": "<=", "value": 0.2, "weight": 100}],
        },
        {
            "id": "entry_trend",
            "label": "Entry Trend",
            "stage": "entry",
            "enabled": True,
            "operator": "WEIGHTED",
            "rules": [{"id": "ema_entry", "type": "indicator_condition", "operator": "supports_direction", "indicator": "ema_9_21", "timeframe": "5m", "weight": 100}],
        },
        {
            "id": "open_risk_rules",
            "label": "Risk Rules",
            "enabled": False,
            "operator": "ALL",
            "rules": [{"id": "open_risk_cap", "type": "market_condition", "operator": "<=", "value": 600, "weight": 100}],
        },
    ]

    v2 = migrate_v1_to_v2(v1)

    assert [(group["id"], group["stage"]) for group in v2["groups"]] == [
        ("market_filters", "filter"),
        ("entry_trend", "entry"),
        ("avoid_conditions", "avoid"),
        ("open_risk_rules", "risk"),
        ("exit_conditions", "exit"),
        ("safety_gates", "safety"),
    ]
    assert v2["groups"][0]["required"] is True
    assert v2["groups"][2]["operator"] == "NOT"
    validate_strategy_definition_v2(v2)


def test_v2_strategy_has_pydantic_model_and_json_schema() -> None:
    v2 = migrate_v1_to_v2(migrate_profile_to_strategy("crypto_default", legacy_profile()))

    model = StrategyDefinitionV2.model_validate(v2)
    schema = strategy_definition_v2_json_schema()

    assert model.schema_version == "strategy_builder.v2"
    assert model.deployment.live_enabled is False
    assert schema["properties"]["groups"]["items"]["$ref"].endswith("StrategyGroupV2")
    assert schema["properties"]["deployment"]["$ref"].endswith("StrategyDeploymentV2")


def test_v2_strategy_preview_uses_staged_groups_directly() -> None:
    v2 = migrate_v1_to_v2(migrate_profile_to_strategy("crypto_default", legacy_profile()))

    preview = preview_strategy(
        v2,
        rule_values={
            "ema_5m": {
                "direction": "bullish",
                "is_stale": False,
                "reason": "v2 entry evidence passed.",
            }
        },
    )

    assert preview["schema_version"] == "strategy_builder.v2"
    assert preview["decision"] == "ELIGIBLE"
    assert [group["id"] for group in preview["groups"]] == ["trend"]


def test_canvas_compiler_creates_v2_strategy_from_visual_blocks() -> None:
    definition = compile_canvas_to_v2({
        "id": "btc_canvas",
        "name": "BTC Canvas",
        "symbols": ["BTCUSD"],
        "blocks": [
            {
                "id": "entry",
                "type": "entry_conditions",
                "operator": "WEIGHTED",
                "minimum_score": 70,
                "rules": [
                    {
                        "id": "ema",
                        "type": "indicator_condition",
                        "timeframe": "5m",
                        "indicator": "ema_9_21",
                        "operator": "supports_direction",
                        "weight": 100,
                    }
                ],
            },
            {"type": "entry_planner", "config": {"mode": "hybrid", "fallback": "skip"}},
        ],
    })

    assert definition["schema_version"] == "strategy_builder.v2"
    assert definition["groups"][0]["stage"] == "entry"
    assert definition["entry_plan"] == {"mode": "hybrid", "fallback": "skip"}
    assert definition["timeframes"] == ["5m"]


def test_strategy_store_accepts_v1_and_v2_side_by_side(tmp_path) -> None:
    profiles = StrategyProfileStore(str(tmp_path / "profiles.json")).load()
    store = StrategyDefinitionStore(str(tmp_path / "strategies.json"))
    v1 = store.active("crypto", profiles)
    v2 = migrate_v1_to_v2(v1)
    v2["id"] = "crypto_default_v2"
    v2["name"] = "Crypto Default V2"

    store.upsert(v2, activate_for_market=False, profile_payload=profiles)
    payload = store.load(profiles)

    assert payload["strategies"]["crypto_default"]["schema_version"] == "strategy_builder.v1"
    assert payload["strategies"]["crypto_default_v2"]["schema_version"] == "strategy_builder.v2"
    assert store.active("crypto", profiles)["schema_version"] == "strategy_builder.v1"


def test_v2_live_enablement_is_rejected() -> None:
    v2 = migrate_v1_to_v2(migrate_profile_to_strategy("crypto_default", legacy_profile()))
    v2["deployment"]["live_enabled"] = True

    with pytest.raises(ValueError, match="live_enabled"):
        validate_strategy_definition_v2(v2)


def test_v2_deployment_cannot_drop_required_live_guard_gates() -> None:
    v2 = migrate_v1_to_v2(migrate_profile_to_strategy("crypto_default", legacy_profile()))
    v2["deployment"]["required_gates"] = ["backtest", "paper"]

    with pytest.raises(ValueError, match="deployment gates missing"):
        validate_strategy_definition_v2(v2)


def test_canvas_compiler_rejects_live_enabled_deployment_intent() -> None:
    with pytest.raises(ValueError, match="live_enabled"):
        compile_canvas_to_v2(
            {
                "id": "unsafe_canvas",
                "name": "Unsafe Canvas",
                "deployment": {"mode": "live", "live_enabled": True},
                "blocks": [
                    {
                        "id": "entry",
                        "type": "entry_conditions",
                        "rules": [
                            {
                                "id": "ema",
                                "type": "indicator_condition",
                                "timeframe": "5m",
                                "indicator": "ema_9_21",
                                "operator": "supports_direction",
                                "weight": 100,
                            }
                        ],
                    }
                ],
            }
        )

