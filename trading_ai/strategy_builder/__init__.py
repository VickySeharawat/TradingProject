"""Versioned, execution-neutral strategy builder contracts."""

from trading_ai.strategy_builder.rule_engine import (
    apply_builder_preview_to_recommendation,
    preview_strategy,
    preview_strategy_from_candles,
    preview_strategy_from_features,
)
from trading_ai.strategy_builder.compiler import compile_canvas_to_v2
from trading_ai.strategy_builder.indicator_registry import IndicatorRegistry
from trading_ai.strategy_builder.schema import (
    SCHEMA_VERSION,
    migrate_profile_to_strategy,
    validate_strategy_definition,
)
from trading_ai.strategy_builder.schema_v2 import (
    SCHEMA_VERSION_V2,
    StrategyDefinitionV2,
    migrate_v1_to_v2,
    strategy_definition_v2_json_schema,
    validate_strategy_definition_v2,
)
from trading_ai.strategy_builder.store import SQLiteStrategyDefinitionStore, StrategyDefinitionStore
from trading_ai.strategy_builder.service import (
    spread_pct,
    strategy_builder_rule_values,
)
from trading_ai.strategy_builder.backtester import (
    chronological_split,
    frames_from_candles,
    run_backtest,
    run_candle_backtest,
    run_walk_forward,
)
from trading_ai.strategy_builder.promotion_gate import evaluate_promotion_gate, ValidationReportStore
from trading_ai.strategy_builder.forward_paper import ForwardPaperTracker
from trading_ai.strategy_builder.fastapi_gateway import FASTAPI_ROUTE_SPEC, create_strategy_builder_app
from trading_ai.strategy_builder.templates import apply_strategy_template, strategy_templates

__all__ = [
    "SCHEMA_VERSION",
    "SCHEMA_VERSION_V2",
    "IndicatorRegistry",
    "ForwardPaperTracker",
    "FASTAPI_ROUTE_SPEC",
    "StrategyDefinitionV2",
    "apply_builder_preview_to_recommendation",
    "apply_strategy_template",
    "compile_canvas_to_v2",
    "create_strategy_builder_app",
    "StrategyDefinitionStore",
    "SQLiteStrategyDefinitionStore",
    "ValidationReportStore",
    "migrate_profile_to_strategy",
    "migrate_v1_to_v2",
    "preview_strategy",
    "preview_strategy_from_candles",
    "preview_strategy_from_features",
    "strategy_definition_v2_json_schema",
    "validate_strategy_definition",
    "validate_strategy_definition_v2",
    "chronological_split",
    "evaluate_promotion_gate",
    "frames_from_candles",
    "run_backtest",
    "run_candle_backtest",
    "run_walk_forward",
    "spread_pct",
    "strategy_builder_rule_values",
    "strategy_templates",
]
