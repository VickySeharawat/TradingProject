from __future__ import annotations

from trading_ai.strategy_builder import run_backtest as strategy_builder_run_backtest
from trading_ai.strategy_builder import run_walk_forward as strategy_builder_run_walk_forward
from trading_ai.strategy_builder import evaluate_promotion_gate as strategy_builder_evaluate_promotion_gate
from trading_ai.strategy_builder import ValidationReportStore as StrategyBuilderValidationReportStore
from trading_ai.validation import (
    ValidationReportStore,
    evaluate_promotion_gate,
    run_backtest,
    run_walk_forward,
)


def test_validation_boundary_reexports_strategy_builder_validation_tools() -> None:
    assert run_backtest is strategy_builder_run_backtest
    assert run_walk_forward is strategy_builder_run_walk_forward
    assert evaluate_promotion_gate is strategy_builder_evaluate_promotion_gate
    assert ValidationReportStore is StrategyBuilderValidationReportStore
