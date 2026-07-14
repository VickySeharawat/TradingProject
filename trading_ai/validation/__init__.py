"""Validation boundary for Strategy Builder backtests and promotion gates."""

from trading_ai.validation.backtester import (
    BacktestTrade,
    chronological_split,
    frames_from_candles,
    run_backtest,
    run_candle_backtest,
)
from trading_ai.validation.promotion_gate import evaluate_promotion_gate
from trading_ai.validation.report_store import ValidationReportStore
from trading_ai.validation.walk_forward import run_walk_forward

__all__ = [
    "BacktestTrade",
    "ValidationReportStore",
    "chronological_split",
    "evaluate_promotion_gate",
    "frames_from_candles",
    "run_backtest",
    "run_candle_backtest",
    "run_walk_forward",
]
