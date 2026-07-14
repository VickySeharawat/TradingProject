"""Strategy Engine compatibility boundary for the Delta Strategy Builder revamp."""

from trading_ai.strategy_builder.compiler import compile_canvas_to_v2
from trading_ai.strategy_builder.evidence import RuleEvidence, normalize_rule_evidence
from trading_ai.strategy_builder.indicator_engine import IndicatorEngine
from trading_ai.strategy_builder.rule_engine import preview_strategy
from trading_ai.strategy_builder.schema_v2 import (
    SCHEMA_VERSION_V2,
    StrategyDefinitionV2,
    migrate_v1_to_v2,
    strategy_definition_v2_json_schema,
    validate_strategy_definition_v2,
)

validate_strategy_v2 = validate_strategy_definition_v2

__all__ = [
    "SCHEMA_VERSION_V2",
    "IndicatorEngine",
    "RuleEvidence",
    "StrategyDefinitionV2",
    "compile_canvas_to_v2",
    "migrate_v1_to_v2",
    "normalize_rule_evidence",
    "preview_strategy",
    "strategy_definition_v2_json_schema",
    "validate_strategy_definition_v2",
    "validate_strategy_v2",
]
